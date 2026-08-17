"""
pumpdash backend. fastapi + websocket for glucose + pump data.
--demo flag for fake data. creds in os keychain.

data sources are pluggable: the server only talks to the CGMProvider and
PumpProvider interfaces (see providers/). dexcom share and tandem source are
the implementations today; the demo simulator is just another provider.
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

from providers import (
    CGMProvider, PumpProvider, TandemPumpProvider,
    create_cgm_provider, create_pump_provider,
)
from tandem_poller import TandemPoller  # pattern-summary fallback before connect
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

cgm: Optional[CGMProvider] = None
pump: Optional[PumpProvider] = None
pump_poller = None
connected_clients: list[WebSocket] = []

_broadcast_lock = asyncio.Lock()
_pump_init_lock = asyncio.Lock()
_background_tasks: set = set()


def _track_task(task):
    """keep a reference to fire-and-forget tasks so they aren't GC'd."""
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task


def _tandem_mgr():
    """underlying TandemManager for debug endpoints; None for other providers."""
    return pump.mgr if isinstance(pump, TandemPumpProvider) else None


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


def _cgm_is_stale() -> bool:
    """true when the cgm can't be trusted as the glucose source: no provider,
    no reading yet, or the latest reading is older than 15 minutes."""
    if cgm is None:
        return True
    current = cgm.get_current_state().get("current")
    if not current or not current.get("timestamp"):
        return True
    try:
        ts = datetime.fromisoformat(current["timestamp"])
    except (ValueError, TypeError):
        return True
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - ts) > timedelta(minutes=15)


def _strip_cgm_if_healthy(pump_data: Optional[dict]) -> Optional[dict]:
    """drop the pump's cgm backup readings from an outgoing pump payload while
    the primary cgm is healthy; they only matter when it's absent or stale."""
    if not pump_data or "cgmReadings" not in pump_data or _cgm_is_stale():
        return pump_data
    out = dict(pump_data)
    out.pop("cgmReadings", None)
    return out


async def broadcast(message: dict):
    """push to all ws clients. piggyback pump update on glucose updates."""

    if message.get("type") == "pump_update":
        message = {**message, "data": _strip_cgm_if_healthy(message.get("data"))}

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

        # piggyback: when glucose updates fire, also push estimated pump state.
        # cached state only, never a network fetch from the event loop.
        # (providers whose cached_state() is None — the demo — opt out.)
        if message.get("type") == "glucose_update" and pump is not None:
            pump_data = pump.cached_state()
            if pump_data:
                estimated = _strip_cgm_if_healthy(pump.estimate(pump_data))
                for ws in list(connected_clients):
                    try:
                        await ws.send_json({"type": "pump_update", "data": estimated})
                    except Exception:
                        pass


async def _activate_pump(provider: PumpProvider) -> Optional[dict]:
    """install provider as the active pump source, (re)start its poller, and
    broadcast the first pump snapshot. caller must hold _pump_init_lock."""
    global pump, pump_poller
    if pump and pump is not provider:
        try:
            pump.close()
        except Exception:
            pass
    pump = provider
    if pump_poller:
        pump_poller.stop()
    pump_poller = pump.create_poller(broadcast)
    pump_poller.start()

    # fetch pump data now, don't wait for the 5-min poller
    pump_data = await pump.get_latest_state()
    if pump_data:
        await broadcast({"type": "pump_update", "data": pump_data})
    return pump_data


# cgm endpoints
@app.get("/health")
async def health():
    saved = secure_creds.has_saved_creds() if not DEMO_MODE else {"dexcom": True, "tandem": True}
    return {
        "status": "ok", "demo": DEMO_MODE,
        "dexcom": cgm is not None,
        "tandem": pump is not None,
        "tandem_poller": pump_poller is not None,
        "saved_creds": saved,
    }

@app.post("/dexcom/connect")
async def dexcom_connect(creds: DexcomCreds):
    global cgm
    try:
        provider = create_cgm_provider(DEMO_MODE, creds.username, creds.password, creds.region)
        await provider.connect()
    except ConnectionError as e:
        raise HTTPException(status_code=401, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Could not connect to Dexcom: {e}")

    if not DEMO_MODE:
        try:
            secure_creds.save_dexcom_creds(creds.username, creds.password, creds.region)
        except Exception as e:
            log.warning(f"[Dexcom] Could not save credentials to keychain: {e}")

    if cgm:
        cgm.stop()
    cgm = provider
    cgm.start(callback=broadcast)
    return {"status": "connected", "demo": True} if DEMO_MODE else {"status": "connected"}

@app.post("/dexcom/disconnect")
async def dexcom_disconnect():
    global cgm
    if cgm:
        cgm.stop()
        cgm = None
    return {"status": "disconnected"}

@app.get("/dexcom/current")
async def dexcom_current():
    if not cgm:
        return {"glucose": None, "status": "disconnected"}
    return cgm.get_current_state()

@app.post("/dexcom/history")
async def dexcom_history(hours: int = 3):
    """fetch extended glucose history and push via ws."""
    if not cgm:
        return {"status": "disconnected"}

    hours = max(1, min(hours, 24))
    state = await cgm.get_history_state(hours)

    await broadcast({"type": "glucose_update", "data": state})
    return {"status": "ok", "readings": len(state.get("history", []))}


# pump endpoints
@app.post("/tandem/connect")
async def tandem_connect(creds: TandemCreds):
    async with _pump_init_lock:
        try:
            provider = create_pump_provider(DEMO_MODE, creds.email, creds.password)
            meta = await provider.connect()
        except ConnectionError as e:
            raise HTTPException(status_code=401, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=401, detail=f"Could not connect to Tandem: {e}")

        if not DEMO_MODE:
            try:
                secure_creds.save_tandem_creds(creds.email, creds.password)
            except Exception as e:
                log.warning(f"[Tandem] Could not save credentials to keychain: {e}")

        await _activate_pump(provider)
        if DEMO_MODE:
            return {"status": "connected", "demo": True}
        return {"status": "connected", "metadata": meta}

@app.get("/tandem/status")
async def tandem_status():
    if not pump:
        return {"status": "disconnected"}
    if DEMO_MODE:
        return {"status": "connected", "pump": await pump.get_latest_state()}
    meta = await pump.fetch_metadata()
    pump_data = await pump.get_latest_state()
    return {"status": "connected", "metadata": meta, "pump": _strip_cgm_if_healthy(pump_data)}

@app.post("/tandem/sync")
async def tandem_sync(days: int = 7):
    if not pump:
        raise HTTPException(status_code=400, detail="Tandem not connected")
    try:
        event_count, pump_state = await pump.sync(days)
    except RuntimeError as e:
        raise HTTPException(status_code=500, detail=str(e))
    await broadcast({"type": "pump_update", "data": pump_state})
    result = {"status": "ok", "event_count": event_count, "pump": pump_state}
    if DEMO_MODE:
        result["demo"] = True
    return result

@app.get("/tandem/patterns")
async def tandem_patterns():
    if pump:
        return pump.pattern_summary()
    return TandemPoller.get_pattern_summary()

@app.get("/tandem/cgm-debug")
async def tandem_cgm_debug():
    """cgm session events with every candidate decoding of cgmTimestamp.

    diagnoses the sensor-grace clock discrepancy: pumpDateTime on the 394
    event is when the pump logged/joined the session, which can lag the real
    sensor start the pump ui displays. cgmTimestamp should hold the real
    start; this shows its raw value so the right conversion can be picked.
    """
    tandem_mgr = _tandem_mgr()
    if not tandem_mgr:
        return {"error": "Tandem not connected"}
    out = []
    for evt in (tandem_mgr._last_events or []):
        if evt.get("name") not in ("LID_CGM_SESSION_STARTED", "LID_CGM_SESSION_STOPPED"):
            continue
        entry = dict(evt)
        raw = evt.get("cgmTimestamp")
        if isinstance(raw, str) and raw.isdigit():
            raw = int(raw)
        if isinstance(raw, (int, float)) and raw > 0:
            raw = int(raw)
            # tandem 2008 epoch, naive (same semantics as pumpDateTime)
            entry["decoded_tandem_epoch"] = (
                datetime(1970, 1, 1) + timedelta(seconds=1199145600 + raw)
            ).isoformat()
            if raw > 1_000_000_000:
                # plausible unix epoch: show local-time interpretation too
                entry["decoded_unix_local"] = datetime.fromtimestamp(raw).isoformat()
        out.append(entry)
    ps = tandem_mgr._pump_state if isinstance(tandem_mgr._pump_state, dict) else {}
    return {
        "events": out,
        "pump_state_cgmSessionStart": ps.get("cgmSessionStart"),
        "server_local_now": datetime.now().isoformat(),
    }

if DEBUG_ENDPOINTS:
    @app.get("/tandem/debug")
    async def tandem_debug():
        """debug endpoint for tandem data issues."""
        tandem_mgr = _tandem_mgr()
        debug = {
            "tandem_mgr_exists": tandem_mgr is not None,
            "tandem_mgr_authenticated": tandem_mgr.access_token is not None if tandem_mgr else False,
            "tandem_mgr_pumper_id": tandem_mgr.pumper_id if tandem_mgr else None,
            "tandem_mgr_device_id": tandem_mgr.device_id if tandem_mgr else None,
            "poller_running": pump_poller is not None,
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
        tandem_mgr = _tandem_mgr()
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
        tandem_mgr = _tandem_mgr()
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
        tandem_mgr = _tandem_mgr()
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

    if cgm:
        state = cgm.get_current_state()
        await ws.send_json({"type": "glucose_update", "data": state})

    pump_data = await pump.get_latest_state() if pump else None
    if pump_data:
        estimated = pump.estimate(pump_data)
        await ws.send_json({"type": "pump_update", "data": _strip_cgm_if_healthy(estimated)})
    elif pump:
        # backend might still be fetching, retry after a delay
        async def retry_pump():
            await asyncio.sleep(5)
            pd = await pump.get_latest_state() if pump else None
            if pd:
                estimated = _strip_cgm_if_healthy(pump.estimate(pd))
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
    global cgm, pump, pump_poller

    if DEMO_MODE:
        log.info("[Startup] DEMO MODE - simulated data")
        cgm = create_cgm_provider(demo=True)
        cgm.start(callback=broadcast)
        pump = create_pump_provider(demo=True)
        await pump.connect()
        pump_poller = pump.create_poller(broadcast)
        pump_poller.start()
        return

    # Auto-connect from OS keychain
    dex_creds = secure_creds.load_dexcom_creds()
    if dex_creds:
        try:
            provider = create_cgm_provider(
                False, dex_creds["username"], dex_creds["password"], dex_creds.get("region", "us")
            )
            await provider.connect()
            cgm = provider
            cgm.start(callback=broadcast)
            log.info("[Startup] Dexcom auto-connected from keychain")
        except Exception as e:
            log.warning(f"[Startup] Dexcom auto-connect failed: {e}")

    # start pump in background so uvicorn accepts connections immediately
    tan_creds = secure_creds.load_tandem_creds()
    if tan_creds:
        async def pump_background_init():
            async with _pump_init_lock:
                try:
                    provider = create_pump_provider(False, tan_creds["email"], tan_creds["password"])
                    await provider.connect()
                    mgr = getattr(provider, "mgr", None)
                    log.info(f"[Startup] Tandem authenticated (device={getattr(mgr, 'device_id', None)})")
                    pump_data = await _activate_pump(provider)
                    if pump_data:
                        log.info(f"[Startup] Tandem data ready - battery={pump_data.get('batteryPercent')}% iob={pump_data.get('iob')}")
                    else:
                        log.info("[Startup] Tandem auth OK but no pump data - poller will retry")
                except Exception as e:
                    log.error(f"[Startup] Tandem auto-connect failed: {e}", exc_info=True)
        _track_task(asyncio.ensure_future(pump_background_init()))

async def shutdown():
    if cgm:
        cgm.stop()
    if pump_poller:
        pump_poller.stop()
    if pump:
        try:
            pump.close()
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
