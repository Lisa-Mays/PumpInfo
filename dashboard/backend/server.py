"""
pumpdash backend. fastapi + websocket for glucose + pump data.
--demo flag for fake data. creds in os keychain.
"""

# force utf-8 stdout/stderr on Windows so non-ASCII in print() never crashes
import os
import sys
if sys.platform == "win32":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

import asyncio
import json
import logging
import os
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from demo_data import DemoGlucoseSimulator, generate_demo_pump_state
from tandem_poller import TandemPoller, DemoTandemPoller
from pump_estimator import estimate_pump_state
import secure_creds

app = FastAPI(title="PumpDash Backend")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# file logging for debugging sidecar on windows
def _setup_file_logging():
    """add file handler to root logger. don't touch stdout/stderr."""
    try:
        log_dir = Path(os.environ.get("APPDATA", str(Path.home()))) / "PumpDash"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_path = log_dir / "pumpdash.log"

        fh = logging.FileHandler(log_path, mode="w", encoding="utf-8")
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))

        root = logging.getLogger()
        root.setLevel(logging.DEBUG)
        root.addHandler(fh)

        logging.info(f"[Log] Writing to {log_path}")
        return log_path
    except Exception:
        return None

LOG_PATH = _setup_file_logging()

# global state
DATA_DIR = Path(__file__).parent / "data"
DATA_DIR.mkdir(exist_ok=True)

DEMO_MODE = "--demo" in sys.argv or os.environ.get("PUMPDASH_DEMO") == "1"

dexcom_poller = None
tandem_mgr = None
tandem_poller = None
connected_clients: list[WebSocket] = []
demo_pump_state: Optional[dict] = None


# models
class DexcomCreds(BaseModel):
    username: str
    password: str
    region: str = "us"

class TandemCreds(BaseModel):
    email: str
    password: str


def _ts_to_epoch(obj):
    """recursively convert iso timestamp strings to epoch ms for the frontend.
    new Date(number) works identically on every js engine. no parsing."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if isinstance(v, str) and len(v) >= 19 and 'T' in v:
                try:
                    dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
                    out[k] = int(dt.timestamp() * 1000)
                except (ValueError, TypeError):
                    out[k] = v
            elif isinstance(v, dict):
                out[k] = _ts_to_epoch(v)
            elif isinstance(v, list):
                out[k] = [_ts_to_epoch(item) if isinstance(item, dict) else item for item in v]
            else:
                out[k] = v
        return out
    return obj


# helpers
async def broadcast(message: dict):
    """push to all ws clients. piggyback pump update on glucose updates."""
    # convert timestamps to epoch ms so frontend never parses date strings
    if message.get("data"):
        message = {**message, "data": _ts_to_epoch(message["data"])}
    dead = []
    for ws in connected_clients:
        try:
            await ws.send_json(message)
        except Exception:
            dead.append(ws)
    for ws in dead:
        connected_clients.remove(ws)

    # piggyback: when glucose updates fire, also push estimated pump state
    if message.get("type") == "glucose_update" and not DEMO_MODE:
        pump_data = tandem_mgr.get_latest_pump_data() if tandem_mgr else None
        if pump_data:
            estimated = _ts_to_epoch(estimate_pump_state(pump_data))
            for ws in connected_clients:
                try:
                    await ws.send_json({"type": "pump_update", "data": estimated})
                except Exception:
                    pass


# dexcom endpoints
@app.get("/health")
async def health():
    saved = secure_creds.has_saved_creds() if not DEMO_MODE else {"dexcom": True, "tandem": True}
    return {
        "status": "ok", "demo": DEMO_MODE,
        "dexcom": dexcom_poller is not None,
        "tandem": tandem_mgr is not None or demo_pump_state is not None,
        "tandem_poller": tandem_poller is not None,
        "saved_creds": saved,
    }

@app.post("/dexcom/connect")
async def dexcom_connect(creds: DexcomCreds):
    global dexcom_poller
    if DEMO_MODE:
        sim = DemoGlucoseSimulator()
        dexcom_poller = sim
        sim.start(callback=broadcast)
        return {"status": "connected", "demo": True}
    try:
        from dexcom_client import DexcomPoller
        poller = DexcomPoller(creds.username, creds.password, creds.region)
        await poller.test_connection()
        secure_creds.save_dexcom_creds(creds.username, creds.password, creds.region)
        if dexcom_poller:
            dexcom_poller.stop()
        dexcom_poller = poller
        dexcom_poller.start(callback=broadcast)
        return {"status": "connected"}
    except ConnectionError as e:
        raise HTTPException(status_code=401, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Could not connect to Dexcom: {e}")

@app.post("/dexcom/disconnect")
async def dexcom_disconnect():
    global dexcom_poller
    if dexcom_poller:
        dexcom_poller.stop()
        dexcom_poller = None
    return {"status": "disconnected"}

@app.get("/dexcom/current")
async def dexcom_current():
    if not dexcom_poller:
        return {"glucose": None, "status": "disconnected"}
    return dexcom_poller.get_current_state()

@app.post("/dexcom/history")
async def dexcom_history(hours: int = 3):
    """fetch extended glucose history and push via ws."""
    if not dexcom_poller:
        return {"status": "disconnected"}

    hours = min(hours, 24)

    if DEMO_MODE:
        state = dexcom_poller.get_current_state(hours=hours)
    else:
        loop = asyncio.get_event_loop()
        minutes = hours * 60
        max_count = hours * 12
        try:
            readings = await loop.run_in_executor(
                None,
                lambda: dexcom_poller.dexcom.get_glucose_readings(minutes, max_count),
            )
            from dexcom_client import reading_to_dict
            history = [reading_to_dict(r) for r in readings if r]
            history.sort(key=lambda r: r["timestamp"] if r else "")
            dexcom_poller._history = history
            state = dexcom_poller.get_current_state()
        except Exception as e:
            print(f"[Dexcom] Extended history error: {e}")
            state = dexcom_poller.get_current_state()

    await broadcast({"type": "glucose_update", "data": state})
    return {"status": "ok", "readings": len(state.get("history", []))}


# tandem endpoints
@app.post("/tandem/connect")
async def tandem_connect(creds: TandemCreds):
    global tandem_mgr, tandem_poller, demo_pump_state

    if DEMO_MODE:
        demo_pump_state = generate_demo_pump_state()
        await broadcast({"type": "pump_update", "data": demo_pump_state})
        if not tandem_poller:
            tandem_poller = DemoTandemPoller(broadcast_fn=broadcast)
            tandem_poller.start()
        return {"status": "connected", "demo": True}

    try:
        from tandem_client import TandemManager
        mgr = TandemManager(creds.email, creds.password)
        mgr.authenticate()
        secure_creds.save_tandem_creds(creds.email, creds.password)
        tandem_mgr = mgr

        if tandem_poller:
            tandem_poller.stop()
        tandem_poller = TandemPoller(mgr, broadcast_fn=broadcast)
        tandem_poller.start()

        # fetch pump data now, don't wait for the 5-min poller
        meta = mgr.fetch_metadata()
        pump_data = mgr.get_latest_pump_data()
        if pump_data:
            await broadcast({"type": "pump_update", "data": pump_data})

        return {"status": "connected", "metadata": meta}
    except ConnectionError as e:
        raise HTTPException(status_code=401, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Could not connect to Tandem: {e}")

@app.get("/tandem/status")
async def tandem_status():
    if DEMO_MODE and demo_pump_state:
        return {"status": "connected", "pump": demo_pump_state}
    if not tandem_mgr:
        return {"status": "disconnected"}
    meta = tandem_mgr.fetch_metadata()
    pump_data = tandem_mgr.get_latest_pump_data()
    return {"status": "connected", "metadata": meta, "pump": _ts_to_epoch(pump_data) if pump_data else None}

@app.post("/tandem/sync")
async def tandem_sync(days: int = 7):
    global demo_pump_state
    if DEMO_MODE:
        demo_pump_state = generate_demo_pump_state()
        await broadcast({"type": "pump_update", "data": demo_pump_state})
        return {"status": "ok", "event_count": 42, "pump": demo_pump_state, "demo": True}

    if not tandem_mgr:
        raise HTTPException(status_code=400, detail="Tandem not connected")
    now = datetime.now(timezone.utc)
    min_date = (now - timedelta(days=days)).strftime("%Y-%m-%d")
    max_date = (now + timedelta(days=1)).strftime("%Y-%m-%d")
    raw_data = tandem_mgr.fetch_pump_events(min_date, max_date)
    if raw_data is None:
        raise HTTPException(status_code=500, detail="Failed to fetch pump events")
    from event_decoder import decode_events
    events = decode_events(raw_data)
    pump_state = tandem_mgr.extract_pump_state(events)
    await broadcast({"type": "pump_update", "data": pump_state})
    return {"status": "ok", "event_count": len(events), "pump": _ts_to_epoch(pump_state)}

@app.get("/tandem/patterns")
async def tandem_patterns():
    if DEMO_MODE:
        return DemoTandemPoller.get_pattern_summary()
    return TandemPoller.get_pattern_summary()

@app.get("/tandem/debug")
async def tandem_debug():
    """debug endpoint for tandem data issues."""
    debug = {
        "tandem_mgr_exists": tandem_mgr is not None,
        "tandem_mgr_authenticated": tandem_mgr.access_token is not None if tandem_mgr else False,
        "tandem_mgr_pumper_id": tandem_mgr.pumper_id if tandem_mgr else None,
        "tandem_mgr_device_id": tandem_mgr.device_id if tandem_mgr else None,
        "poller_running": tandem_poller is not None,
        "has_keychain_creds": secure_creds.load_tandem_creds() is not None,
    }
    if tandem_mgr:
        ps = tandem_mgr._pump_state
        debug["pump_state_type"] = type(ps).__name__
        debug["pump_state_keys"] = list(ps.keys()) if isinstance(ps, dict) else None
        debug["pump_state_battery"] = ps.get("batteryPercent") if isinstance(ps, dict) else None
        debug["pump_state_iob"] = ps.get("iob") if isinstance(ps, dict) else None
        debug["pump_state_lastEvent"] = ps.get("lastEventTimestamp") if isinstance(ps, dict) else None
        debug["pump_state_recentBoluses"] = len(ps.get("recentBoluses", [])) if isinstance(ps, dict) else None
        # Check if events were decoded
        last_events = tandem_mgr._last_events
        debug["last_events_count"] = len(last_events) if last_events else 0
        if last_events:
            event_names = {}
            for e in last_events:
                name = e.get("name", "unknown")
                event_names[name] = event_names.get(name, 0) + 1
            debug["event_types"] = event_names
            # Show last 3 LID_DAILY_BASAL events
            basals = [e for e in last_events if e.get("name") == "LID_DAILY_BASAL"]
            if basals:
                debug["last_basal_events"] = basals[-3:]
    return debug

@app.get("/tandem/test-fetch")
async def tandem_test_fetch():
    """test event fetch, return actual error if it fails."""
    if not tandem_mgr:
        return {"error": "Tandem not connected"}
    try:
        now = datetime.now(timezone.utc)
        min_date = (now - timedelta(days=1)).strftime("%Y-%m-%d")
        max_date = (now + timedelta(days=1)).strftime("%Y-%m-%d")
        meta = tandem_mgr.fetch_metadata()
        raw = tandem_mgr.fetch_pump_events(min_date, max_date)
        if raw is None:
            return {
                "error": "fetch_pump_events returned None",
                "last_error": tandem_mgr._last_error,
                "device_id": tandem_mgr.device_id,
                "pumper_id": tandem_mgr.pumper_id,
                "token_present": tandem_mgr.access_token is not None,
                "metadata": meta,
                "log_path": str(LOG_PATH) if LOG_PATH else None,
            }
        from event_decoder import decode_events
        events = decode_events(raw)
        return {
            "status": "ok",
            "bytes": len(raw),
            "events": len(events),
            "device_id": tandem_mgr.device_id,
            "sample_events": [e.get("name") for e in events[:5]] if events else [],
        }
    except Exception as e:
        import traceback
        return {"error": str(e), "traceback": traceback.format_exc()}

@app.get("/log")
async def get_log(lines: int = 100):
    """last N lines of debug log."""
    if not LOG_PATH:
        return {"error": "logging not available"}
    try:
        text = LOG_PATH.read_text(encoding="utf-8")
        all_lines = text.splitlines()
        return {"lines": all_lines[-lines:], "total": len(all_lines), "path": str(LOG_PATH)}
    except Exception as e:
        return {"error": str(e)}

@app.get("/tandem/carbs-debug")
async def tandem_carbs_debug():
    """show all carb events to diagnose overcounting."""
    if not tandem_mgr or not tandem_mgr._last_events:
        return {"error": "no events"}
    from datetime import timezone as tz
    today_local = datetime.now().date()
    carb_events = []
    total_today = 0
    for evt in tandem_mgr._last_events:
        if evt.get("name") != "LID_CARBS_ENTERED":
            continue
        ts = evt.get("timestamp", "")
        carbs = evt.get("carbs", 0)
        seq = evt.get("seqNum")
        try:
            evt_dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            local_date = evt_dt.astimezone().date()
            is_today = local_date == today_local
        except Exception:
            local_date = None
            is_today = False
        entry = {
            "timestamp": ts,
            "local_date": str(local_date),
            "carbs": round(carbs),
            "seqNum": seq,
            "is_today": is_today,
        }
        carb_events.append(entry)
        if is_today:
            total_today += round(carbs)
    return {
        "today_local": str(today_local),
        "total_carbs_today": total_today,
        "total_carb_events": len(carb_events),
        "today_carb_events": [e for e in carb_events if e["is_today"]],
        "all_carb_events": carb_events,
    }


@app.get("/tandem/tz-check")
async def tandem_tz_check():
    """diagnostic: shows how timestamps look on this platform."""
    import time
    now_naive = datetime.now()
    now_aware = datetime.now().astimezone()
    now_utc = datetime.now(timezone.utc)
    # sample event timestamp if we have data
    sample_ts = None
    if tandem_mgr and tandem_mgr._last_events:
        sample_ts = tandem_mgr._last_events[-1].get("timestamp")
    # pump state timestamps
    ps = tandem_mgr._pump_state if tandem_mgr else {}
    return {
        "platform": sys.platform,
        "tz_name": time.tzname,
        "utc_offset_hours": -time.timezone / 3600,
        "dst_active": bool(time.daylight and time.localtime().tm_isdst),
        "now_naive": now_naive.isoformat(),
        "now_aware": now_aware.isoformat(),
        "now_utc": now_utc.isoformat(),
        "sample_event_ts": sample_ts,
        "pump_lastEventTimestamp": ps.get("lastEventTimestamp"),
        "pump_lastUploadedAt": ps.get("lastUploadedAt"),
        "pump_lastBolus_ts": ps.get("lastBolus", {}).get("timestamp") if ps.get("lastBolus") else None,
        "pump_iob": ps.get("iob"),
        "pump_insulinRemaining": ps.get("insulinRemaining"),
    }


@app.post("/shutdown")
async def shutdown_server():
    """graceful shutdown, called by tauri before killing sidecar."""
    import signal
    os.kill(os.getpid(), signal.SIGTERM)
    return {"status": "shutting_down"}


@app.delete("/credentials")
async def clear_credentials():
    """wipe all creds from keychain."""
    secure_creds.clear_all()
    return {"status": "cleared"}

@app.get("/credentials/status")
async def credentials_status():
    """check which creds are stored."""
    if DEMO_MODE:
        return {"dexcom": True, "tandem": True, "storage": "demo"}
    saved = secure_creds.has_saved_creds()
    return {**saved, "storage": "os_keychain"}


# websocket
@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    connected_clients.append(ws)
    print(f"[WS] Client connected ({len(connected_clients)} total)")

    if dexcom_poller:
        state = _ts_to_epoch(dexcom_poller.get_current_state())
        await ws.send_json({"type": "glucose_update", "data": state})

    pump_data = demo_pump_state if DEMO_MODE else (tandem_mgr.get_latest_pump_data() if tandem_mgr else None)
    if pump_data:
        estimated = estimate_pump_state(pump_data) if not DEMO_MODE else pump_data
        await ws.send_json({"type": "pump_update", "data": _ts_to_epoch(estimated)})
    elif tandem_mgr and not DEMO_MODE:
        # backend might still be fetching, retry after a delay
        async def retry_pump():
            await asyncio.sleep(5)
            pd = tandem_mgr.get_latest_pump_data() if tandem_mgr else None
            if pd:
                estimated = _ts_to_epoch(estimate_pump_state(pd))
                try:
                    await ws.send_json({"type": "pump_update", "data": estimated})
                except Exception:
                    pass
        asyncio.ensure_future(retry_pump())

    try:
        while True:
            msg = await ws.receive_text()
            data = json.loads(msg)
            if data.get("type") == "ping":
                await ws.send_json({"type": "pong"})
    except WebSocketDisconnect:
        connected_clients.remove(ws)
        print(f"[WS] Client disconnected ({len(connected_clients)} total)")


# startup/shutdown
@app.on_event("startup")
async def startup():
    global dexcom_poller, tandem_mgr, tandem_poller, demo_pump_state

    if DEMO_MODE:
        print("[Startup] DEMO MODE - simulated data")
        sim = DemoGlucoseSimulator()
        dexcom_poller = sim
        sim.start(callback=broadcast)
        demo_pump_state = generate_demo_pump_state()
        tandem_poller = DemoTandemPoller(broadcast_fn=broadcast)
        tandem_poller.start()
        return

    # Auto-connect from OS keychain
    dex_creds = secure_creds.load_dexcom_creds()
    if dex_creds:
        try:
            from dexcom_client import DexcomPoller
            poller = DexcomPoller(dex_creds["username"], dex_creds["password"], dex_creds.get("region", "us"))
            await poller.test_connection()
            dexcom_poller = poller
            dexcom_poller.start(callback=broadcast)
            print("[Startup] Dexcom auto-connected from keychain")
        except Exception as e:
            print(f"[Startup] Dexcom auto-connect failed: {e}")

    # start tandem in background so uvicorn accepts connections immediately
    tan_creds = secure_creds.load_tandem_creds()
    if tan_creds:
        async def tandem_background_init():
            global tandem_mgr, tandem_poller
            try:
                from tandem_client import TandemManager
                loop = asyncio.get_event_loop()
                mgr = TandemManager(tan_creds["email"], tan_creds["password"])
                # Run auth in thread so it doesn't block the event loop
                ok = await loop.run_in_executor(None, mgr.authenticate)
                if ok:
                    tandem_mgr = mgr
                    print(f"[Startup] Tandem authenticated (device={mgr.device_id})")
                    # Fetch data in thread
                    pump_data = await loop.run_in_executor(None, mgr.get_latest_pump_data)
                    if pump_data:
                        print(f"[Startup] Tandem data ready - battery={pump_data.get('batteryPercent')}% iob={pump_data.get('iob')}")
                        await broadcast({"type": "pump_update", "data": pump_data})
                    else:
                        print("[Startup] Tandem auth OK but no pump data - poller will retry")
                    tandem_poller = TandemPoller(mgr, broadcast_fn=broadcast)
                    tandem_poller.start()
                    print("[Startup] Tandem poller started")
                else:
                    print("[Startup] Tandem authentication returned False")
            except Exception as e:
                import traceback
                print(f"[Startup] Tandem auto-connect failed: {e}")
                traceback.print_exc()
        asyncio.ensure_future(tandem_background_init())

@app.on_event("shutdown")
async def shutdown():
    if dexcom_poller:
        dexcom_poller.stop()
    if tandem_poller:
        tandem_poller.stop()


if __name__ == "__main__":
    import uvicorn
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args, _ = parser.parse_known_args()

    print(f"PumpDash Backend {'[DEMO]' if DEMO_MODE else ''} on {args.host}:{args.port}")
    uvicorn.run(app, host=args.host, port=args.port)
