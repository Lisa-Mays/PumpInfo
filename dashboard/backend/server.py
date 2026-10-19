"""
pumpdash backend. fastapi plus one websocket that pushes glucose and pump
data to the dashboard. demo mode runs on simulated data: a setting the app
turns on and off (POST /demo), or forced with --demo / PUMPDASH_DEMO=1.
sign-ins live in the os keychain: dexcom's password, and for tandem the
session from tandem's own sign-in page (never a tandem password).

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
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from typing import Literal, Optional, Union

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
from tandem_client import cookies_from_headers, start_sign_in
import secure_creds


# forced by --demo or PUMPDASH_DEMO=1 (development, ci); otherwise demo mode
# is the app's setting, kept in APP_STATE across launches
DEMO_FORCED = "--demo" in sys.argv or os.environ.get("PUMPDASH_DEMO") == "1"
APP_STATE = DATA_DIR / "app_state.json"


def _read_app_state() -> dict:
    try:
        state = json.loads(APP_STATE.read_text(encoding="utf-8"))
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_app_state(**changes) -> None:
    state = {**_read_app_state(), **changes}
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        APP_STATE.write_text(json.dumps(state), encoding="utf-8")
    except OSError as e:
        logging.getLogger("pumpdash").warning(f"[State] Could not save app state: {e}")


_demo = DEMO_FORCED or _read_app_state().get("demo") is True


def demo_on() -> bool:
    return _demo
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
# sign-ins on tandem's own page that have started but not finished, by state
_sign_ins: dict[str, dict] = {}
SIGN_IN_TTL_SECONDS = 15 * 60
MAX_PENDING_SIGN_INS = 4
# who is signed in, for settings: read from the keychain at start and kept
# current on every change, so /health never reads the keychain
_accounts: dict = {"tandem": None, "dexcom": None}
# demo on/off, delete all data and finishing a tandem sign-in run one at a time
_switch_lock = asyncio.Lock()
# raised on every sign-out and delete: a sign-in session a provider made
# before that is never saved after it
_session_gen = 0
# the tandem provider an auto-connect is signing in, closed if it is cancelled
_connecting: dict = {}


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


class SignInStart(BaseModel):
    region: Literal["US", "EU"] = "US"


CookieList = list[dict[str, str]]


class SignInComplete(BaseModel):
    state: str = Field(min_length=1, max_length=512)
    code: str = Field(min_length=1, max_length=4096)
    # cookie url -> "a=1; b=2", or the cookies as [{"name", "value"}]
    cookies: dict[str, Union[str, CookieList]] = Field(default_factory=dict, max_length=16)


class DemoSwitch(BaseModel):
    enabled: bool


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
    out = _strip_cgm_if_healthy(estimated)
    interval = _learned_upload_interval()
    if out and interval:
        # the dashboard scales its stale and overdue limits to this
        out = {**out, "uploadIntervalMinutes": round(interval / 60, 1)}
        if _upload_rhythm_learning():
            out["uploadRhythmLearning"] = True
    return out


def _upload_rhythm_learning() -> bool:
    """the poller has seen no upload gap yet (its interval is a placeholder)."""
    learning = getattr(pump_poller, "rhythm_learning", None)
    try:
        return bool(learning()) if learning else False
    except Exception:
        return False


def _learned_upload_interval() -> Optional[float]:
    """seconds between the pump's uploads as the poller has learned them, or
    None before it knows (or for a poller without a rhythm, like the demo)."""
    learned = getattr(pump_poller, "learned_interval", None)
    if learned is None:
        return None
    try:
        return learned()
    except Exception:
        return None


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
    keep moving between uploads, whether or not dexcom is updating."""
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


def _rejected() -> dict:
    """the saved password was refused (dexcom), or tandem ended the sign-in
    session, and polling stopped"""
    return {
        "dexcom": bool(cgm.auth_rejected) if cgm is not None else _startup_rejected["dexcom"],
        "tandem": bool(pump.auth_rejected) if pump is not None else _startup_rejected["tandem"],
    }


def _updates() -> dict:
    """when tandem was last checked and will be next, for settings > updates"""
    out: dict = {}
    schedule = getattr(pump_poller, "schedule", None)
    if schedule:
        try:
            out.update(schedule())
        except Exception:
            pass
    interval = _learned_upload_interval()
    if interval:
        out["uploadIntervalMinutes"] = round(interval / 60, 1)
        out["uploadRhythmLearning"] = _upload_rhythm_learning()
    return out


@app.get("/health")
def health():
    rejected = _rejected()
    tandem_saved = _accounts["tandem"] is not None
    dexcom_saved = _accounts["dexcom"] is not None
    return {
        "status": "ok", "demo": demo_on(), "demoForced": DEMO_FORCED,
        "dexcom": cgm is not None,
        "tandem": pump is not None,
        "tandem_poller": pump_poller is not None,
        "saved_creds": {"dexcom": True, "tandem": True} if demo_on() else {"dexcom": dexcom_saved, "tandem": tandem_saved},
        "rejected": rejected,
        # names are left out while demo mode is on
        "accounts": {
            "tandem": None if not tandem_saved else {
                "email": None if demo_on() else _accounts["tandem"].get("email"),
                "region": _accounts["tandem"].get("region", "US"),
                "needsSignIn": not demo_on() and rejected["tandem"],
            },
            "dexcom": None if not dexcom_saved else {
                "username": None if demo_on() else _accounts["dexcom"].get("username"),
                "region": _accounts["dexcom"].get("region", "us"),
                "needsSignIn": not demo_on() and rejected["dexcom"],
            },
        },
        "updates": {} if demo_on() else _updates(),
    }


def _refresh_accounts() -> None:
    """re-read who is signed in from the keychain (a thread: keyring blocks)"""
    session = secure_creds.load_tandem_session()
    legacy = None if session else secure_creds.load_tandem_creds()
    if session:
        _accounts["tandem"] = {"email": session.get("email"), "region": session.get("region", "US")}
    elif legacy:
        _accounts["tandem"] = {"email": legacy.get("email"), "region": "US"}
    else:
        _accounts["tandem"] = None
    dexcom = secure_creds.load_dexcom_creds()
    _accounts["dexcom"] = {"username": dexcom["username"], "region": dexcom.get("region", "us")} if dexcom else None


def _demo_refused():
    if demo_on():
        raise HTTPException(status_code=409, detail="Turn off Demo Mode in Settings to change accounts.")


@app.post("/dexcom/connect")
async def dexcom_connect(creds: DexcomCreds):
    global cgm
    _demo_refused()
    try:
        provider = create_cgm_provider(False, creds.username, creds.password, creds.region)
        await provider.connect()
    except ConnectionError as e:
        raise HTTPException(status_code=401, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Could not connect to Dexcom: {e}")

    try:
        await asyncio.to_thread(secure_creds.save_dexcom_creds, creds.username, creds.password, creds.region)
    except Exception as e:
        log.warning(f"[Dexcom] Could not save credentials to keychain: {e}")
    _accounts["dexcom"] = {"username": creds.username, "region": creds.region}
    _cancel_autoconnect("dexcom")

    if cgm:
        cgm.stop()
    cgm = provider
    cgm.start(callback=broadcast)
    return {"status": "connected"}


def _cancel_autoconnect(name: str) -> None:
    _startup_rejected[name] = False
    task = _autoconnects.pop(name, None)
    if task:
        task.cancel()
    # its sign-in may still be running in a worker thread; closed, it keeps nothing
    provider = _connecting.pop(name, None)
    if provider is not None:
        _close_pump(provider)


def _forget_sessions() -> None:
    global _session_gen
    _session_gen += 1


@app.post("/dexcom/disconnect")
async def dexcom_disconnect():
    global cgm
    _cancel_autoconnect("dexcom")
    if cgm:
        cgm.stop()
        cgm = None
    return {"status": "disconnected"}


@app.post("/dexcom/signout")
async def dexcom_signout():
    """stop the dexcom feed and forget the dexcom sign-in. the pump's readings
    take over as the glucose source."""
    _demo_refused()
    await dexcom_disconnect()
    _accounts["dexcom"] = None
    try:
        await asyncio.to_thread(secure_creds.clear_dexcom_creds)
    except Exception as e:
        log.warning(f"[Dexcom] Could not remove the saved sign-in: {e}")
        raise HTTPException(status_code=500, detail=f"Signed out, but the Dexcom sign-in could not be removed, so PumpDash signs in with it again at next start. {secure_creds.removal_hint()}")
    return {"status": "signed_out"}


@app.post("/dexcom/history")
async def dexcom_history(hours: int = 3):
    """the history goes out over the websocket; the response only counts it."""
    if not cgm:
        return {"status": "disconnected"}

    hours = max(1, min(hours, 24))
    provider = cgm
    state = await provider.get_history_state(hours)
    if cgm is not provider:
        return {"status": "replaced"}  # demo switched or signed out meanwhile

    await broadcast({"type": "glucose_update", "data": state})
    return {"status": "ok", "readings": len(state.get("history", []))}


def _keep_session(provider, region: str, migrating: bool = False) -> None:
    """keep the provider's sign-in session in the keychain whenever it changes.
    migrating: a login an older version saved with a password; once it has a
    session, the password is deleted and never sent again."""
    mgr = provider.mgr
    gen = _session_gen

    def save(cookies: dict) -> None:
        if gen != _session_gen:
            return  # signed out or deleted since this provider signed in
        secure_creds.save_tandem_session(region, cookies, mgr.email)
        _accounts["tandem"] = {"email": mgr.email, "region": region}
        if migrating and mgr.password:
            secure_creds.clear_tandem_creds()
            mgr.password = None
            log.info("[Tandem] Saved password replaced by the sign-in session")

    mgr._on_session = save


def _prune_sign_ins() -> None:
    now = time.monotonic()
    for state in [k for k, v in _sign_ins.items() if now - v["at"] > SIGN_IN_TTL_SECONDS]:
        _sign_ins.pop(state, None)
    while len(_sign_ins) >= MAX_PENDING_SIGN_INS:
        _sign_ins.pop(next(iter(_sign_ins)))


@app.post("/tandem/auth/start")
async def tandem_auth_start(body: SignInStart):
    """a sign-in on tandem's own page: the shell's sign-in window loads
    authorizeUrl, the user signs in there, and /tandem/auth/complete gets
    the code from the redirect. the pkce verifier never leaves the backend."""
    _demo_refused()
    _prune_sign_ins()
    flow = start_sign_in(body.region)
    _sign_ins[flow["state"]] = {"region": flow["region"], "verifier": flow.pop("verifier"), "at": time.monotonic()}
    return flow


@app.post("/tandem/auth/complete")
async def tandem_auth_complete(body: SignInComplete):
    _demo_refused()
    _prune_sign_ins()
    flow = _sign_ins.pop(body.state, None)
    if flow is None:
        raise HTTPException(status_code=400, detail="That sign-in has expired. Sign in to Tandem again.")
    cookies = cookies_from_headers(body.cookies)
    if not cookies:
        log.warning("[Tandem] Sign-in finished without session cookies; renewal will need a new sign-in")
    region = flow["region"]
    # one at a time with delete all data and demo mode, so neither can land
    # between the sign-in and keeping it
    async with _switch_lock, _pump_init_lock:
        _demo_refused()
        provider = create_pump_provider(False, region=region, session=cookies)
        try:
            meta = await provider.complete_sign_in(body.code, flow["verifier"])
        except ConnectionError as e:
            raise HTTPException(status_code=401, detail=str(e))
        except Exception as e:
            raise HTTPException(status_code=401, detail=f"Could not finish signing in to Tandem: {e}")
        _cancel_autoconnect("tandem")
        try:
            await asyncio.to_thread(secure_creds.save_tandem_session, region, provider.mgr.session_cookies(), provider.email)
            await asyncio.to_thread(secure_creds.clear_tandem_creds)
        except Exception as e:
            log.warning(f"[Tandem] Could not save the sign-in session to keychain: {e}")
        _accounts["tandem"] = {"email": provider.email, "region": region}
        _keep_session(provider, region)
        await _activate_pump(provider)
    return {"status": "connected", "email": provider.email, "region": region, "metadata": meta}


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


@app.post("/tandem/signout")
async def tandem_signout():
    """stop the pump feed and forget tandem's sign-in session"""
    _demo_refused()
    _forget_sessions()
    await tandem_disconnect()
    # signed out here either way; the keychain may still hold it
    _accounts["tandem"] = None
    try:
        await asyncio.to_thread(secure_creds.clear_tandem)
    except Exception as e:
        log.warning(f"[Tandem] Could not remove the saved sign-in: {e}")
        raise HTTPException(status_code=500, detail=f"Signed out, but the Tandem sign-in could not be removed, so PumpDash signs in with it again at next start. {secure_creds.removal_hint()}")
    return {"status": "signed_out"}


@app.post("/tandem/resume")
async def tandem_resume():
    """the window came back: a poller paused after repeated failures checks again"""
    resume = getattr(pump_poller, "resume_if_paused", None)
    return {"resumed": bool(resume()) if resume else False}


async def _stop_feeds() -> None:
    """stop both feeds and any pending auto-connects; saved sign-ins stay"""
    global cgm, pump, pump_poller
    for name in ("dexcom", "tandem"):
        _cancel_autoconnect(name)
    async with _pump_init_lock:
        if pump_poller:
            pump_poller.stop()
            pump_poller = None
        if pump:
            _close_pump(pump)
            pump = None
    if cgm:
        cgm.stop()
        cgm = None


async def _start_demo() -> None:
    global cgm
    cgm = create_cgm_provider(demo=True)
    cgm.start(callback=broadcast)
    async with _pump_init_lock:
        provider = create_pump_provider(demo=True)
        await provider.connect()
        await _activate_pump(provider)


def _start_autoconnects() -> None:
    """both in the background, so the server answers immediately and a slow
    or failing service never blocks the other"""
    _autoconnects["dexcom"] = _track_task(asyncio.ensure_future(_connect_with_retry("Dexcom", _autoconnect_dexcom)))
    _autoconnects["tandem"] = _track_task(asyncio.ensure_future(_connect_with_retry("Tandem", _autoconnect_tandem)))


@app.post("/demo")
async def set_demo(body: DemoSwitch):
    """demo mode on: sample data, no request to tandem or dexcom, account
    changes refused. the real sign-ins stay in the keychain untouched and
    sign in again when it is turned off."""
    global _demo
    if DEMO_FORCED:
        return {"demo": True, "forced": True}
    async with _switch_lock:
        if body.enabled != _demo:
            await _stop_feeds()
            _demo = body.enabled
            _write_app_state(demo=_demo)
            _startup_rejected.update(dexcom=False, tandem=False)
            log.info(f"[Demo] Demo mode {'on' if _demo else 'off'}")
            await broadcast({"type": "reset", "data": {"demo": _demo}})
            if _demo:
                await _start_demo()
            else:
                _start_autoconnects()
    return {"demo": _demo}


def _erase_data_dir() -> bool:
    """everything pumpdash keeps in its data folder: the upload log, app
    state and old logs. the log being written is emptied instead, since it
    is open. False if anything could not be removed."""
    ok = True
    active = {str(LOG_PATH)} if LOG_PATH else set()
    for handler in logging.getLogger().handlers:
        if isinstance(handler, logging.FileHandler) and handler.baseFilename in active:
            handler.acquire()
            try:
                if handler.stream:
                    handler.stream.seek(0)
                    handler.stream.truncate()
            except OSError:
                ok = False
            finally:
                handler.release()
    if not DATA_DIR.exists():
        return ok
    for path in DATA_DIR.iterdir():
        if str(path) in active:
            continue
        try:
            if path.is_dir():
                import shutil
                shutil.rmtree(path)
            else:
                path.unlink()
        except OSError as e:
            log.warning(f"[Data] Could not remove {path.name}: {e}")
            ok = False
    return ok


@app.delete("/data")
async def delete_all_data():
    """sign out of tandem and dexcom, forget both sign-ins, turn demo mode
    off and erase everything in the data folder. the app clears its own
    settings; together that is a new install."""
    global _demo
    async with _switch_lock:
        _forget_sessions()
        await _stop_feeds()
        kept_ok = True
        if not DEMO_FORCED:  # a forced demo (development) never touches the real keychain
            kept_ok = await asyncio.to_thread(secure_creds.forget_all)
            _accounts.update(tandem=None, dexcom=None)
        _demo = DEMO_FORCED
        _sign_ins.clear()
        _startup_rejected.update(dexcom=False, tandem=False)
        erased = await asyncio.to_thread(_erase_data_dir)
        log.info("[Data] All data deleted" + ("" if kept_ok and erased else " (some items could not be removed)"))
        await broadcast({"type": "reset", "data": {"demo": _demo}})
        if _demo:
            await _start_demo()
    result = {"status": "deleted" if kept_ok and erased else "partial", "keychain": kept_ok, "files": erased}
    if not kept_ok:
        result["keychainHint"] = secure_creds.removal_hint()
    if not erased and secure_creds.is_packaged():
        # the store build's data folder is inside the package, out of reach in explorer
        result["filesHint"] = "Close PumpDash and try again, or uninstall it, which removes them."
    return result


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
    if not demo_on():
        secure_creds.clear_all()
        _accounts.update(tandem=None, dexcom=None)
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
            provider = pump

            async def retry_pump():
                await asyncio.sleep(5)
                # not from a provider demo mode or a sign-out has replaced since
                pd = await provider.get_latest_state() if pump is provider else None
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
    session = await asyncio.to_thread(secure_creds.load_tandem_session)
    legacy = None if session else await asyncio.to_thread(secure_creds.load_tandem_creds)
    async with _pump_init_lock:
        if not (session or legacy) or pump is not None:
            return
        if session:
            region = session["region"]
            provider = create_pump_provider(False, session.get("email") or "", region=region, session=session["cookies"])
            _keep_session(provider, region)
        else:
            # saved by an older version: sign in with the password one last
            # time, then keep the session it leaves and delete the password
            region = "US"
            provider = create_pump_provider(False, legacy["email"], legacy["password"], region=region)
            _keep_session(provider, region, migrating=True)
        _connecting["tandem"] = provider
        try:
            await provider.connect()
        finally:
            _connecting.pop("tandem", None)
        log.info("[Startup] Tandem auto-connected from keychain")
        if not await _activate_pump(provider):
            log.info("[Startup] No pump data yet; the poller will retry")


async def startup():
    _track_task(asyncio.ensure_future(_pump_tick()))
    if not DEMO_FORCED:
        try:
            await asyncio.to_thread(_refresh_accounts)
        except Exception as e:
            log.warning(f"[Startup] Could not read the saved sign-ins: {e}")

    if demo_on():
        log.info("[Startup] DEMO MODE - simulated data")
        await _start_demo()
        return

    _start_autoconnects()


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
    # run by the windows uninstaller (src-tauri/installer-hooks.nsh): remove
    # the saved logins from the os keychain and exit without serving
    parser.add_argument("--forget-credentials", action="store_true")
    args, _ = parser.parse_known_args()

    if args.forget_credentials:
        removed = secure_creds.forget_all()
        log.info(f"[Uninstall] Saved logins {'removed' if removed else 'not all removed'}")
        sys.exit(0 if removed else 1)

    log.info(f"PumpDash Backend {'[DEMO]' if demo_on() else ''} on {args.host}:{args.port}")
    # log_config=None leaves logging as configured above, so uvicorn's own
    # errors (port already in use) reach pumpdash.log instead of a discarded stderr
    _server = uvicorn.Server(uvicorn.Config(app, host=args.host, port=args.port, log_config=None))
    if API_TOKEN and _stdin_is_a_pipe():
        threading.Thread(target=_exit_with_the_app, daemon=True).start()
    _server.run()
