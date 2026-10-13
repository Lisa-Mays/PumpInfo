"""
pumpdash backend. fastapi plus one websocket that pushes glucose and pump
data to the dashboard. --demo (or PUMPDASH_DEMO=1) runs on simulated data.
credentials live in the os keychain.

the server only talks to the CGMProvider and PumpProvider interfaces
(providers/); dexcom share, tandem source and the demo simulator implement them.
"""

import os
import sys

if sys.platform == "win32":
    # the sidecar's stdout is a pipe in the system code page; without this a
    # library printing non-ascii text would raise
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

import asyncio
import hmac
import json
import logging
import logging.handlers
import re
import stat
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from typing import Literal, Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from starlette.datastructures import Headers
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import PlainTextResponse
from starlette.websockets import WebSocketClose

from errors import AuthError
from providers import (
    CGMProvider, PumpProvider, TandemPumpProvider,
    create_cgm_provider, create_pump_provider,
)
from tandem_poller import TandemPoller, DATA_DIR  # pattern summary before connect
import secure_creds


DEMO_MODE = "--demo" in sys.argv or os.environ.get("PUMPDASH_DEMO") == "1"
DEBUG_ENDPOINTS = os.environ.get("PUMPDASH_DEBUG") == "1"
# per-launch secret from the desktop shell; unset (no check) when run by hand
API_TOKEN = os.environ.get("PUMPDASH_TOKEN") or None

# origins the dashboard runs under: the tauri webview (macOS, Windows over
# http and https) and, when running from source, the vite dev server
APP_ORIGINS = {"tauri://localhost", "http://tauri.localhost", "https://tauri.localhost"}
DEV_ORIGINS = {"http://localhost:5173", "http://127.0.0.1:5173"}
ALLOWED_ORIGINS = APP_ORIGINS if getattr(sys, "frozen", False) else APP_ORIGINS | DEV_ORIGINS
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]

PUMP_TICK_SECONDS = 60     # pump estimate refresh, independent of dexcom
SEND_TIMEOUT_SECONDS = 2   # a client that can't take a message in this is dropped
RETRY_MIN_SECONDS, RETRY_MAX_SECONDS = 30, 600  # startup auto-connect backoff


# logging. the file is what people attach to bug reports, so secrets that
# libraries put in urls (dexcom's sessionId query parameter, the oauth code on
# tandem's redirect) are redacted, and urllib3's per-request lines are off
_SECRET = re.compile(
    r"(sessionId=|[?&]code=|access_token=|id_token=|refresh_token=|Bearer\s+)[^&\s\"',)]+",
    re.IGNORECASE,
)


class _RedactingFormatter(logging.Formatter):
    def format(self, record):
        return _SECRET.sub(r"\1<redacted>", super().format(record))


def _setup_file_logging():
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        log_path = DATA_DIR / "pumpdash.log"
        fh = logging.handlers.RotatingFileHandler(
            log_path, maxBytes=1_000_000, backupCount=1, encoding="utf-8"
        )
        fh.setFormatter(_RedactingFormatter("%(asctime)s %(levelname)s %(message)s"))
        root = logging.getLogger()
        root.setLevel(logging.DEBUG if DEBUG_ENDPOINTS else logging.INFO)
        root.addHandler(fh)
        logging.getLogger("urllib3").setLevel(logging.WARNING)
        logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
        logging.info(f"[Log] Writing to {log_path}")
        return log_path
    except OSError:
        return None


LOG_PATH = _setup_file_logging()
log = logging.getLogger("pumpdash")


class OriginGuard:
    """refuse requests that a web page in the user's browser sent here.

    cors only hides responses: browsers apply no cors to websockets and send
    simple POSTs without a preflight, so without this any open web page could
    read the live data stream or POST /shutdown. browsers always send Origin
    on those, so a foreign Origin is refused, as is a cross-site request with
    no Origin (an <img> GET). the tauri shell's own shutdown call sends
    neither header and passes.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            headers = Headers(scope=scope)
            origin = headers.get("origin")
            if origin is not None:
                foreign = origin not in ALLOWED_ORIGINS
            else:
                foreign = headers.get("sec-fetch-site") in ("cross-site", "same-site")
            if foreign:
                if scope["type"] == "websocket":
                    await WebSocketClose(code=1008)(scope, receive, send)
                else:
                    await PlainTextResponse("Forbidden origin", status_code=403)(scope, receive, send)
                return
        await self.app(scope, receive, send)


def _token_matches(scope) -> bool:
    if scope["type"] == "websocket":
        offered = [p for p in scope.get("subprotocols", []) if p.startswith("token.")]
        given = offered[0].removeprefix("token.") if offered else ""
    else:
        auth = Headers(scope=scope).get("authorization", "")
        given = auth.removeprefix("Bearer ") if auth.startswith("Bearer ") else ""
    return hmac.compare_digest(given.encode(), API_TOKEN.encode())


class TokenGuard:
    """require the token the desktop shell started this backend with, so
    other users of the pc, and programs that can only send it requests,
    can't read the data or drive the accounts; the origin checks only stop
    web pages. http carries it as a bearer token. browsers can't set
    websocket headers, so the websocket offers it as a subprotocol next to
    "pumpdash"."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if API_TOKEN and scope["type"] in ("http", "websocket") and not _token_matches(scope):
            if scope["type"] == "websocket":
                await WebSocketClose(code=1008)(scope, receive, send)
            else:
                await PlainTextResponse("Unauthorized", status_code=401)(scope, receive, send)
            return
        await self.app(scope, receive, send)


@asynccontextmanager
async def lifespan(_: FastAPI):
    await startup()
    yield
    await shutdown()


app = FastAPI(
    title="PumpDash Backend", lifespan=lifespan,
    docs_url="/docs" if DEBUG_ENDPOINTS else None,
    redoc_url="/redoc" if DEBUG_ENDPOINTS else None,
    openapi_url="/openapi.json" if DEBUG_ENDPOINTS else None,
)

# add_middleware wraps outward: the host check runs first (dns rebinding makes
# a page same-origin, so only the Host header gives it away), then the origin
# guard, then cors for the app's own cross-origin calls, which answers
# preflights before the token check (a preflight carries no token)
app.add_middleware(TokenGuard)
app.add_middleware(
    CORSMiddleware,
    allow_origins=sorted(ALLOWED_ORIGINS),
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(OriginGuard)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)


cgm: Optional[CGMProvider] = None
pump: Optional[PumpProvider] = None
pump_poller = None
connected_clients: list[WebSocket] = []
_server = None  # uvicorn.Server when started via __main__, for /shutdown

_broadcast_lock = asyncio.Lock()
_pump_init_lock = asyncio.Lock()
_background_tasks: set = set()
# startup auto-connects still running, cancelled when the user disconnects so
# one finishing later can't sign back in
_autoconnects: dict[str, asyncio.Task] = {}
# the saved password was refused at startup, so no provider was installed
_startup_rejected = {"dexcom": False, "tandem": False}


def _track_task(task):
    """keep a reference to fire-and-forget tasks so they aren't GC'd."""
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task


def _close_pump(provider: PumpProvider) -> None:
    """a failed close (session already torn down) must not leave the server
    half switched over, so it is logged and otherwise ignored"""
    try:
        provider.close()
    except Exception as e:
        log.warning(f"[Pump] Close failed: {e}")


def _tandem_mgr():
    """underlying TandemManager for debug endpoints; None for other providers."""
    return pump.mgr if isinstance(pump, TandemPumpProvider) else None


class DexcomCreds(BaseModel):
    username: str = Field(min_length=1, max_length=256)
    password: str = Field(min_length=1, max_length=256)
    region: Literal["us", "ous", "jp"] = "us"


class TandemCreds(BaseModel):
    email: str = Field(min_length=1, max_length=256)
    password: str = Field(min_length=1, max_length=256)


# same as STALE_READING_MS in the dashboard, so pump backup readings arrive
# as soon as the dashboard calls the cgm reading stale
CGM_STALE_MINUTES = 12


def _cgm_is_stale() -> bool:
    """true when the cgm can't be trusted as the glucose source: no provider,
    no reading yet, or the latest reading is older than CGM_STALE_MINUTES."""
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
    return (datetime.now(timezone.utc) - ts) > timedelta(minutes=CGM_STALE_MINUTES)


def _strip_cgm_if_healthy(pump_data: Optional[dict]) -> Optional[dict]:
    """drop the pump's cgm backup readings from an outgoing pump payload while
    the primary cgm is healthy; they only matter when it's absent or stale."""
    if not pump_data or "cgmReadings" not in pump_data or _cgm_is_stale():
        return pump_data
    out = dict(pump_data)
    out.pop("cgmReadings", None)
    return out


def _pump_payload(raw: Optional[dict]) -> Optional[dict]:
    """the one place pump state becomes what the dashboard shows: projected
    forward to now (iob, insulin remaining, today's carbs). always fed the
    raw extracted state, so nothing is estimated twice. if the projection
    fails the pump's own numbers still go out."""
    if not raw or pump is None:
        return raw
    try:
        estimated = pump.estimate(raw)
    except Exception as e:
        log.warning(f"[Pump] Estimate failed, sending the last reported values: {e}")
        estimated = raw
    return _strip_cgm_if_healthy(estimated)


async def _send(ws: WebSocket, message: dict) -> bool:
    try:
        await asyncio.wait_for(ws.send_json(message), SEND_TIMEOUT_SECONDS)
        return True
    except Exception:
        return False


async def broadcast(message: dict):
    """push to all ws clients. pump_update data arrives raw and is estimated
    here. a client that stops reading is dropped instead of stalling every
    poller that broadcasts."""
    if message.get("type") == "pump_update":
        message = {**message, "data": _pump_payload(message.get("data"))}

    async with _broadcast_lock:
        for ws in list(connected_clients):
            if not await _send(ws, message):
                if ws in connected_clients:
                    connected_clients.remove(ws)
                _track_task(asyncio.ensure_future(ws.close()))


async def _pump_tick():
    """re-send the pump estimate every minute so iob and insulin remaining
    keep moving between hourly uploads, whether or not dexcom is updating."""
    while True:
        await asyncio.sleep(PUMP_TICK_SECONDS)
        try:
            state = pump.cached_state() if pump else None
            if state and connected_clients:
                await broadcast({"type": "pump_update", "data": state})
        except Exception as e:
            # one bad state must not stop the refresh for the rest of the session
            log.warning(f"[Pump] Refresh failed: {e}")


async def _activate_pump(provider: PumpProvider) -> Optional[dict]:
    """install provider as the active pump source, (re)start its poller, and
    broadcast the first pump snapshot. caller must hold _pump_init_lock.
    returns the raw state."""
    global pump, pump_poller
    if pump and pump is not provider:
        _close_pump(pump)
    pump = provider
    if pump_poller:
        pump_poller.stop()
        pump_poller = None

    # fetch now, then start the poller: its first check reuses this fetch
    # instead of repeating it a second later. a failure leaves the account
    # connected; the poller fetches again once any backoff has passed
    try:
        pump_data = await pump.get_latest_state()
    except Exception as e:
        log.warning(f"[Pump] First fetch failed, the poller will retry: {e}")
        pump_data = None
    pump_poller = pump.create_poller(broadcast)
    pump_poller.start()
    if pump_data:
        await broadcast({"type": "pump_update", "data": pump_data})
    return pump_data


@app.get("/health")
def health():
    saved = secure_creds.has_saved_creds() if not DEMO_MODE else {"dexcom": True, "tandem": True}
    return {
        "status": "ok", "demo": DEMO_MODE,
        "dexcom": cgm is not None,
        "tandem": pump is not None,
        "tandem_poller": pump_poller is not None,
        "saved_creds": saved,
        # the saved password was refused mid-session and polling stopped
        "rejected": {
            "dexcom": cgm.auth_rejected if cgm is not None else _startup_rejected["dexcom"],
            "tandem": pump.auth_rejected if pump is not None else _startup_rejected["tandem"],
        },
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
            await asyncio.to_thread(secure_creds.save_dexcom_creds, creds.username, creds.password, creds.region)
        except Exception as e:
            log.warning(f"[Dexcom] Could not save credentials to keychain: {e}")

    if cgm:
        cgm.stop()
    cgm = provider
    cgm.start(callback=broadcast)
    return {"status": "connected", "demo": True} if DEMO_MODE else {"status": "connected"}


def _cancel_autoconnect(name: str) -> None:
    _startup_rejected[name] = False
    task = _autoconnects.pop(name, None)
    if task:
        task.cancel()


@app.post("/dexcom/disconnect")
async def dexcom_disconnect():
    global cgm
    _cancel_autoconnect("dexcom")
    if cgm:
        cgm.stop()
        cgm = None
    return {"status": "disconnected"}


@app.post("/dexcom/history")
async def dexcom_history(hours: int = 3):
    """the history goes out over the websocket; the response only counts it."""
    if not cgm:
        return {"status": "disconnected"}

    hours = max(1, min(hours, 24))
    state = await cgm.get_history_state(hours)

    await broadcast({"type": "glucose_update", "data": state})
    return {"status": "ok", "readings": len(state.get("history", []))}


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
                await asyncio.to_thread(secure_creds.save_tandem_creds, creds.email, creds.password)
            except Exception as e:
                log.warning(f"[Tandem] Could not save credentials to keychain: {e}")

        await _activate_pump(provider)
        if DEMO_MODE:
            return {"status": "connected", "demo": True}
        return {"status": "connected", "metadata": meta}


@app.post("/tandem/disconnect")
async def tandem_disconnect():
    global pump, pump_poller
    _cancel_autoconnect("tandem")
    async with _pump_init_lock:
        if pump_poller:
            pump_poller.stop()
            pump_poller = None
        if pump:
            _close_pump(pump)
            pump = None
    return {"status": "disconnected"}


@app.get("/tandem/patterns")
def tandem_patterns():
    if pump:
        return pump.pattern_summary()
    return TandemPoller.get_pattern_summary()


if DEBUG_ENDPOINTS:
    @app.get("/dexcom/current")
    async def dexcom_current():
        return cgm.get_current_state() if cgm else {"status": "disconnected"}

    @app.get("/tandem/debug")
    async def tandem_debug():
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
            ps = tandem_mgr.cached_pump_state()
            debug["pump_state_keys"] = list(ps.keys())
            debug["pump_state_battery"] = ps.get("batteryPercent")
            debug["pump_state_iob"] = ps.get("iob")
            debug["pump_state_lastEvent"] = ps.get("lastEventTimestamp")
            debug["pump_state_recentBoluses"] = len(ps.get("recentBoluses", []))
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

    @app.get("/tandem/cgm-debug")
    async def tandem_cgm_debug():
        """raw cgm session events. the 394 event's pumpDateTime is when the
        pump joined the session, which can lag the sensor start the pump ui
        shows; this exposes cgmTimestamp to compare."""
        tandem_mgr = _tandem_mgr()
        if not tandem_mgr:
            return {"error": "Tandem not connected"}
        events = [
            dict(evt) for evt in (tandem_mgr._last_events or [])
            if evt.get("name") in ("LID_CGM_SESSION_STARTED", "LID_CGM_SESSION_STOPPED")
        ]
        return {
            "events": events,
            "pump_state_cgmSessionStart": tandem_mgr.cached_pump_state().get("cgmSessionStart"),
            "server_local_now": datetime.now().isoformat(),
        }

    @app.get("/tandem/test-fetch")
    async def tandem_test_fetch():
        tandem_mgr = _tandem_mgr()
        if not tandem_mgr:
            return {"error": "Tandem not connected"}
        try:
            now = datetime.now(timezone.utc)
            min_date = (now - timedelta(days=1)).strftime("%Y-%m-%d")
            max_date = (now + timedelta(days=1)).strftime("%Y-%m-%d")
            meta = await asyncio.to_thread(tandem_mgr.fetch_metadata)
            events = await asyncio.to_thread(tandem_mgr.fetch_pump_events, min_date, max_date)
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
    def get_log(lines: int = 100):
        if not LOG_PATH:
            return {"error": "logging not available"}
        try:
            all_lines = LOG_PATH.read_text(encoding="utf-8").splitlines()
            return {"lines": all_lines[-lines:], "total": len(all_lines), "path": str(LOG_PATH)}
        except Exception as e:
            return {"error": str(e)}


@app.post("/shutdown")
async def shutdown_server():
    """called by the tauri shell on exit. lets uvicorn close connections and
    run the lifespan shutdown. under the uvicorn cli (dev) there is no server
    handle, so the process signals itself instead."""
    if _server is not None:
        _server.should_exit = True
    else:
        import signal
        logging.shutdown()
        os.kill(os.getpid(), signal.SIGTERM)
    return {"status": "shutting_down"}


@app.delete("/credentials")
def clear_credentials():
    # demo mode never saved any, and must not touch the real ones
    if not DEMO_MODE:
        secure_creds.clear_all()
    return {"status": "cleared"}


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    # the app's client asks for this subprotocol (alongside its token); a
    # browser drops a connection that doesn't agree to one it offered
    await ws.accept(subprotocol="pumpdash" if "pumpdash" in ws.scope.get("subprotocols", []) else None)
    connected_clients.append(ws)
    log.info(f"[WS] Client connected ({len(connected_clients)} total)")

    try:
        if cgm:
            await ws.send_json({"type": "glucose_update", "data": cgm.get_current_state()})

        pump_data = await pump.get_latest_state() if pump else None
        if pump_data:
            await ws.send_json({"type": "pump_update", "data": _pump_payload(pump_data)})
        elif pump:
            # the first pump fetch may still be running; try once more shortly
            async def retry_pump():
                await asyncio.sleep(5)
                pd = await pump.get_latest_state() if pump else None
                if pd and ws in connected_clients:
                    await _send(ws, {"type": "pump_update", "data": _pump_payload(pd)})
            _track_task(asyncio.ensure_future(retry_pump()))

        while True:
            msg = await ws.receive_text()
            try:
                data = json.loads(msg)
            except (json.JSONDecodeError, TypeError):
                continue
            if isinstance(data, dict) and data.get("type") == "ping":
                await ws.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        if ws in connected_clients:
            connected_clients.remove(ws)
        log.info(f"[WS] Client disconnected ({len(connected_clients)} total)")


async def _connect_with_retry(name: str, connect_once):
    """auto-connect from saved credentials. a network or service failure at
    boot (wifi not up yet, service down) retries with backoff; a rejected
    password stops, since retrying it can lock the account."""
    delay = RETRY_MIN_SECONDS
    while True:
        try:
            await connect_once()
            return
        except AuthError as e:
            log.error(f"[Startup] {name} credentials rejected, not retrying: {e}")
            _startup_rejected[name.lower()] = True
            return
        except Exception as e:
            log.warning(f"[Startup] {name} auto-connect failed, retrying in {delay}s: {e}")
        await asyncio.sleep(delay)
        delay = min(delay * 2, RETRY_MAX_SECONDS)


async def _autoconnect_dexcom():
    global cgm
    creds = await asyncio.to_thread(secure_creds.load_dexcom_creds)
    if not creds or cgm is not None:
        return  # signed out, or connected through the wizard meanwhile
    provider = create_cgm_provider(False, creds["username"], creds["password"], creds.get("region", "us"))
    await provider.connect()
    if cgm is None:
        cgm = provider
        cgm.start(callback=broadcast)
        log.info("[Startup] Dexcom auto-connected from keychain")


async def _autoconnect_tandem():
    creds = await asyncio.to_thread(secure_creds.load_tandem_creds)
    async with _pump_init_lock:
        if not creds or pump is not None:
            return
        provider = create_pump_provider(False, creds["email"], creds["password"])
        await provider.connect()
        log.info("[Startup] Tandem auto-connected from keychain")
        if not await _activate_pump(provider):
            log.info("[Startup] No pump data yet; the poller will retry")


async def startup():
    global cgm, pump, pump_poller

    _track_task(asyncio.ensure_future(_pump_tick()))

    if DEMO_MODE:
        log.info("[Startup] DEMO MODE - simulated data")
        cgm = create_cgm_provider(demo=True)
        cgm.start(callback=broadcast)
        pump = create_pump_provider(demo=True)
        await pump.connect()
        pump_poller = pump.create_poller(broadcast)
        pump_poller.start()
        return

    # both in the background, so the server accepts connections immediately
    # and a slow or failing service never blocks the other
    _autoconnects["dexcom"] = _track_task(asyncio.ensure_future(_connect_with_retry("Dexcom", _autoconnect_dexcom)))
    _autoconnects["tandem"] = _track_task(asyncio.ensure_future(_connect_with_retry("Tandem", _autoconnect_tandem)))


async def shutdown():
    for task in list(_background_tasks):
        task.cancel()
    if cgm:
        cgm.stop()
    if pump_poller:
        pump_poller.stop()
    if pump:
        _close_pump(pump)


def _exit_with_the_app():
    """the desktop shell holds the other end of stdin. if it ends without
    asking (a crash, task manager), stdin closes: shut down rather than keep
    port 8765, which the next launch's backend needs, with a token that
    launch doesn't know. reads the raw descriptor: a daemon thread parked in
    sys.stdin's buffered reader aborts the interpreter at exit"""
    try:
        while os.read(0, 4096):
            pass
    except OSError:
        return
    log.info("[Shutdown] The app's end of stdin closed")
    _server.should_exit = True


def _stdin_is_a_pipe() -> bool:
    try:
        return stat.S_ISFIFO(os.fstat(0).st_mode)
    except OSError:
        return False


if __name__ == "__main__":
    import argparse
    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args, _ = parser.parse_known_args()

    log.info(f"PumpDash Backend {'[DEMO]' if DEMO_MODE else ''} on {args.host}:{args.port}")
    # log_config=None leaves logging as configured above, so uvicorn's own
    # errors (port already in use) reach pumpdash.log instead of a discarded stderr
    _server = uvicorn.Server(uvicorn.Config(app, host=args.host, port=args.port, log_config=None))
    if API_TOKEN and _stdin_is_a_pipe():
        threading.Thread(target=_exit_with_the_app, daemon=True).start()
    _server.run()
