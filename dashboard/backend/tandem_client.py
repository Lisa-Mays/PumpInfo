"""
tandem mobi pump api client.

auth is the tandem source pkce login. data comes from the source "bff" json
endpoints (api/reports/bff/...). normalize_pump_log_event() maps each api
event onto the flat dict extract_pump_state walks, so an api field rename is
a one-line EVENT_MAP change.
"""

import os
import json
import base64
import email.utils
import logging
import random
import threading
import urllib.parse
import time
import hashlib
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from typing import Callable, Optional

import jwt
import requests
from jwt.algorithms import RSAAlgorithm
from jwt import exceptions as jwt_exceptions
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from errors import AUTH_RETRY_DELAYS, AuthError

LOGIN = "https://tdcservices.tandemdiabetes.com/accounts/api/login"
AUTH = "https://tdcservices.tandemdiabetes.com/accounts/api/connect/authorize"
TOKEN = "https://tdcservices.tandemdiabetes.com/accounts/api/connect/token"
JWKS = "https://tdcservices.tandemdiabetes.com/accounts/api/.well-known/openid-configuration/jwks"
SRC = "https://source.tandemdiabetes.com"
CID = "0oa27ho9tpZE9Arjy4h7"
REDIR = "https://sso.tandemdiabetes.com/auth/callback"
# a fixed user agent, so tandem can tell pumpdash's requests apart. the
# desktop shell passes the app version in PUMPDASH_VERSION
APP_VERSION = os.environ.get("PUMPDASH_VERSION") or "2"
USER_AGENT = f"PumpDash/{APP_VERSION}"
HDR = {"User-Agent": USER_AGENT, "Accept": "application/json"}
JWT_LEEWAY_SECONDS = 300


@dataclass(frozen=True)
class TandemRegion:
    """endpoints for one tandem source deployment: the values the source web
    app itself uses. pumpdash has no client of its own, so it signs in as that
    web app does, with the password typed into tandem's page, never ours."""
    id: str
    login_page: str            # tandem's sign-in page
    login_api: Optional[str]   # password sign-in used by older versions (us only)
    authorize: str
    token: str
    jwks: str
    client_id: str
    redirect: str              # where authorize sends the code
    source: str                # data api base, no trailing slash
    origin: str                # the Origin the source web app sends
    country: str               # td_origin_country: a country in this data centre

    @property
    def cookie_urls(self) -> list[str]:
        """pages whose cookies make up the sign-in session."""
        return [self.authorize, self.login_page]

    def host(self, url: str) -> str:
        return (urllib.parse.urlparse(url).hostname or "").lower()


REGIONS = {
    "US": TandemRegion(
        id="US", login_page="https://sso.tandemdiabetes.com/", login_api=LOGIN,
        authorize=AUTH, token=TOKEN, jwks=JWKS, client_id=CID, redirect=REDIR,
        source=SRC, origin="https://tconnect.tandemdiabetes.com", country="US",
    ),
    "EU": TandemRegion(
        id="EU", login_page="https://sso.eu.tandemdiabetes.com/", login_api=None,
        authorize="https://tdcservices.eu.tandemdiabetes.com/accounts/api/connect/authorize",
        token="https://tdcservices.eu.tandemdiabetes.com/accounts/api/connect/token",
        jwks="https://tdcservices.eu.tandemdiabetes.com/accounts/api/.well-known/openid-configuration/jwks",
        client_id="1519e414-eeec-492e-8c5e-97bea4815a10",
        redirect="https://source.eu.tandemdiabetes.com/authorize/callback",
        source="https://source.eu.tandemdiabetes.com",
        origin="https://source.eu.tandemdiabetes.com", country="GB",
    ),
}


def region_for(region_id: Optional[str]) -> TandemRegion:
    return REGIONS.get((region_id or "US").upper(), REGIONS["US"])


SIGN_IN_SCOPE = "openid profile email"


def pkce_pair() -> tuple[str, str]:
    """(verifier, S256 challenge)"""
    verifier = base64.urlsafe_b64encode(os.urandom(64)).decode().rstrip("=")
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()
    ).decode().rstrip("=")
    return verifier, challenge


def authorize_url(region: TandemRegion, challenge: str, state: Optional[str] = None,
                  scope: str = SIGN_IN_SCOPE) -> str:
    url = (
        f"{region.authorize}?client_id={urllib.parse.quote(region.client_id)}&response_type=code"
        f"&scope={urllib.parse.quote(scope)}"
        f"&redirect_uri={urllib.parse.quote_plus(region.redirect)}"
        f"&code_challenge={challenge}&code_challenge_method=S256"
    )
    if state:
        url += f"&state={urllib.parse.quote(state)}"
    return url


def start_sign_in(region_id: Optional[str]) -> dict:
    """one sign-in on tandem's own page: what the desktop shell's sign-in
    window needs, plus the verifier, which stays in the backend. no
    offline_access: tandem refuses it for this client, and renewal uses the
    sign-in session instead."""
    region = region_for(region_id)
    verifier, challenge = pkce_pair()
    state = base64.urlsafe_b64encode(os.urandom(24)).decode().rstrip("=")
    return {
        "region": region.id,
        "state": state,
        "verifier": verifier,
        "authorizeUrl": authorize_url(region, challenge, state),
        "redirectUri": region.redirect,
        "loginPage": region.login_page,
        "sourceHost": region.host(region.source),
        "errorHosts": sorted({region.host(region.login_page), region.host(region.authorize)}),
        "cookieUrls": region.cookie_urls,
        "countryCookie": {"name": "td_origin_country", "value": region.country, "domain": "tandemdiabetes.com"},
    }


def cookies_from_headers(by_url: dict) -> dict:
    """{url: "a=1; b=2" | [{"name", "value"}]} from the sign-in window ->
    host -> {name: value}. blank or unparseable entries are skipped."""
    out: dict = {}
    for url, raw in (by_url or {}).items():
        host = (urllib.parse.urlparse(str(url)).hostname or "").lower()
        if not host:
            continue
        jar = dict(out.get(host, {}))
        if isinstance(raw, str):
            pairs = []
            for part in raw.split(";"):
                name, eq, value = part.partition("=")
                if eq:
                    pairs.append((name.strip(), value.strip()))
        elif isinstance(raw, list):
            pairs = [(str(c.get("name", "")).strip(), str(c.get("value", "")).strip())
                     for c in raw if isinstance(c, dict)]
        else:
            continue
        for name, value in pairs:
            if name and value:
                jar[name] = value
        if jar:
            out[host] = jar
    return out

log = logging.getLogger("pumpdash")

BAD_PASSWORD_MESSAGE = "Incorrect Tandem email or password. Use your t:connect / source.tandemdiabetes.com login."
SESSION_ENDED_MESSAGE = "Tandem ended the sign-in session. Sign in to Tandem again."

REQUEST_TIMEOUT = 30  # seconds; every tandem call has one so a hung socket can't stall polling
# pump-logs returns every event type now (~1200+/day), so the 12-day pull is
# several MB; give it more room than the small profile/auth calls
EVENTS_TIMEOUT = 90
# cgm sessions (394/447) run ~10 days + grace, longer than the 7-day state
# window, so the events pull reaches this far back to catch the newest start
CGM_SESSION_LOOKBACK_DAYS = 12
CGM_SESSION_CODES = (394, 447)
# incremental events: after one full pull, later pulls start this far before
# the newest cached event (covers late-arriving and boundary events), and a
# full pull still runs this often as a safety net
INCREMENTAL_OVERLAP = timedelta(hours=2)
FULL_REFRESH_SECONDS = 24 * 3600
CLOCK_CHANGE_CODES = (13, 14)
# a new event whose pump-clock offset from utc differs from the cached events'
# by more than this means the pump clock was changed (drift is minutes)
CLOCK_JUMP = timedelta(minutes=30)
# an incremental pull that finds nothing new only escalates to a full pull
# when the cache is older than this; otherwise another caller just fetched
MIN_FULL_PULL_GAP_SECONDS = 600
# a failed cold fetch is not retried sooner than this, however often
# websocket connects ask for pump data
COLD_FETCH_RETRY_SECONDS = 60
# oauth errors on the authorize redirect that mean "sign in again"; anything
# else (server_error, temporarily_unavailable) is an outage, not a bad password
_REAUTH_ERRORS = {"login_required", "access_denied", "interaction_required", "consent_required"}
# failed requests back off per kind of endpoint (sign-in, profile, events):
# 3, 6, 12, 24, then 30 min between tries until one succeeds. a 429 pauses
# every kind for its Retry-After. up to +20% jitter so installs that failed
# together don't all come back at the same second
BACKOFF_BASE_SECONDS = 3 * 60
BACKOFF_CAP_SECONDS = 30 * 60
BACKOFF_JITTER = 0.2
RETRY_AFTER_CAP_SECONDS = 24 * 3600
# connect() and the cold fetch right after it share one profile request
META_REUSE_SECONDS = 60
# authorize normally redirects once, straight to the region's redirect
MAX_AUTH_REDIRECTS = 5


class Cooldown(ConnectionError):
    """a kind of tandem endpoint is backing off after errors. raised before
    anything is sent, so callers treat it like any connection failure."""

    def __init__(self, kind: str, seconds: float):
        super().__init__(f"Tandem {kind} requests paused for {round(seconds)}s after errors")
        self.kind = kind
        self.seconds = seconds


class _Backoff:
    """consecutive-failure backoff for one kind of endpoint."""

    def __init__(self):
        self.failures = 0
        self.until = 0.0  # time.monotonic()

    def remaining(self) -> float:
        return max(0.0, self.until - time.monotonic())

    def fail(self, at_least: float = 0.0) -> float:
        self.failures += 1
        delay = min(BACKOFF_CAP_SECONDS, BACKOFF_BASE_SECONDS * 2 ** min(self.failures - 1, 10))
        delay = max(delay * (1 + random.uniform(0, BACKOFF_JITTER)), at_least)
        self.hold(delay)
        return delay

    def hold(self, seconds: float) -> None:
        self.until = max(self.until, time.monotonic() + seconds)

    def succeed(self) -> None:
        self.failures = 0
        self.until = 0.0


def _endpoint_kind(url: str) -> str:
    for r in REGIONS.values():
        if url.startswith(f"{r.source}/api/reports/bff/pump-logs/"):
            return "events"
        if url.startswith(f"{r.source}/"):
            return "profile"
    return "sign-in"


def _retry_after_seconds(resp) -> float:
    """a 429's Retry-After (seconds or an http date) in seconds; 0 when absent."""
    raw = (getattr(resp, "headers", None) or {}).get("Retry-After")
    if not raw:
        return 0.0
    try:
        seconds = float(raw)
    except ValueError:
        try:
            when = email.utils.parsedate_to_datetime(raw)
        except (TypeError, ValueError):
            return 0.0
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        seconds = (when - datetime.now(timezone.utc)).total_seconds()
    return max(0.0, min(RETRY_AFTER_CAP_SECONDS, seconds))


def _new_session() -> requests.Session:
    s = requests.Session()
    # connect errors retry; read timeouts do not, or one hung 12-day pull
    # would hold the cache lock for 4 x EVENTS_TIMEOUT
    s.mount("https://", HTTPAdapter(max_retries=Retry(total=3, read=0, backoff_factor=0.5)))
    return s


def _token_expired(tok: str) -> bool:
    try:
        payload = jwt.decode(tok, options={"verify_signature": False})
        return payload.get("exp", 0) < time.time() + 60
    except Exception:
        return True


def _clock_offset(raw_evt: dict) -> Optional[timedelta]:
    """the pump clock's offset from utc at this event, from its pump-local and
    utc times; None when either is missing or unparseable."""
    try:
        local = datetime.fromisoformat((raw_evt.get("pumpDateTime") or "")[:19])
        utc = datetime.fromisoformat(raw_evt.get("estimatedDateTime") or "")
    except ValueError:
        return None
    if utc.tzinfo is None:
        return None
    return local - utc.astimezone(timezone.utc).replace(tzinfo=None)


def battery_percent_lookup(millivolts: float) -> int:
    """battery percent from lipo millivolts. fallback only: extract_pump_state
    prefers ibc, the percent the pump itself displays, whenever an event has it."""
    thresholds = [
        (4124, 100), (4096, 95), (4058, 90), (4039, 85), (4011, 80),
        (3984, 75), (3956, 70), (3928, 65), (3900, 60), (3872, 55),
        (3844, 50), (3816, 45), (3788, 40), (3760, 35), (3732, 30),
        (3704, 25), (3676, 20), (3648, 15), (3620, 10), (3592, 5),
    ]
    for threshold, percent in thresholds:
        if millivolts >= threshold:
            return percent
    return 0


# control-iq user mode values. not officially documented; inferred from
# observed transitions (usermode 1 overnight-adjacent, 1 -> 2 mid-afternoon),
# so flip the values here if the t:connect app disagrees. unknown -> standard.
USER_MODES = {0: "standard", 1: "sleep", 2: "exercise"}

# eventCode -> (event name, {api eventProperties key: key extract_pump_state reads}).
# pump-logs stopped accepting an eventIds filter in october 2026 (strict
# validation, 400 "Unrecognized key"), so it returns every event type and this
# map is the client-side filter. 34/35/271 carry ibc, the battery percent the
# pump itself displays; it supersedes the liPoMV voltage-table estimate.
EVENT_MAP: dict = {
    11: ("LID_PUMPING_SUSPENDED", {"suspendReason": "suspendreasonRaw"}),
    12: ("LID_PUMPING_RESUMED", {}),
    13: ("LID_TIME_CHANGED", {"timePrior": "timeprior", "timeAfter": "timeafter"}),
    14: ("LID_DATE_CHANGED", {"datePrior": "dateprior", "dateAfter": "dateafter"}),
    20: ("LID_BOLUS_COMPLETED", {
        "bolusId": "bolusid",
        "completionStatus": "completionstatus",
        "iob": "IOB",
        "insulinDelivered": "insulindelivered",
        "insulinRequested": "insulinrequested",
    }),
    21: ("LID_BOLEX_COMPLETED", {
        "bolusId": "bolusid",
        "insulinDelivered": "insulindelivered",
    }),
    33: ("LID_CARTRIDGE_FILLED", {
        "insulinVolume": "insulinVolume",  # plain units (observed 38)
        "v2Volume": "V2Volume",
    }),
    34: ("LID_CHARGE_STARTED", {"ibc": "ibc", "liPoMV": "liPoMV"}),
    35: ("LID_CHARGE_STOPPED", {"ibc": "ibc", "liPoMV": "liPoMV"}),
    48: ("LID_CARBS_ENTERED", {"carbAmount": "carbs", "carbs": "carbs"}),
    59: ("LID_BOLEX_ACTIVATED", {"bolusId": "bolusid", "bolexSize": "bolexSize"}),
    61: ("LID_CANNULA_FILLED", {"primeSize": "PrimeSize"}),
    # bolus wizard request msgs 1 and 3: classify the chart's bolus markers,
    # and carry the carb totals on the mobi, which never emits 48 (its carbs
    # live in 64's carbAmount). when 48 events exist they own the totals, so
    # a pump that emits both never double counts.
    64: ("LID_BOLUS_REQ1", {
        "carbAmount": "carbs",
        "bg": "BG",
        "bolusId": "bolusid",
        "bolusType": "bolusType",
    }),
    66: ("LID_BOLUS_REQ3", {
        "bolusId": "bolusid",
        "foodBolusSize": "foodBolusSize",
        "correctionBolusSize": "correctionBolusSize",
        "totalBolusSize": "totalBolusSize",
    }),
    81: ("LID_DAILY_BASAL", {
        "dailyTotalBasal": "dailyTotalBasal",
        "lastBasalRate": "lastBasalRate",
        "iob": "iob",
        "ibc": "ibc",
        "abc": "abc",
    }),
    # sleep/exercise activity change; currentUserMode decodes via USER_MODES
    229: ("LID_USER_MODE_CHANGE", {
        "currentUserMode": "currentUserMode",
        "previousUserMode": "previousUserMode",
    }),
    # control-iq state change; flags drive the on/off/suspended rollup
    230: ("LID_CIQ_STATE", {
        "currentPcm": "currentPcm",
        "closedLoopPreferred": "closedLoopPreferred",
        "pumpSuspended": "pumpSuspendedFlag",
        "cgmAvailable": "cgmAvailable",
        "sufficientClosedLoopParams": "sufficientClosedLoopParams",
    }),
    # ~hourly fuel-gauge report; ibc is the percent the pump itself displays
    271: ("LID_BATTERY_STATUS", {
        "ibc": "ibc",
        "voltage": "voltage",
        "remainingChargeCapacity": "remainingCapacity",
        "fullChargeCapacity": "fullCapacity",
    }),
    # control-iq commanded basal rate, ~every 5 min; milli-units/hour
    # (500 = 0.5 u/h)
    279: ("LID_CIQ_BASAL_RATE", {
        "commandedRate": "commandedRate",
        "commandedRateSource": "commandedRateSource",
    }),
    # cgm session started (g7 via pump), once per sensor ~every 10 days;
    # pumpDateTime is the session start
    394: ("LID_CGM_SESSION_STARTED", {"cgmTimestamp": "cgmTimestamp"}),
    # cgm reading as seen by the pump, ~every 5 min; glucose backup for
    # when the dexcom share feed is down (glucoseValueStatus 0 = valid)
    399: ("LID_CGM_READING", {
        "currentGlucoseDisplayValue": "glucose",
        "rate": "rate",
        "glucoseValueStatus": "glucoseValueStatus",
    }),
    # cgm session stopped
    447: ("LID_CGM_SESSION_STOPPED", {"sessionStopReason": "sessionStopReason"}),
}
# codes not listed are dropped before caching. 13/14 are kept only so the
# cache can spot a pump clock change; 34 and 271 only for their ibc. 63
# (tubing filled) is left out on purpose: whether insulin remaining should
# subtract the tubing prime is unconfirmed against the pump screen.


def _utc_or_none(ts) -> Optional[str]:
    """tandem's utc time, kept only with an explicit offset: the dashboard
    reads a bare time as pc-local, which would shift it by hours"""
    try:
        parsed = datetime.fromisoformat(ts) if isinstance(ts, str) else None
    except ValueError:
        return None
    return ts if parsed is not None and parsed.tzinfo is not None else None


def normalize_pump_log_event(raw_evt: dict) -> Optional[dict]:
    """one pump-logs json event -> the flat dict extract_pump_state reads.

    pumpDateTime is naive pump-local time and is passed through verbatim;
    estimatedDateTime is tandem's utc time for the same event.
    returns None for event codes the pipeline does not consume.
    """
    entry = EVENT_MAP.get(raw_evt.get("eventCode"))
    if entry is None:
        return None
    name, prop_map = entry
    props = raw_evt.get("eventProperties") or {}
    evt = {
        "name": name,
        "timestamp": raw_evt.get("pumpDateTime"),
        "utc": _utc_or_none(raw_evt.get("estimatedDateTime")),
        "seqNum": raw_evt.get("sequenceNumber"),
    }
    for api_key, legacy_key in prop_map.items():
        if api_key in props:
            evt[legacy_key] = props[api_key]
    if name == "LID_DAILY_BASAL":
        mv = props.get("liPoMV")  # battery millivolts
        if mv is not None:
            evt["batteryPercentAppRounded"] = battery_percent_lookup(mv)
    return evt


class TandemManager:
    """one tandem account. signs in with the session cookies from tandem's
    own sign-in page (session), renewing the 30-minute token from them; a
    password (email, password) is only kept for a login saved by an older
    version, which signs in once more and then uses its session like any other.
    on_session is called with the cookies whenever the session changes, so
    they can be kept in the keychain."""

    def __init__(self, email: Optional[str] = None, password: Optional[str] = None, *,
                 region: Optional[str] = None, session: Optional[dict] = None,
                 on_session: Optional[Callable[[dict], None]] = None):
        self.email = email
        self.password = password
        self.region = region_for(region)
        self._on_session = on_session
        self._saved_session: Optional[dict] = None
        self._closed = False
        self.access_token: Optional[str] = None
        self._jwks: Optional[list] = None  # signing keys, cached per process
        self.pumper_id: Optional[str] = None
        self.device_id: Optional[str] = None
        self.sess = _new_session()
        self._last_events: list[dict] = []
        self._pump_state: dict = {}
        self._last_error: Optional[str] = None
        # auth only. held across network calls, so nothing the event loop
        # touches (cached state) may share it
        self._lock = threading.Lock()
        # guards _pump_state and _last_events; never held across network I/O
        self._state_lock = threading.Lock()
        # single-flight for the cold-start events pull, so concurrent
        # websocket connects and the poller share one pull
        self._fetch_lock = threading.Lock()
        self._last_cold_attempt: Optional[float] = None  # time.monotonic()
        # set when tandem refuses the password. it is sent again only on
        # AUTH_RETRY_DELAYS, so a password changed on the tandem site can't
        # lock the account. auth_retry_at is the time.monotonic() it may be
        # sent again, None once given up; /tandem/connect builds a new manager
        self.auth_rejected = False
        self.auth_retry_at: Optional[float] = 0.0
        self._auth_rejections = 0
        # incremental events cache: raw pump-logs events (EVENT_MAP codes
        # only) keyed by sequenceNumber. complete from _cache_floor
        # (YYYY-MM-DD) forward, plus cgm session events from further back
        self._cache_lock = threading.RLock()
        self._raw_cache: dict = {}
        self._cache_floor: Optional[str] = None
        self._cache_device: Optional[str] = None
        self._cache_max_seq: int = -1  # newest sequenceNumber seen, any code
        self._last_full_fetch: float = 0.0
        self._backoff = {kind: _Backoff() for kind in ("sign-in", "profile", "events")}
        # 429s answered so far; the poller slows its checks for each one
        self.rate_limits = 0
        # (time.monotonic(), result) of the last successful fetch_metadata
        self._meta_cache: Optional[tuple[float, dict]] = None
        if session:
            self._load_session(session)

    # --- sign-in session ---

    def _load_session(self, cookies: dict) -> None:
        jar = getattr(self.sess, "cookies", None)
        if jar is None:
            return
        for host, pairs in cookies.items():
            for name, value in (pairs or {}).items():
                jar.set(name, value, domain=host, path="/")
        self._saved_session = self.session_cookies()

    def session_cookies(self) -> dict:
        """host -> {name: value} for every tandem cookie the session holds."""
        jar = getattr(self.sess, "cookies", None)
        out: dict = {}
        if jar is None:
            return out
        for c in jar:
            host = (c.domain or "").lstrip(".").lower()
            if not host.endswith("tandemdiabetes.com") or not c.value:
                continue
            out.setdefault(host, {})[c.name] = c.value
        return out

    def has_session(self) -> bool:
        return bool(self.session_cookies())

    def _persist_session(self, force: bool = False) -> None:
        """hand changed session cookies to on_session; a failure to keep them is logged only."""
        cookies = self.session_cookies()
        keep = self._on_session
        if self._closed or not cookies or keep is None or (cookies == self._saved_session and not force):
            return
        try:
            keep(cookies)
            self._saved_session = cookies
        except Exception as e:
            log.warning(f"[Tandem] Could not keep the sign-in session: {e}")

    def complete_sign_in(self, code: str, verifier: str) -> None:
        """the code from tandem's own sign-in page -> tokens. the session
        cookies were loaded at construction."""
        with self._lock:
            try:
                self._exchange_code_locked(code, verifier)
            except requests.HTTPError as e:
                status = e.response.status_code if e.response is not None else 0
                raise ConnectionError(f"Tandem sign-in could not be completed (HTTP {status}). Try again.")
            except (KeyError, ValueError, jwt_exceptions.PyJWTError) as e:
                raise ConnectionError(f"Tandem sign-in could not be completed: {type(e).__name__}. Try again.")
            self.auth_rejected = False
            self.auth_retry_at = 0.0
            self._auth_rejections = 0
            self._persist_session(force=True)
            log.info("[Tandem] Signed in on Tandem's page")

    def retry_after(self) -> float:
        """seconds until every kind of endpoint is accepting requests again;
        0 when none is backing off."""
        return max(b.remaining() for b in self._backoff.values())

    def _send(self, method: str, url: str, **kwargs):
        """every tandem request goes through here. refuses locally while the
        endpoint's kind is backing off, and records the outcome. errors where
        nothing reached tandem (dns, refused connection) don't count; 401/403
        don't either, the token renewal in _authorized_get and the password
        retry schedule own those."""
        kind = _endpoint_kind(url)
        gate = self._backoff[kind]
        wait = gate.remaining()
        if wait > 0:
            raise Cooldown(kind, wait)
        try:
            resp = getattr(self.sess, method)(url, **kwargs)
        except requests.exceptions.ConnectTimeout:
            raise
        except requests.exceptions.Timeout:
            self._note_failure(kind, None)  # read timeout: tandem got it
            raise
        status = resp.status_code
        if status < 400:
            gate.succeed()
        elif status not in (401, 403):
            self._note_failure(kind, resp)
        return resp

    def _note_failure(self, kind: str, resp) -> None:
        status = resp.status_code if resp is not None else "timeout"
        if status == 429:
            self.rate_limits += 1
            delay = self._backoff[kind].fail(at_least=_retry_after_seconds(resp))
            # rate limits are per client, so every kind waits
            for b in self._backoff.values():
                b.hold(delay)
            log.warning(f"[Tandem] Rate limited (429); pausing all requests for {delay / 60:.1f} min")
        else:
            delay = self._backoff[kind].fail()
            log.warning(f"[Tandem] {kind} request failed ({status}); "
                        f"next {kind} request in {delay / 60:.1f} min")

    def authenticate(self, force: bool = False) -> bool:
        """valid access token, renewing only when needed.

        order: current token if not near expiry, a silent re-authorize on the
        existing sso session cookie (no password sent), then the password
        login. the client is refused offline_access, so there is no refresh
        token to use.
        """
        with self._lock:
            return self._authenticate_locked(force)

    def _authenticate_locked(self, force: bool = False) -> bool:
        if not force and self.access_token and not _token_expired(self.access_token):
            return True
        if (self.pumper_id or self.has_session()) and self._silent_renew_locked():
            self._persist_session()
            return True
        if self.password:
            ok = self._password_login_locked()
            self._persist_session()
            return ok
        return self._session_ended_locked()

    def _session_ended_locked(self) -> bool:
        """no password to fall back on: only signing in on tandem's page again helps"""
        if not self.auth_rejected:
            log.warning("[Tandem] Sign-in session ended; sign in again")
        self.auth_rejected = True
        self.auth_retry_at = None
        self.access_token = None
        raise AuthError(SESSION_ENDED_MESSAGE)

    @staticmethod
    def _pkce() -> tuple[str, str]:
        return pkce_pair()

    def _silent_renew_locked(self) -> bool:
        """new tokens from the sso session cookie the password login left in
        self.sess, the way the tandem source site renews in the background.
        False (session expired, any error) falls back to the password login;
        network errors propagate."""
        verifier, challenge = self._pkce()
        code = self._authorize(challenge, SIGN_IN_SCOPE)
        if code is None:
            log.info("[Tandem] SSO session expired" + (", using password login" if self.password else ""))
            return False
        try:
            self._exchange_code_locked(code, verifier)
        except requests.HTTPError as e:
            status = e.response.status_code if e.response is not None else 0
            if status == 429 or status >= 500:
                raise ConnectionError(f"Tandem sign-in is unavailable (HTTP {status}). Try again in a moment.")
            # a code the token endpoint refuses will not work next time either
            log.info(f"[Tandem] Silent renew refused (HTTP {status})")
            return False
        except (KeyError, ValueError, jwt_exceptions.PyJWTError) as e:
            log.info(f"[Tandem] Silent renew failed ({type(e).__name__})")
            return False
        log.info("[Tandem] Token renewed from SSO session")
        return True

    def _exchange_code_locked(self, code: str, verifier: str) -> None:
        """authorization code -> tokens, verify id_token, set pumper_id."""
        r = self.region
        resp = self._send(
            "post",
            r.token,
            data={
                "grant_type": "authorization_code",
                "client_id": r.client_id,
                "code": code,
                "redirect_uri": r.redirect,
                "code_verifier": verifier,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": USER_AGENT,
                     "Origin": r.login_page.rstrip("/")},
            timeout=REQUEST_TIMEOUT,
        )
        if getattr(resp, "status_code", 200) >= 400:
            resp.raise_for_status()
        tok = resp.json()

        access_token = tok["access_token"]
        id_token = tok["id_token"]

        # verify the id_token (leeway covers pc clock skew); it carries pumperId
        try:
            key = self._signing_key(jwt.get_unverified_header(id_token)["kid"])
        except (requests.RequestException, KeyError, ValueError) as e:
            # the eu signing keys are not where the us ones are published;
            # the token came straight from tandem over tls, so read it unsigned
            if r.id == "US":
                raise
            log.info(f"[Tandem] No signing key for the {r.id} token ({type(e).__name__}); reading its claims")
            key = None
        if key is not None:
            claims = jwt.decode(
                id_token, key=key, algorithms=["RS256"],
                audience=r.client_id, leeway=JWT_LEEWAY_SECONDS,
                options={"require": ["exp", "iat", "aud"]},
            )
        else:
            claims = jwt.decode(
                id_token, options={"verify_signature": False, "verify_aud": True, "verify_exp": True},
                audience=r.client_id, leeway=JWT_LEEWAY_SECONDS,
            )
        self.access_token = access_token
        self.pumper_id = claims["pumperId"]
        if isinstance(claims.get("email"), str) and claims["email"]:
            self.email = claims["email"]

    def _authorize(self, challenge: str, scope: str) -> Optional[str]:
        """authorize step of the pkce flow. returns the code, or None when the
        redirect carries no code (expired session, rejected login)."""
        redirect = self.region.redirect
        auth_url = authorize_url(self.region, challenge, scope=scope)
        # redirects are followed by hand and stop at the one to the redirect: the code
        # is in that redirect's address, and the page behind it is the tandem
        # web app, which this client never needs to download
        url = auth_url
        for _ in range(MAX_AUTH_REDIRECTS):
            resp = self._send("get", url, headers=HDR, allow_redirects=False, timeout=REQUEST_TIMEOUT)
            location = resp.headers.get("Location") if 300 <= resp.status_code < 400 else None
            if not location:
                break
            url = urllib.parse.urljoin(url, location)
            if url.startswith(redirect):
                break
        query = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        codes = query.get("code")
        if not codes:
            err = (query.get("error") or [None])[0]
            if err:
                log.info(f"[Tandem] Authorize returned error={err} for scope '{scope}'")
                if err not in _REAUTH_ERRORS:
                    raise ConnectionError(f"Tandem sign-in is unavailable ({err}). Try again in a moment.")
            return None
        return codes[0]

    def _signing_key(self, kid: str):
        """jwks key for kid; cached, refetched once if the kid is new."""
        for refetch in (False, True):
            if self._jwks is None or refetch:
                resp = self._send("get", self.region.jwks, timeout=REQUEST_TIMEOUT)
                if getattr(resp, "status_code", 200) >= 400:
                    resp.raise_for_status()
                self._jwks = resp.json()["keys"]
            for k in self._jwks:
                if k.get("kid") == kid:
                    return RSAAlgorithm.from_jwk(json.dumps(k))
        raise KeyError(f"signing key {kid}")

    def _password_login_locked(self) -> bool:
        """full pkce login with the stored password, held back after a
        rejection (see auth_rejected)."""
        if self.auth_retry_at is None or time.monotonic() < self.auth_retry_at:
            raise AuthError(BAD_PASSWORD_MESSAGE)
        try:
            self._password_login_once_locked()
        except AuthError:
            self.auth_rejected = True
            if self._auth_rejections < len(AUTH_RETRY_DELAYS):
                delay = AUTH_RETRY_DELAYS[self._auth_rejections]
                self.auth_retry_at = time.monotonic() + delay
                log.warning(f"[Tandem] Sign-in rejected; trying once more in {delay // 60} min")
            else:
                self.auth_retry_at = None
                log.error("[Tandem] Sign-in rejected; stopped until signed in again")
            self._auth_rejections += 1
            raise
        self.auth_rejected = False
        self._auth_rejections = 0
        return True

    def _password_login_once_locked(self) -> None:
        if not self.region.login_api:
            raise AuthError(SESSION_ENDED_MESSAGE)
        try:
            # the credential check; it leaves the sso session cookie the
            # authorize step below (and later silent renewals) rely on
            self._send(
                "post",
                self.region.login_api,
                json={"username": self.email, "password": self.password},
                headers={**HDR, "Referer": self.region.authorize},
                timeout=REQUEST_TIMEOUT,
            ).raise_for_status()

            verifier, challenge = self._pkce()
            code = self._authorize(challenge, SIGN_IN_SCOPE)
            if code is None:
                raise AuthError(BAD_PASSWORD_MESSAGE)
            self._exchange_code_locked(code, verifier)
            log.info("[Tandem] Authenticated")

        except requests.HTTPError as e:
            status = e.response.status_code if e.response is not None else 0
            if status in (401, 403):
                raise AuthError(BAD_PASSWORD_MESSAGE)
            elif status == 404:
                raise AuthError("Tandem account not found. Check your email address.")
            else:
                raise ConnectionError(f"Tandem login failed (HTTP {status}). Try again in a moment.")
        except KeyError as e:
            raise ConnectionError(f"Tandem login failed: unexpected response. {e}")
        except ConnectionError:
            raise
        except Exception as e:
            raise ConnectionError(f"Could not connect to Tandem: {e}")

    def _authorized_get(self, url: str, timeout: int = REQUEST_TIMEOUT) -> requests.Response:
        """get with the bearer token, renewed ahead of expiry.

        the jwt exp check is local, so renewal only costs network when the
        30-minute token is actually due, and no request is spent on a 401
        first. 401/403 still get one forced renewal and retry (token revoked
        server-side, or the waf/stale-session behavior). refused again with a
        fresh token is a block, not an expiry, and backs off like any error.
        """
        kind = _endpoint_kind(url)
        wait = self._backoff[kind].remaining()
        if wait > 0:
            raise Cooldown(kind, wait)  # before any token renewal
        self.authenticate()
        # the origin and referer the source web app sends; some endpoints check them
        headers = {**HDR, "Authorization": f"Bearer {self.access_token}",
                   "Origin": self.region.origin, "Referer": self.region.origin + "/"}
        resp = self._send("get", url, headers=headers, timeout=timeout)

        if resp.status_code in (401, 403):
            if self.authenticate(force=True):
                headers["Authorization"] = f"Bearer {self.access_token}"
                resp = self._send("get", url, headers=headers, timeout=timeout)
            if resp.status_code in (401, 403):
                self._note_failure(kind, resp)

        if resp.status_code >= 400:
            # the bff answers 4xx with problem-details json; its detail field
            # names the rejected parameter, so keep it in the log
            log.warning(f"[Tandem] HTTP {resp.status_code} body: {resp.text[:500]}")
        resp.raise_for_status()
        return resp

    def recent_metadata(self, max_age: float = META_REUSE_SECONDS) -> Optional[dict]:
        """the last fetch_metadata result if it is under max_age seconds old.
        never a network call."""
        cached = self._meta_cache
        if cached and time.monotonic() - cached[0] <= max_age:
            return dict(cached[1])
        return None

    def fetch_metadata(self, max_age: float = 0) -> Optional[dict]:
        """device discovery via the bff pumper profile.

        returns {"lastUploadedAt", "maxDateWithEvents"}, the two keys the
        poller and extract_pump_state consume (names kept from the retired
        pumpeventmetadata endpoint), plus "highThreshold"/"lowThreshold",
        the user's configured glucose thresholds (mg/dL) from the profile,
        and "siteChangeDays", the pump's site-change reminder interval.
        also sets self.device_id to the assignmentId of the pump with the
        newest upload. with max_age, a result that recent is reused instead.
        """
        if not self.pumper_id:
            return None
        if max_age:
            recent = self.recent_metadata(max_age)
            if recent is not None:
                return recent
        meta = self._fetch_metadata()
        if meta is not None:
            self._meta_cache = (time.monotonic(), meta)
            return dict(meta)
        return None

    def _fetch_metadata(self) -> Optional[dict]:
        try:
            url = f"{self.region.source}/api/reports/bff/pumper/{self.pumper_id}"
            resp = self._authorized_get(url)
            data = resp.json()

            pumps = data.get("pumps") or []
            if not pumps:
                log.warning("[Tandem] Pumper profile has no pumps")
                return None

            # pick the pump with the most recent upload, re-evaluated on every
            # call so a replacement pump takes over automatically
            best = None
            for pump in pumps:
                upload_ts = pump.get("lastUploadDate")
                if not upload_ts:
                    continue
                if best is None or upload_ts > (best.get("lastUploadDate") or ""):
                    best = pump

            if not best:
                log.warning(f"[Tandem] No valid pump found in {len(pumps)} pump(s)")
                return None

            new_device_id = best.get("assignmentId")
            if new_device_id and new_device_id != self.device_id:
                log.info(f"[Tandem] Switching to device {new_device_id} (most recent upload)")
            self.device_id = new_device_id

            # reminders live under each pump's settings; the profile root has
            # no settings key, so check the chosen pump first
            reminders = (
                ((best.get("settings") or {}).get("details") or {}).get("reminders")
                or ((data.get("settings") or {}).get("details") or {}).get("reminders")
                or {}
            )
            return {
                "lastUploadedAt": best.get("lastUploadDate"),
                "maxDateWithEvents": best.get("maxDateOfEvents"),
                "highThreshold": data.get("highGlucoseThreshold"),
                "lowThreshold": data.get("lowGlucoseThreshold"),
                "siteChangeDays": reminders.get("siteChangeDays"),
            }
        except Cooldown as e:
            log.info(f"[Tandem] Metadata skipped: {e}")
            return None
        except Exception as e:
            log.warning(f"[Tandem] Metadata error: {e}")
            return None

    def fetch_pump_events(self, min_date: str, max_date: str) -> Optional[list[dict]]:
        """pump events from min_date on, normalized for extract_pump_state.

        min_date/max_date are YYYY-MM-DD. the first call (and any call after
        24h, a pump change or a pump clock change) pulls the full
        window: min_date or the 12-day cgm-session lookback, whichever is
        older. other calls only pull from INCREMENTAL_OVERLAP before the
        newest cached event and merge by sequenceNumber, so the hourly pull is
        a couple hundred events instead of ~19k. returns None on failure.
        """
        if not self.pumper_id:
            return None
        if not self.device_id:
            self.fetch_metadata()
        if not self.device_id:
            return None

        with self._cache_lock:
            needs_full = (
                not self._raw_cache
                or self._cache_device != self.device_id
                or self._cache_floor is None
                or min_date < self._cache_floor
                or time.time() - self._last_full_fetch > FULL_REFRESH_SECONDS
            )
            try:
                if not needs_full:
                    result = self._pull_incremental(max_date)
                    if result == "clock":
                        # events logged on the new clock can fall before the
                        # incremental window's start; only a full pull has them
                        log.info("[Tandem] Pump clock changed, doing a full pull")
                        needs_full = True
                    elif result == "none" and time.time() - self._last_full_fetch > MIN_FULL_PULL_GAP_SECONDS:
                        # nothing past the cached sequence came back and the
                        # cache isn't fresh (upload rewritten): resync from
                        # scratch rather than miss it. a fresh cache just means
                        # another caller got there first
                        log.info("[Tandem] Incremental pull returned nothing new, doing a full pull")
                        needs_full = True
                if needs_full:
                    self._pull_full(min_date, max_date)
                self._last_error = None
            except Cooldown as e:
                self._last_error = str(e)
                log.info(f"[Tandem] Event fetch skipped: {e}")
                return None
            except Exception as e:
                self._last_error = f"{type(e).__name__}: {e}"
                log.exception(f"[Tandem] Event fetch error: {e}")
                return None

            # state window as before; older cached events only contribute
            # cgm session start/stop. the endpoint filters its date bounds on
            # pumpDateTime (naive pump-local), so the cut here does too
            raw_events = [
                e for e in self._raw_cache.values()
                if (e.get("pumpDateTime") or "")[:10] >= min_date
                or e.get("eventCode") in CGM_SESSION_CODES
            ]
        raw_events.sort(key=lambda e: e.get("sequenceNumber") or 0)
        events = []
        for raw_evt in raw_events:
            evt = normalize_pump_log_event(raw_evt)
            if evt is not None:
                events.append(evt)
        log.info(f"[Tandem] {len(events)} events in window ({len(self._raw_cache)} cached)")
        return events

    def _pump_logs(self, start: str, end: str) -> list:
        """one pump-logs request. no eventIds: the endpoint 400s on it since
        october 2026 (strict validation), so filtering is client-side."""
        url = (
            f"{self.region.source}/api/reports/bff/pump-logs/{self.device_id}"
            f"?pumperId={self.pumper_id}&startDate={start}&endDate={end}"
        )
        return self._authorized_get(url, timeout=EVENTS_TIMEOUT).json().get("events") or []

    @staticmethod
    def _cache_key(e: dict):
        seq = e.get("sequenceNumber")
        return seq if seq is not None else (e.get("eventCode"), e.get("pumpDateTime"))

    def _pull_full(self, min_date: str, max_date: str) -> None:
        """replace the cache with min_date (or the cgm lookback) onward."""
        cgm_min = (
            datetime.now(timezone.utc) - timedelta(days=CGM_SESSION_LOOKBACK_DAYS)
        ).strftime("%Y-%m-%d")
        fetch_min = min(min_date, cgm_min)
        log.info(f"[Tandem] Full events pull {fetch_min} to {max_date}")
        all_events = self._pump_logs(f"{fetch_min}T00:00:00Z", f"{max_date}T23:59:59Z")
        cache = {}
        max_seq = -1
        for e in all_events:
            seq = e.get("sequenceNumber")
            if isinstance(seq, int) and seq > max_seq:
                max_seq = seq
            code = e.get("eventCode")
            if code not in EVENT_MAP:
                continue
            # keep the state window; older days only for cgm sessions
            if (e.get("pumpDateTime") or "")[:10] >= min_date or code in CGM_SESSION_CODES:
                cache[self._cache_key(e)] = e
        self._raw_cache = cache
        self._cache_floor = min_date
        self._cache_device = self.device_id
        self._cache_max_seq = max_seq
        self._last_full_fetch = time.time()
        log.info(f"[Tandem] Full pull: {len(all_events)} raw, {len(cache)} kept")

    def _pull_incremental(self, max_date: str) -> str:
        """merge events from just before the newest cached one. returns "new",
        "none" when nothing newer than the cached sequence came back, or
        "clock" when the new events show the pump clock was changed."""
        # newest by sequence, not by timestamp: after a backward pump clock
        # change the newest event carries the new clock
        newest = max(self._raw_cache.values(), key=lambda e: e.get("sequenceNumber") or -1)
        try:
            start_dt = datetime.fromisoformat((newest.get("pumpDateTime") or "")[:19]) - INCREMENTAL_OVERLAP
        except ValueError:
            return "none"
        # the endpoint compares bounds against naive pump-local times, so the
        # pump-local value goes in as-is (Z suffix kept for the validator)
        start = start_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        all_events = self._pump_logs(start, f"{max_date}T23:59:59Z")
        prev_max = self._cache_max_seq
        ref_offset = _clock_offset(newest)
        clock_moved = False
        added = 0
        for e in all_events:
            seq = e.get("sequenceNumber")
            if isinstance(seq, int) and seq > prev_max:
                self._cache_max_seq = max(self._cache_max_seq, seq)
                offset = _clock_offset(e)
                if e.get("eventCode") in CLOCK_CHANGE_CODES or (
                    ref_offset is not None and offset is not None and abs(offset - ref_offset) > CLOCK_JUMP
                ):
                    clock_moved = True
            if e.get("eventCode") not in EVENT_MAP:
                continue
            key = self._cache_key(e)
            if key not in self._raw_cache:
                added += 1
            self._raw_cache[key] = e
        log.info(f"[Tandem] Incremental pull from {start}: {len(all_events)} raw, {added} new")
        if clock_moved:
            return "clock"
        return "new" if self._cache_max_seq > prev_max else "none"

    def extract_pump_state(self, events: list[dict], meta: Optional[dict] = None) -> dict:
        """walk events (unique by sequence number, as fetch_pump_events returns
        them) and extract the latest pump state.

        pass `meta` (a fetch_metadata result) if the caller already has it,
        otherwise it is fetched here to fill in lastUploadedAt.
        """
        with self._state_lock:
            self._last_events = events
        state = {
            "batteryPercent": None,
            "insulinRemaining": None,
            "lastChargeTime": None,
            "lastSiteChange": None,
            "lastBolus": None,
            "iob": None,
            "dailyCarbs": 0,
            "carbsByDay": {},  # pump-local date -> grams; estimate re-picks today's after midnight
            "lastBasalRate": None,
            "lastEventTimestamp": None,
            "lastEventUtc": None,  # the same moment in utc, to map the pump clock onto real time
            # tandem's utc time of the newest event of any type (cgm and basal
            # land every ~5 min; the 81 snapshot above only every 10): how
            # current the pump feed is, what the dashboard's pump-data age shows
            "latestEventUtc": None,
            "activeExtendedBolus": None,
            "recentBoluses": [],  # last 5h of bolus deliveries for per-dose IOB decay
            "cgmReadings": [],  # pump-seen cgm readings, dexcom-outage backup
        }

        # timestamps are naive local, ts[:10] gives local date
        today_prefix = datetime.now().strftime("%Y-%m-%d")

        prev_battery_pct = None
        latest_utc = None  # (aware datetime, tandem's string) of the newest event
        latest_ibc = None  # newest fuel-gauge percent seen (events 34/35/81/271)
        charge_stopped_ts = None  # newest LID_CHARGE_STOPPED timestamp
        sorted_events = sorted(events, key=lambda e: e.get("seqNum") or 0)

        # insulin tracking: cartridge fill amount minus all delivery since fill
        cartridge_fill_amount = 0.0
        cartridge_fill_ts = None
        bolus_since_fill = 0.0
        basal_daily_peaks: dict[str, float] = {}  # day -> max dailyTotalBasal
        basal_at_fill_time = 0.0  # dailyTotalBasal at the moment of fill (pre-fill, old cartridge)
        last_seen_daily_basal = 0.0  # running tracker of the latest dailyTotalBasal value
        last_seen_daily_basal_ts = None  # timestamp of that dailyTotalBasal event
        prime_since_fill = 0.0
        ciq_commanded_rate = None  # newest 279 commandedRate (milli-units/hour)
        pumping_suspended = False  # newest suspend (11) vs resume (12) wins
        cgm_start_ts = None  # newest 394 timestamp (session start)
        cgm_start_seq = -1
        cgm_stop_seq = -1  # newest 447 seqNum
        last_bolus_ts = None  # pump-local time of state["lastBolus"], for the combo check
        chart_boluses = []  # (ts, shown, delivered units, bolusid) from 20/21
        # recentBoluses entries logged before the newest daily-basal event (81);
        # that event's iob already includes them
        boluses_in_snapshot = 0
        bolus_requests: dict = {}  # bolusid -> {"carbs"} from wizard msgs 64/66
        chart_suspends = []  # (ts, shown) of LID_PUMPING_SUSPENDED
        chart_site_changes = []  # (ts, shown) of LID_CANNULA_FILLED
        basal_points = []  # (ts, shown, u/h) from 279 plus suspend/resume synthesis
        last_basal_uh = None  # newest 279 rate in u/h, restored at resume
        wizard_carbs_by_day: dict[str, int] = {}  # from 64 wizard messages (mobi path)
        entered_carbs_by_day: dict[str, int] = {}  # from 48 events
        saw_carbs_entered = False  # any 48 events -> 48 owns the carb totals

        # ts (pump-local) drives every comparison and the estimate, which runs
        # on the pump's clock; times the dashboard shows use tandem's utc time
        # when there is one, so a pump clock that is off doesn't move them
        for evt in sorted_events:
            name = evt.get("name", "")
            ts = evt.get("timestamp")
            shown = evt.get("utc") or ts
            if evt.get("utc"):
                try:
                    at = datetime.fromisoformat(evt["utc"])
                    if latest_utc is None or at > latest_utc[0]:
                        latest_utc = (at, evt["utc"])
                except ValueError:
                    pass

            # ibc is the pump's own displayed percent; events are seqNum-sorted
            # so the last one seen wins
            if evt.get("ibc") is not None:
                latest_ibc = evt["ibc"]
            if name == "LID_CHARGE_STOPPED" and ts:
                charge_stopped_ts = shown

            if name == "LID_DAILY_BASAL":
                pct = evt.get("batteryPercentAppRounded")
                state["batteryPercent"] = pct
                iob_val = evt.get("iob")
                state["iob"] = round(iob_val, 2) if iob_val is not None else None
                state["lastBasalRate"] = evt.get("lastBasalRate")
                state["lastEventTimestamp"] = ts
                state["lastEventUtc"] = evt.get("utc")
                boluses_in_snapshot = len(state["recentBoluses"])

                # <=95 to 100 transition walk, fallback for uploads without
                # charge events (35 overrides after the loop)
                if pct is not None and pct == 100:
                    if prev_battery_pct is not None and prev_battery_pct <= 95:
                        state["lastChargeTime"] = shown
                if pct is not None:
                    prev_battery_pct = pct

                daily = evt.get("dailyTotalBasal", 0)
                last_seen_daily_basal = daily
                last_seen_daily_basal_ts = ts
                if cartridge_fill_ts and ts and ts >= cartridge_fill_ts:
                    day = ts[:10]
                    basal_daily_peaks[day] = max(basal_daily_peaks.get(day, 0), daily)

            elif name == "LID_BOLUS_COMPLETED":
                delivered = evt.get("insulindelivered", 0)
                state["lastBolus"] = {
                    "units": round(delivered, 2),
                    "timestamp": shown,
                    "type": "standard",
                }
                last_bolus_ts = ts
                if cartridge_fill_ts and ts and ts >= cartridge_fill_ts:
                    bolus_since_fill += delivered
                if delivered > 0 and ts:
                    state["recentBoluses"].append({
                        "units": round(delivered, 2),
                        "timestamp": ts,
                        "type": "standard",
                    })
                    chart_boluses.append((ts, shown, delivered, evt.get("bolusid")))

            elif name == "LID_BOLEX_ACTIVATED":
                ext_size = round(evt.get("bolexSize", 0), 2)
                state["activeExtendedBolus"] = {
                    "bolusid": evt.get("bolusid"),
                    "units": ext_size,
                    "timestamp": ts,  # pump clock, for the estimator
                    "shown": shown,
                }
                # within 120s of last standard bolus = combo, combine them
                last = state.get("lastBolus")
                if last and ts and last_bolus_ts and ext_size > 0:
                    try:
                        last_time = datetime.fromisoformat(last_bolus_ts)
                        this_time = datetime.fromisoformat(ts)
                        if abs((this_time - last_time).total_seconds()) < 120:
                            state["lastBolus"] = {
                                "units": round(last["units"] + ext_size, 2),
                                "timestamp": last["timestamp"],
                                "type": "combo",
                            }
                    except (ValueError, TypeError):
                        pass  # unparseable time: shown as separate boluses

            elif name == "LID_BOLEX_COMPLETED":
                delivered = evt.get("insulindelivered", 0)
                active = state.get("activeExtendedBolus")
                if active and active.get("bolusid") == evt.get("bolusid"):
                    state["activeExtendedBolus"] = None
                if cartridge_fill_ts and ts and ts >= cartridge_fill_ts:
                    bolus_since_fill += delivered
                if delivered > 0 and ts:
                    state["recentBoluses"].append({
                        "units": round(delivered, 2),
                        "timestamp": ts,
                        "type": "extended",
                    })
                    chart_boluses.append((ts, shown, delivered, evt.get("bolusid")))

            elif name in ("LID_BOLUS_REQ1", "LID_BOLUS_REQ3"):
                bid = evt.get("bolusid")
                if bid is not None:
                    req = bolus_requests.setdefault(bid, {})
                    if evt.get("carbs") is not None:
                        req["carbs"] = evt["carbs"]
                # the mobi never emits 48; its carbs live in the wizard's
                # carbAmount. count these unless 48 events also appear
                # (then 48 wins below to avoid double counting)
                if name == "LID_BOLUS_REQ1" and evt.get("carbs") and ts:
                    day = ts[:10]
                    wizard_carbs_by_day[day] = wizard_carbs_by_day.get(day, 0) + round(evt["carbs"])

            elif name == "LID_CARBS_ENTERED":
                saw_carbs_entered = True
                if ts:
                    day = ts[:10]
                    entered_carbs_by_day[day] = entered_carbs_by_day.get(day, 0) + round(evt.get("carbs") or 0)

            elif name == "LID_CANNULA_FILLED":
                state["lastSiteChange"] = shown
                if ts:
                    chart_site_changes.append((ts, shown))
                prime = evt.get("PrimeSize", 0)
                if cartridge_fill_ts and ts and ts >= cartridge_fill_ts:
                    prime_since_fill += prime

            elif name == "LID_USER_MODE_CHANGE":
                # events are seqNum-sorted, so the newest mode change wins.
                # key stays absent when no 229 in the window (frontend = unknown)
                state["userMode"] = USER_MODES.get(evt.get("currentUserMode"), "standard")

            elif name == "LID_CIQ_BASAL_RATE":
                # events are seqNum-sorted, so the newest commanded rate wins
                if evt.get("commandedRate") is not None:
                    ciq_commanded_rate = evt["commandedRate"]
                    last_basal_uh = round(ciq_commanded_rate / 1000.0, 3)
                    if ts:
                        basal_points.append((ts, shown, last_basal_uh))

            elif name == "LID_PUMPING_SUSPENDED":
                pumping_suspended = True
                if ts:
                    chart_suspends.append((ts, shown))
                    basal_points.append((ts, shown, 0.0))

            elif name == "LID_PUMPING_RESUMED":
                pumping_suspended = False
                if ts and last_basal_uh is not None:
                    basal_points.append((ts, shown, last_basal_uh))

            elif name == "LID_CGM_READING":
                # only valid (status 0), plausible readings; events are
                # seqNum-sorted so the list stays chronological
                val = evt.get("glucose")
                if (
                    ts
                    and isinstance(val, (int, float)) and 20 <= val <= 500
                    and evt.get("glucoseValueStatus") == 0
                ):
                    state["cgmReadings"].append({
                        "value": int(val),
                        "timestamp": shown,
                        "rate": evt.get("rate"),
                    })

            elif name == "LID_CGM_SESSION_STARTED":
                if ts:
                    cgm_start_ts = shown
                    cgm_start_seq = evt.get("seqNum") or 0

            elif name == "LID_CGM_SESSION_STOPPED":
                cgm_stop_seq = evt.get("seqNum") or 0

            elif name == "LID_CIQ_STATE":
                # rollup: suspended beats everything, then on needs closed loop
                # preferred with sufficient params. absent when no 230 in window
                if evt.get("pumpSuspendedFlag"):
                    state["controlIq"] = "suspended"
                elif evt.get("closedLoopPreferred") and evt.get("sufficientClosedLoopParams"):
                    state["controlIq"] = "on"
                else:
                    state["controlIq"] = "off"

            elif name == "LID_CARTRIDGE_FILLED":
                vol = evt.get("insulinVolume") or evt.get("V2Volume")
                if vol and float(vol) > 0:
                    cartridge_fill_amount = float(vol)
                    cartridge_fill_ts = ts
                    # snapshot basal at fill time, everything before was old cartridge.
                    # only valid if the last dailyTotalBasal was seen on the fill's
                    # calendar day; a stale value from a prior day would over-subtract.
                    if (
                        last_seen_daily_basal_ts and ts
                        and last_seen_daily_basal_ts[:10] == ts[:10]
                    ):
                        basal_at_fill_time = last_seen_daily_basal
                    else:
                        basal_at_fill_time = 0.0
                    bolus_since_fill = 0.0
                    basal_daily_peaks = {}
                    prime_since_fill = 0.0

        # fuel-gauge ibc beats the hand-calibrated voltage table whenever any
        # event in the window carried it (voltage path stays for old uploads)
        if latest_ibc is not None:
            state["batteryPercent"] = latest_ibc
        # a charge-stopped event is a direct charge-completion signal, better
        # than inferring it from the battery-percent transition
        if charge_stopped_ts is not None:
            state["lastChargeTime"] = charge_stopped_ts

        # newest session start wins unless a stop came after it (session
        # stopped, none started yet); key stays absent in that case
        if cgm_start_ts is not None and cgm_start_seq > cgm_stop_seq:
            state["cgmSessionStart"] = cgm_start_ts

        # mobi carb fallback: no 48 events in the window means the wizard
        # messages are the only carb source
        state["carbsByDay"] = entered_carbs_by_day if saw_carbs_entered else wizard_carbs_by_day
        state["dailyCarbs"] = state["carbsByDay"].get(today_prefix, 0)

        # keep the newest 24h of cgm backup readings (288 at 5-min cadence)
        state["cgmReadings"] = state["cgmReadings"][-288:]

        # chart overlays, last 24h by pump-local timestamp (naive iso strings
        # compare lexicographically). completed boluses classify via their
        # wizard request msgs (64/66) by bolusid: carbs > 0 means food, carbs
        # 0/absent means manual correction. control-iq auto boluses skip the
        # request wizard entirely, so no matching 64/66 at all is best-effort
        # classified as an auto correction.
        cutoff = (datetime.now() - timedelta(hours=24)).isoformat()
        chart_events = []
        for ts, shown, units, bid in chart_boluses:
            req = bolus_requests.get(bid)
            if req is None:
                etype, carbs = "autoCorrection", None
            elif req.get("carbs"):
                etype, carbs = "food", round(req["carbs"])
            else:
                etype, carbs = "correction", None
            chart_events.append((ts, {"t": shown, "type": etype, "units": round(units, 2), "carbs": carbs}))
        chart_events += [(ts, {"t": shown, "type": "suspend", "units": None, "carbs": None})
                         for ts, shown in chart_suspends]
        chart_events += [(ts, {"t": shown, "type": "siteChange", "units": None, "carbs": None})
                         for ts, shown in chart_site_changes]
        state["chartEvents"] = [e for ts, e in sorted(chart_events, key=lambda pair: pair[0]) if ts >= cutoff]
        # basal_points are already chronological (seqNum walk); cap ~300
        state["basalSeries"] = [
            {"t": shown, "rate": rate} for ts, shown, rate in basal_points if ts >= cutoff
        ][-300:]

        # live commanded rate from 279 (u/h), zeroed while suspended. only
        # improves the between-upload estimate and the displayed rate; the
        # dailyTotalBasal accounting above stays ground truth for delivered
        # basal inside the upload window. lastBasalRate rides along as fallback
        if ciq_commanded_rate is not None:
            if pumping_suspended:
                state["currentBasalRate"] = 0.0
            else:
                state["currentBasalRate"] = round(ciq_commanded_rate / 1000.0, 3)

        if cartridge_fill_amount > 0:
            total_basal = sum(basal_daily_peaks.values())
            # pre-fill basal on the fill day came from the old cartridge, subtract it
            fill_day = cartridge_fill_ts[:10] if cartridge_fill_ts else ""
            if fill_day in basal_daily_peaks:
                basal_daily_peaks[fill_day] = max(0, basal_daily_peaks[fill_day] - basal_at_fill_time)
                total_basal = sum(basal_daily_peaks.values())
            total_used = bolus_since_fill + total_basal + prime_since_fill
            remaining = cartridge_fill_amount - total_used
            state["insulinRemaining"] = round(max(0, remaining), 1)

        if latest_utc:
            state["latestEventUtc"] = latest_utc[1]

        # by log order, not time: a pump clock set back would make a bolus
        # from before the snapshot look newer. an extended bolus is logged at
        # completion but delivered over hours, so the snapshot already holds
        # nearly all of it
        for i, b in enumerate(state["recentBoluses"]):
            b["afterSnapshot"] = i >= boluses_in_snapshot and b["type"] != "extended"

        # trim recentBoluses to last 5 hours (DIA window)
        if state.get("lastEventTimestamp"):
            try:
                last_evt = datetime.fromisoformat(state["lastEventTimestamp"])
                dia_cutoff = (last_evt - timedelta(hours=5)).isoformat()
                state["recentBoluses"] = [
                    b for b in state["recentBoluses"]
                    if b.get("timestamp", "") >= dia_cutoff
                ]
            except (ValueError, TypeError):
                pass  # unparseable snapshot time: keep them all; the curve zeroes old ones anyway

        if meta is None:
            meta = self.fetch_metadata()
        if meta and (meta.get("lastUploadedAt") or meta.get("maxDateWithEvents")):
            state["lastUploadedAt"] = meta.get("lastUploadedAt") or meta["maxDateWithEvents"]
        # pump-profile glucose thresholds and the site-change reminder
        # interval ride along when the profile has them
        if meta:
            for key in ("highThreshold", "lowThreshold", "siteChangeDays"):
                if meta.get(key) is not None:
                    state[key] = meta[key]

        with self._state_lock:
            self._pump_state = state
        return state

    def cached_pump_state(self) -> dict:
        """copy of the last extracted pump state. never triggers a network fetch."""
        with self._state_lock:
            return dict(self._pump_state)

    def close(self):
        """stop keeping the session: a renewal still running in a worker
        thread (a cancelled connect, a poller check) must not save it back
        after the user signed out or deleted everything"""
        self._closed = True
        self._on_session = None
        self.sess.close()

    def get_latest_pump_data(self) -> Optional[dict]:
        if self._pump_state:
            return self._pump_state
        with self._fetch_lock:
            # another caller may have finished the cold fetch while we waited
            if self._pump_state:
                return self._pump_state
            if (self._last_cold_attempt is not None
                    and time.monotonic() - self._last_cold_attempt < COLD_FETCH_RETRY_SECONDS):
                return None
            self._last_cold_attempt = time.monotonic()
            return self._cold_fetch()

    def _cold_fetch(self) -> Optional[dict]:
        log.info(f"[Tandem] No cached pump state, fetching fresh data (device_id={self.device_id})")
        now = datetime.now(timezone.utc)
        min_date = (now - timedelta(days=7)).strftime("%Y-%m-%d")
        max_date = (now + timedelta(days=1)).strftime("%Y-%m-%d")

        # connect() fetched the profile a moment ago; reuse it
        meta = self.fetch_metadata(max_age=META_REUSE_SECONDS)
        events = self.fetch_pump_events(min_date, max_date)
        if events:
            log.info(f"[Tandem] Got {len(events)} events from device {self.device_id}")
            return self.extract_pump_state(events, meta)
        log.warning(f"[Tandem] No event data returned for device {self.device_id}")
        return None
