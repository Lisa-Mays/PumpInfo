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
import logging.handlers
from contextlib import asynccontextmanager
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


@asynccontextmanager
async def lifespan(_: FastAPI):
    await startup()
    yield
    await shutdown()


app = FastAPI(title="PumpDash Backend", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "tauri://localhost",
        "http://tauri.localhost",
        "https://tauri.localhost",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=False,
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

        fh = logging.handlers.RotatingFileHandler(
            log_path, maxBytes=1_000_000, backupCount=1, encoding="utf-8"
        )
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

log = logging.getLogger("pumpdash")

# global state
DEMO_MODE = "--demo" in sys.argv or os.environ.get("PUMPDASH_DEMO") == "1"
DEBUG_ENDPOINTS = os.environ.get("PUMPDASH_DEBUG") == "1"

dexcom_poller = None
tandem_mgr = None
tandem_poller = None
connected_clients: list[WebSocket] = []
demo_pump_state: Optional[dict] = None

_broadcast_lock = asyncio.Lock()
_tandem_init_lock = asyncio.Lock()
_background_tasks: set = set()


def _track_task(task):
    """keep a reference to fire-and-forget tasks so they aren't GC'd."""
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task


# models
class DexcomCreds(BaseModel):
    username: str
    password: str
    region: str = "us"

class TandemCreds(BaseModel):
    email: str
    password: str


# helpers
async def _in_executor(fn, *args):
    """run a blocking call on the default thread pool."""
    return await asyncio.get_running_loop().run_in_executor(None, lambda: fn(*args))


def _dexcom_is_stale() -> bool:
    """true when dexcom can't be trusted as the glucose source: no poller,
    no reading yet, or the latest reading is older than 15 minutes."""
    if dexcom_poller is None:
        return True
    current = dexcom_poller.get_current_state().get("current")
    if not current or not current.get("timestamp"):
        return True
    try:
        ts = datetime.fromisoformat(current["timestamp"])
    except (ValueError, TypeError):
        return True
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - ts) > timedelta(minutes=15)


def _strip_cgm_if_dexcom_healthy(pump_data: Optional[dict]) -> Optional[dict]:
    """drop the pump's cgm backup readings from an outgoing pump payload while
    dexcom is healthy; they only matter when dexcom is absent or stale."""
    if not pump_data or "cgmReadings" not in pump_data or _dexcom_is_stale():
        return pump_data
    out = dict(pump_data)
    out.pop("cgmReadings", None)
    return out


async def broadcast(message: dict):
    """push to all ws clients. piggyback pump update on glucose updates."""

    if message.get("type") == "pump_update":
        message = {**message, "data": _strip_cgm_if_dexcom_healthy(message.get("data"))}

    async with _broadcast_lock:
        dead = []
        for ws in list(connected_clients):
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            if ws in connected_clients:
                connected_clients.remove(ws)

        # piggyback: when glucose updates fire, also push estimated pump state
        # (cached state only, never a network fetch from the event loop)
        if message.get("type") == "glucose_update" and not DEMO_MODE:
            pump_data = tandem_mgr.cached_pump_state() if tandem_mgr else None
            if pump_data:
                estimated = _strip_cgm_if_dexcom_healthy(estimate_pump_state(pump_data))
                for ws in list(connected_clients):
                    try:
                        await ws.send_json({"type": "pump_update", "data": estimated})
                    except Exception:
                        pass


async def _activate_tandem(mgr) -> Optional[dict]:
    """install mgr as the active tandem manager, (re)start its poller, and
    broadcast the first pump snapshot. caller must hold _tandem_init_lock."""
    global tandem_mgr, tandem_poller
    if tandem_mgr and tandem_mgr is not mgr:
        try:
            tandem_mgr.close()
        except Exception:
            pass
    tandem_mgr = mgr
    if tandem_poller:
        tandem_poller.stop()
    tandem_poller = TandemPoller(mgr, broadcast_fn=broadcast)
    tandem_poller.start()

    # fetch pump data now, don't wait for the 5-min poller
    pump_data = await _in_executor(mgr.get_latest_pump_data)
    if pump_data:
        await broadcast({"type": "pump_update", "data": pump_data})
    return pump_data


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
        if dexcom_poller:
            dexcom_poller.stop()
        sim = DemoGlucoseSimulator()
        dexcom_poller = sim
        sim.start(callback=broadcast)
        return {"status": "connected", "demo": True}
    try:
        from dexcom_client import DexcomPoller
        poller = DexcomPoller(creds.username, creds.password, creds.region)
        await poller.test_connection()
        try:
            secure_creds.save_dexcom_creds(creds.username, creds.password, creds.region)
        except Exception as e:
            log.warning(f"[Dexcom] Could not save credentials to keychain: {e}")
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

    hours = max(1, min(hours, 24))

    if DEMO_MODE:
        state = dexcom_poller.get_current_state(hours=hours)
    else:
        minutes = hours * 60
        max_count = hours * 12
        try:
            readings = await _in_executor(
                dexcom_poller.dexcom.get_glucose_readings, minutes, max_count
            )
            from dexcom_client import reading_to_dict
            history = [reading_to_dict(r) for r in readings if r]
            history.sort(key=lambda r: r["timestamp"] if r else "")
            state = {**dexcom_poller.get_current_state(), "history": history}
        except Exception as e:
            log.warning(f"[Dexcom] Extended history error: {e}")
            state = dexcom_poller.get_current_state()

    await broadcast({"type": "glucose_update", "data": state})
    return {"status": "ok", "readings": len(state.get("history", []))}


# tandem endpoints
@app.post("/tandem/connect")
async def tandem_connect(creds: TandemCreds):
    global tandem_poller, demo_pump_state

    if DEMO_MODE:
        demo_pump_state = generate_demo_pump_state()
        await broadcast({"type": "pump_update", "data": demo_pump_state})
        if not tandem_poller:
            tandem_poller = DemoTandemPoller(broadcast_fn=broadcast)
            tandem_poller.start()
        return {"status": "connected", "demo": True}

    async with _tandem_init_lock:
        try:
            from tandem_client import TandemManager
            mgr = TandemManager(creds.email, creds.password)
            await _in_executor(mgr.authenticate)
            try:
                secure_creds.save_tandem_creds(creds.email, creds.password)
            except Exception as e:
                log.warning(f"[Tandem] Could not save credentials to keychain: {e}")

            meta = await _in_executor(mgr.fetch_metadata)
            await _activate_tandem(mgr)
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
    meta = await _in_executor(tandem_mgr.fetch_metadata)
    pump_data = await _in_executor(tandem_mgr.get_latest_pump_data)
    return {"status": "connected", "metadata": meta, "pump": _strip_cgm_if_dexcom_healthy(pump_data)}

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
    events = await _in_executor(tandem_mgr.fetch_pump_events, min_date, max_date)
    if events is None:
        raise HTTPException(status_code=500, detail="Failed to fetch pump events")
    pump_state = await _in_executor(tandem_mgr.extract_pump_state, events)
    await broadcast({"type": "pump_update", "data": pump_state})
    return {"status": "ok", "event_count": len(events), "pump": pump_state}

@app.get("/tandem/patterns")
async def tandem_patterns():
    if DEMO_MODE:
        return DemoTandemPoller.get_pattern_summary()
    return TandemPoller.get_pattern_summary()

if DEBUG_ENDPOINTS:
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
            last_events = tandem_mgr._last_events
            debug["last_events_count"] = len(last_events) if last_events else 0
            if last_events:
                event_names = {}
                for e in last_events:
                    name = e.get("name", "unknown")
                    event_names[name] = event_names.get(name, 0) + 1
                debug["event_types"] = event_names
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
            meta = await _in_executor(tandem_mgr.fetch_metadata)
            events = await _in_executor(tandem_mgr.fetch_pump_events, min_date, max_date)
            if events is None:
                return {
                    "error": "fetch_pump_events returned None",
                    "last_error": tandem_mgr._last_error,
                    "device_id": tandem_mgr.device_id,
                    "pumper_id": tandem_mgr.pumper_id,
                    "token_present": tandem_mgr.access_token is not None,
                    "metadata": meta,
                    "log_path": str(LOG_PATH) if LOG_PATH else None,
                }
            return {
                "status": "ok",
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
        today_prefix = datetime.now().strftime("%Y-%m-%d")
        carb_events = []
        total_today = 0
        for evt in tandem_mgr._last_events:
            if evt.get("name") != "LID_CARBS_ENTERED":
                continue
            ts = evt.get("timestamp", "")
            carbs = evt.get("carbs", 0)
            seq = evt.get("seqNum")
            is_today = ts[:10] == today_prefix if ts else False
            entry = {
                "timestamp": ts,
                "date": ts[:10] if ts else None,
                "carbs": round(carbs),
                "seqNum": seq,
                "is_today": is_today,
            }
            carb_events.append(entry)
            if is_today:
                total_today += round(carbs)
        return {
            "today": today_prefix,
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
    logging.shutdown()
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
    log.info(f"[WS] Client connected ({len(connected_clients)} total)")

    if dexcom_poller:
        state = dexcom_poller.get_current_state()
        await ws.send_json({"type": "glucose_update", "data": state})

    pump_data = demo_pump_state if DEMO_MODE else (
        await _in_executor(tandem_mgr.get_latest_pump_data) if tandem_mgr else None
    )
    if pump_data:
        estimated = estimate_pump_state(pump_data) if not DEMO_MODE else pump_data
        await ws.send_json({"type": "pump_update", "data": _strip_cgm_if_dexcom_healthy(estimated)})
    elif tandem_mgr and not DEMO_MODE:
        # backend might still be fetching, retry after a delay
        async def retry_pump():
            await asyncio.sleep(5)
            pd = await _in_executor(tandem_mgr.get_latest_pump_data) if tandem_mgr else None
            if pd:
                estimated = _strip_cgm_if_dexcom_healthy(estimate_pump_state(pd))
                try:
                    await ws.send_json({"type": "pump_update", "data": estimated})
                except Exception:
                    pass
        _track_task(asyncio.ensure_future(retry_pump()))

    try:
        while True:
            msg = await ws.receive_text()
            try:
                data = json.loads(msg)
            except (json.JSONDecodeError, TypeError):
                continue
            if data.get("type") == "ping":
                await ws.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        if ws in connected_clients:
            connected_clients.remove(ws)
        log.info(f"[WS] Client disconnected ({len(connected_clients)} total)")


# startup/shutdown, wired through the lifespan context manager above
async def startup():
    global dexcom_poller, tandem_poller, demo_pump_state

    if DEMO_MODE:
        log.info("[Startup] DEMO MODE - simulated data")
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
            log.info("[Startup] Dexcom auto-connected from keychain")
        except Exception as e:
            log.warning(f"[Startup] Dexcom auto-connect failed: {e}")

    # start tandem in background so uvicorn accepts connections immediately
    tan_creds = secure_creds.load_tandem_creds()
    if tan_creds:
        async def tandem_background_init():
            async with _tandem_init_lock:
                try:
                    from tandem_client import TandemManager
                    mgr = TandemManager(tan_creds["email"], tan_creds["password"])
                    # Run auth in thread so it doesn't block the event loop
                    ok = await _in_executor(mgr.authenticate)
                    if ok:
                        log.info(f"[Startup] Tandem authenticated (device={mgr.device_id})")
                        pump_data = await _activate_tandem(mgr)
                        if pump_data:
                            log.info(f"[Startup] Tandem data ready - battery={pump_data.get('batteryPercent')}% iob={pump_data.get('iob')}")
                        else:
                            log.info("[Startup] Tandem auth OK but no pump data - poller will retry")
                except Exception as e:
                    log.error(f"[Startup] Tandem auto-connect failed: {e}", exc_info=True)
        _track_task(asyncio.ensure_future(tandem_background_init()))

async def shutdown():
    if dexcom_poller:
        dexcom_poller.stop()
    if tandem_poller:
        tandem_poller.stop()
    if tandem_mgr:
        try:
            tandem_mgr.close()
        except Exception:
            pass


if __name__ == "__main__":
    import uvicorn
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args, _ = parser.parse_known_args()

    log.info(f"PumpDash Backend {'[DEMO]' if DEMO_MODE else ''} on {args.host}:{args.port}")
    uvicorn.run(app, host=args.host, port=args.port)
