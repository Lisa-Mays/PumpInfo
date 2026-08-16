"""
tandem mobi pump api client.
same pkce auth flow as the original get_mobi_events.py port, but data now
comes from the bff endpoints (api/reports/bff/...) that replaced the retired
reportsfacade endpoints in august 2026. events arrive as json, already
decoded server-side; normalize_pump_log_event() maps them into the exact
dict shape the old binary event_decoder produced so extract_pump_state and
everything downstream is unchanged.
"""

import os
import json
import base64
import logging
import threading
import urllib.parse
import time
import hashlib
from datetime import datetime, timezone, timedelta
from typing import Optional

import jwt
import requests
from jwt.algorithms import RSAAlgorithm
from jwt import exceptions as jwt_exceptions
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from event_decoder import battery_percent_lookup

LOGIN = "https://tdcservices.tandemdiabetes.com/accounts/api/login"
AUTH = "https://tdcservices.tandemdiabetes.com/accounts/api/connect/authorize"
TOKEN = "https://tdcservices.tandemdiabetes.com/accounts/api/connect/token"
JWKS = "https://tdcservices.tandemdiabetes.com/accounts/api/.well-known/openid-configuration/jwks"
SRC = "https://source.tandemdiabetes.com"
CID = "0oa27ho9tpZE9Arjy4h7"
REDIR = "https://sso.tandemdiabetes.com/auth/callback"
HDR = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
JWT_LEEWAY_SECONDS = 300

log = logging.getLogger("pumpdash")

REQUEST_TIMEOUT = 30  # prevents indefinite hangs on windows


def _new_session() -> requests.Session:
    s = requests.Session()
    s.mount("https://", HTTPAdapter(max_retries=Retry(total=3, backoff_factor=0.5)))
    return s


def _token_expired(tok: str) -> bool:
    try:
        payload = jwt.decode(tok, options={"verify_signature": False})
        return payload.get("exp", 0) < time.time() + 60
    except Exception:
        return True


# control-iq user mode values. not officially documented; inferred from
# observed transitions (usermode 1 overnight-adjacent, 1 -> 2 mid-afternoon),
# so flip the values here if the t:connect app disagrees. unknown -> standard.
USER_MODES = {0: "standard", 1: "sleep", 2: "exercise"}

# eventCode -> (event name, {api eventProperties key: legacy key}).
# names and legacy keys mirror what event_decoder.DECODERS produced from the
# old binary feed, so extract_pump_state and the debug endpoints need zero
# changes. the codes here double as the eventIds requested from pump-logs
# (same set the old code requested via sorted(DECODERS)). 34/35/271 are new
# bff-only battery events with no binary-decoder counterpart; their ibc
# fuel-gauge percent supersedes the liPoMV voltage-table estimate.
EVENT_MAP: dict = {
    3: ("LID_BASAL_RATE_CHANGE", {
        "commandedBasalRate": "commandedbasalrate",
        "baseBasalRate": "basebasalrate",
    }),
    4: ("LID_ALERT_ACTIVATED", {
        "alertId": "alertidRaw",
        "param1": "param1",
        "param2": "param2",
    }),
    5: ("LID_ALARM_ACTIVATED", {
        "alarmId": "alarmidRaw",
        "param1": "param1",
    }),
    6: ("LID_MALFUNCTION_ACTIVATED", {"malfId": "malfidRaw"}),
    11: ("LID_PUMPING_SUSPENDED", {"suspendReason": "suspendreasonRaw"}),
    12: ("LID_PUMPING_RESUMED", {}),
    13: ("LID_TIME_CHANGED", {"timePrior": "timeprior", "timeAfter": "timeafter"}),
    14: ("LID_DATE_CHANGED", {"datePrior": "dateprior", "dateAfter": "dateafter"}),
    16: ("LID_BG_READING_TAKEN", {"bg": "BG", "iob": "IOB"}),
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
    26: ("LID_ALERT_CLEARED", {"alertId": "alertidRaw"}),
    28: ("LID_ALARM_CLEARED", {"alarmId": "alarmidRaw"}),
    33: ("LID_CARTRIDGE_FILLED", {
        "insulinVolume": "insulinVolume",  # plain units (observed 38)
        "v2Volume": "V2Volume",
    }),
    34: ("LID_CHARGE_STARTED", {"ibc": "ibc", "liPoMV": "liPoMV"}),
    35: ("LID_CHARGE_STOPPED", {"ibc": "ibc", "liPoMV": "liPoMV"}),
    36: ("LID_USB_CONNECTED", {}),
    37: ("LID_USB_DISCONNECTED", {}),
    48: ("LID_CARBS_ENTERED", {"carbAmount": "carbs", "carbs": "carbs"}),
    53: ("LID_SHELF_MODE", {}),
    55: ("LID_BOLUS_ACTIVATED", {
        "bolusId": "bolusid",
        "iob": "IOB",
        "bolusSize": "bolusSize",
    }),
    59: ("LID_BOLEX_ACTIVATED", {"bolusId": "bolusid", "bolexSize": "bolexSize"}),
    61: ("LID_CANNULA_FILLED", {"primeSize": "PrimeSize"}),
    # bolus wizard request msgs 1 and 3; feed the chart markers ONLY. carbs
    # totals (dailyCarbs/lastCarbs) still come from 48 alone, so pumps that
    # emit both never double count. the mobi never emits 48 (tandem source
    # itself does not even request it); its carbs live in 64's carbAmount.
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
# deliberately excluded: 63 (tubing filled) and 65 (bolus requested msg2);
# the pipeline consumes neither.


def normalize_pump_log_event(raw_evt: dict) -> Optional[dict]:
    """convert one bff pump-logs json event into the legacy decoder dict.

    pumpDateTime is naive pump-local time (same semantics as the old binary
    decoder's timestamps) and is passed through verbatim. returns None for
    event codes the pipeline does not consume.
    """
    entry = EVENT_MAP.get(raw_evt.get("eventCode"))
    if entry is None:
        return None
    name, prop_map = entry
    props = raw_evt.get("eventProperties") or {}
    evt = {
        "name": name,
        "timestamp": raw_evt.get("pumpDateTime"),
        "seqNum": raw_evt.get("sequenceNumber"),
    }
    for api_key, legacy_key in prop_map.items():
        if api_key in props:
            evt[legacy_key] = props[api_key]
    if name == "LID_DAILY_BASAL":
        # liPoMV is battery millivolts, feeds the same lookup table the
        # binary decoder used on its raw battery reading. only a fallback now:
        # extract_pump_state prefers the fuel-gauge ibc when any event has it
        mv = props.get("liPoMV")
        if mv is not None:
            evt["batteryRaw"] = mv
            evt["batteryLipoMilliVolts"] = mv
            evt["batteryPercentAppRounded"] = battery_percent_lookup(mv)
    return evt


class TandemManager:
    def __init__(self, email: str, password: str):
        self.email = email
        self.password = password
        self.access_token: Optional[str] = None
        self.id_token: Optional[str] = None
        self.pumper_id: Optional[str] = None
        self.device_id: Optional[str] = None
        self.sess = _new_session()
        self._last_events: list[dict] = []
        self._pump_state: dict = {}
        self._last_error: Optional[str] = None
        self._lock = threading.Lock()

    def authenticate(self, force: bool = False) -> bool:
        """pkce oauth login."""
        with self._lock:
            return self._authenticate_locked(force)

    def _authenticate_locked(self, force: bool = False) -> bool:
        try:
            if not force and self.access_token and not _token_expired(self.access_token):
                return True

            # pre-login
            self.sess.post(
                LOGIN,
                json={"username": self.email, "password": self.password},
                headers={**HDR, "Referer": AUTH},
                timeout=REQUEST_TIMEOUT,
            ).raise_for_status()

            # PKCE
            verifier = base64.urlsafe_b64encode(os.urandom(64)).decode().rstrip("=")
            challenge = base64.urlsafe_b64encode(
                hashlib.sha256(verifier.encode()).digest()
            ).decode().rstrip("=")

            auth_url = (
                f"{AUTH}?client_id={CID}&response_type=code"
                f"&scope=openid%20profile%20email"
                f"&redirect_uri={urllib.parse.quote_plus(REDIR)}"
                f"&code_challenge={challenge}&code_challenge_method=S256"
            )
            final_url = self.sess.get(auth_url, headers=HDR, allow_redirects=True, timeout=REQUEST_TIMEOUT).url
            code = urllib.parse.parse_qs(urllib.parse.urlparse(final_url).query)["code"][0]

            # exchange code for tokens
            tok = self.sess.post(
                TOKEN,
                data={
                    "grant_type": "authorization_code",
                    "client_id": CID,
                    "code": code,
                    "redirect_uri": REDIR,
                    "code_verifier": verifier,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=REQUEST_TIMEOUT,
            ).json()

            self.access_token = tok["access_token"]
            self.id_token = tok["id_token"]

            # verify id_token with leeway; extract pumperId
            kid = jwt.get_unverified_header(self.id_token)["kid"]
            jwk_set = self.sess.get(JWKS, timeout=REQUEST_TIMEOUT).json()["keys"]
            key = next(RSAAlgorithm.from_jwk(json.dumps(k)) for k in jwk_set if k["kid"] == kid)

            try:
                claims = jwt.decode(
                    self.id_token, key=key, algorithms=["RS256"],
                    audience=CID, leeway=JWT_LEEWAY_SECONDS,
                    options={"require": ["exp", "iat", "aud"]},
                )
            except jwt_exceptions.ImmatureSignatureError:
                time.sleep(2)
                claims = jwt.decode(
                    self.id_token, key=key, algorithms=["RS256"],
                    audience=CID, leeway=JWT_LEEWAY_SECONDS,
                )

            self.pumper_id = claims["pumperId"]
            log.info("[Tandem] Authenticated")
            return True

        except requests.HTTPError as e:
            status = e.response.status_code if e.response is not None else 0
            if status == 401 or status == 403:
                raise ConnectionError("Incorrect Tandem email or password. Use your t:connect / source.tandemdiabetes.com login.")
            elif status == 404:
                raise ConnectionError("Tandem account not found. Check your email address.")
            else:
                raise ConnectionError(f"Tandem login failed (HTTP {status}). Try again in a moment.")
        except KeyError as e:
            if "code" in str(e):
                raise ConnectionError("Incorrect Tandem email or password. Use your t:connect / source.tandemdiabetes.com login.")
            raise ConnectionError(f"Tandem login failed: unexpected response. {e}")
        except Exception as e:
            raise ConnectionError(f"Could not connect to Tandem: {e}")

    def _authorized_get(self, url: str) -> requests.Response:
        """get with one re-auth retry on 401 or 403.

        the bff endpoints return 401 problem-details json when the bearer is
        missing or expired. 403 is the waf/stale-session behavior; retry once
        with a fresh token, then let raise_for_status surface it.
        """
        headers = {**HDR, "Authorization": f"Bearer {self.access_token}"}
        resp = self.sess.get(url, headers=headers, timeout=REQUEST_TIMEOUT)

        if resp.status_code in (401, 403):
            if self.authenticate(force=True):
                headers["Authorization"] = f"Bearer {self.access_token}"
                resp = self.sess.get(url, headers=headers, timeout=REQUEST_TIMEOUT)

        resp.raise_for_status()
        return resp

    def fetch_metadata(self) -> Optional[dict]:
        """device discovery via the bff pumper profile.

        returns {"lastUploadedAt", "maxDateWithEvents"}, the two keys the
        poller and extract_pump_state consume (names kept from the retired
        pumpeventmetadata endpoint), plus "highThreshold"/"lowThreshold",
        the user's configured glucose thresholds (mg/dL) from the profile,
        and "siteChangeDays", the pump's site-change reminder interval.
        also sets self.device_id to the assignmentId of the pump with the
        newest upload.
        """
        if not self.pumper_id:
            return None
        try:
            url = f"{SRC}/api/reports/bff/pumper/{self.pumper_id}"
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

            reminders = ((data.get("settings") or {}).get("details") or {}).get("reminders") or {}
            return {
                "lastUploadedAt": best.get("lastUploadDate"),
                "maxDateWithEvents": best.get("maxDateOfEvents"),
                "highThreshold": data.get("highGlucoseThreshold"),
                "lowThreshold": data.get("lowGlucoseThreshold"),
                "siteChangeDays": reminders.get("siteChangeDays"),
            }
        except Exception as e:
            log.warning(f"[Tandem] Metadata error: {e}")
            return None

    def fetch_pump_events(self, min_date: str, max_date: str) -> Optional[list[dict]]:
        """fetch events from bff pump-logs and normalize to legacy dicts.

        min_date/max_date are YYYY-MM-DD (same window the callers always
        passed); they become the endpoint's startDate/endDate bounds. returns
        a list ready for extract_pump_state, or None on failure.
        """
        if not self.pumper_id:
            return None

        if not self.device_id:
            self.fetch_metadata()
        if not self.device_id:
            return None

        # only request events the pipeline consumes; EVENT_MAP is the single
        # source of truth for which event ids are useful
        event_ids = ",".join(str(i) for i in sorted(EVENT_MAP))

        url = (
            f"{SRC}/api/reports/bff/pump-logs/{self.device_id}"
            f"?pumperId={self.pumper_id}"
            f"&startDate={min_date}T00:00:00Z&endDate={max_date}T23:59:59Z"
            f"&eventIds={event_ids}"
        )

        try:
            log.info(f"[Tandem] Fetching events {min_date} to {max_date}")
            payload = self._authorized_get(url).json()
            raw_events = payload.get("events") or []
            # cgm sessions run ~10 days, longer than the main window, so the
            # newest 394 is usually outside it; one extra request 12 days back
            # for just 394/447, deduped by sequenceNumber against the overlap
            cgm_min = (datetime.now(timezone.utc) - timedelta(days=12)).strftime("%Y-%m-%d")
            cgm_url = (
                f"{SRC}/api/reports/bff/pump-logs/{self.device_id}"
                f"?pumperId={self.pumper_id}"
                f"&startDate={cgm_min}T00:00:00Z&endDate={max_date}T23:59:59Z"
                f"&eventIds=394,447"
            )
            cgm_raw = self._authorized_get(cgm_url).json().get("events") or []
            seen_seq = {e.get("sequenceNumber") for e in raw_events}
            raw_events += [e for e in cgm_raw if e.get("sequenceNumber") not in seen_seq]
            events = []
            for raw_evt in raw_events:
                evt = normalize_pump_log_event(raw_evt)
                if evt is not None:
                    events.append(evt)
            log.info(f"[Tandem] Got {len(events)} events ({len(raw_events)} raw)")
            self._last_error = None
            return events
        except Exception as e:
            import traceback
            tb = traceback.format_exc()
            self._last_error = f"{type(e).__name__}: {e}\n{tb}"
            log.error(f"[Tandem] event fetch error: {e}\n{tb}")
            return None

    def extract_pump_state(self, events: list[dict], meta: Optional[dict] = None) -> dict:
        """walk events and extract latest pump state.

        pass `meta` (a fetch_metadata result) if the caller already has it,
        otherwise it is fetched here to fill in lastUploadedAt.
        """
        # deduplicate by sequence number (overlapping upload windows can repeat events)
        seen = set()
        deduped = []
        for evt in events:
            sn = evt.get("seqNum")
            if sn is not None and sn in seen:
                continue
            if sn is not None:
                seen.add(sn)
            deduped.append(evt)
        events = deduped
        with self._lock:
            self._last_events = events
        state = {
            "batteryPercent": None,
            "insulinRemaining": None,
            "lastChargeTime": None,
            "lastSiteChange": None,
            "lastBolus": None,
            "lastCarbs": None,
            "iob": None,
            "dailyCarbs": 0,
            "lastBasalRate": None,
            "lastEventTimestamp": None,
            "activeExtendedBolus": None,
            "recentBoluses": [],  # last 5h of bolus deliveries for per-dose IOB decay
            "cgmReadings": [],  # pump-seen cgm readings, dexcom-outage backup
        }

        # timestamps are naive local, ts[:10] gives local date
        today_prefix = datetime.now().strftime("%Y-%m-%d")

        prev_battery_pct = None
        latest_ibc = None  # newest fuel-gauge percent seen (events 34/35/81/271)
        charge_stopped_ts = None  # newest LID_CHARGE_STOPPED timestamp
        sorted_events = sorted(events, key=lambda e: e.get("seqNum", 0))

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
        chart_boluses = []  # (ts, delivered units, bolusid) from 20/21
        bolus_requests: dict = {}  # bolusid -> {"carbs"} from wizard msgs 64/66
        chart_suspends = []  # LID_PUMPING_SUSPENDED timestamps
        chart_site_changes = []  # LID_CANNULA_FILLED timestamps
        basal_points = []  # (ts, u/h) from 279 plus suspend/resume synthesis
        last_basal_uh = None  # newest 279 rate in u/h, restored at resume
        wizard_daily_carbs = 0  # carbs summed from 64 wizard messages (mobi path)
        wizard_last_carbs = None
        saw_carbs_entered = False  # any 48 events -> 48 owns the carb totals

        for evt in sorted_events:
            name = evt.get("name", "")
            ts = evt.get("timestamp")

            # ibc is the pump's own displayed percent; events are seqNum-sorted
            # so the last one seen wins
            if evt.get("ibc") is not None:
                latest_ibc = evt["ibc"]
            if name == "LID_CHARGE_STOPPED" and ts:
                charge_stopped_ts = ts

            if name == "LID_DAILY_BASAL":
                pct = evt.get("batteryPercentAppRounded")
                state["batteryPercent"] = pct
                iob_val = evt.get("iob")
                state["iob"] = round(iob_val, 2) if iob_val is not None else None
                state["lastBasalRate"] = evt.get("lastBasalRate")
                state["lastEventTimestamp"] = ts

                # <=95 to 100 transition walk, fallback for uploads without
                # charge events (35 overrides after the loop)
                if pct is not None and pct == 100:
                    if prev_battery_pct is not None and prev_battery_pct <= 95:
                        state["lastChargeTime"] = ts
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
                    "timestamp": ts,
                    "type": "standard",
                }
                if cartridge_fill_ts and ts and ts >= cartridge_fill_ts:
                    bolus_since_fill += delivered
                if delivered > 0 and ts:
                    state["recentBoluses"].append({
                        "units": round(delivered, 2),
                        "timestamp": ts,
                        "type": "standard",
                    })
                    chart_boluses.append((ts, delivered, evt.get("bolusid")))

            elif name == "LID_BOLEX_ACTIVATED":
                ext_size = round(evt.get("bolexSize", 0), 2)
                state["activeExtendedBolus"] = {
                    "bolusid": evt.get("bolusid"),
                    "units": ext_size,
                    "timestamp": ts,
                }
                # within 120s of last standard bolus = combo, combine them
                last = state.get("lastBolus")
                if last and ts and last.get("timestamp") and ext_size > 0:
                    try:
                        last_time = datetime.fromisoformat(last["timestamp"])
                        this_time = datetime.fromisoformat(ts)
                        if abs((this_time - last_time).total_seconds()) < 120:
                            state["lastBolus"] = {
                                "units": round(last["units"] + ext_size, 2),
                                "timestamp": last["timestamp"],
                                "type": "combo",
                            }
                    except (ValueError, TypeError):
                        pass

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
                    chart_boluses.append((ts, delivered, evt.get("bolusid")))

            elif name in ("LID_BOLUS_REQ1", "LID_BOLUS_REQ3"):
                bid = evt.get("bolusid")
                if bid is not None:
                    req = bolus_requests.setdefault(bid, {})
                    if evt.get("carbs") is not None:
                        req["carbs"] = evt["carbs"]
                # the mobi never emits 48; its carbs live in the wizard's
                # carbAmount. count these unless 48 events also appear
                # (then 48 wins below to avoid double counting)
                if name == "LID_BOLUS_REQ1" and evt.get("carbs"):
                    carbs = evt["carbs"]
                    wizard_last_carbs = {"carbs": round(carbs), "timestamp": ts}
                    if ts and ts[:10] == today_prefix:
                        wizard_daily_carbs += round(carbs)

            elif name == "LID_CARBS_ENTERED":
                carbs = evt.get("carbs", 0)
                state["lastCarbs"] = {"carbs": round(carbs), "timestamp": ts}
                saw_carbs_entered = True
                if ts and ts[:10] == today_prefix:
                    state["dailyCarbs"] += round(carbs)

            elif name == "LID_CANNULA_FILLED":
                state["lastSiteChange"] = ts
                if ts:
                    chart_site_changes.append(ts)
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
                        basal_points.append((ts, last_basal_uh))

            elif name == "LID_PUMPING_SUSPENDED":
                pumping_suspended = True
                if ts:
                    chart_suspends.append(ts)
                    basal_points.append((ts, 0.0))

            elif name == "LID_PUMPING_RESUMED":
                pumping_suspended = False
                if ts and last_basal_uh is not None:
                    basal_points.append((ts, last_basal_uh))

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
                        "timestamp": ts,
                        "rate": evt.get("rate"),
                    })

            elif name == "LID_CGM_SESSION_STARTED":
                if ts:
                    cgm_start_ts = ts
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
                    # new cartridge, reset counters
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
        if not saw_carbs_entered:
            state["dailyCarbs"] = wizard_daily_carbs
            if wizard_last_carbs is not None:
                state["lastCarbs"] = wizard_last_carbs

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
        for ts, units, bid in chart_boluses:
            req = bolus_requests.get(bid)
            if req is None:
                etype, carbs = "autoCorrection", None
            elif req.get("carbs"):
                etype, carbs = "food", round(req["carbs"])
            else:
                etype, carbs = "correction", None
            chart_events.append(
                {"t": ts, "type": etype, "units": round(units, 2), "carbs": carbs})
        chart_events += [{"t": ts, "type": "suspend", "units": None, "carbs": None}
                         for ts in chart_suspends]
        chart_events += [{"t": ts, "type": "siteChange", "units": None, "carbs": None}
                         for ts in chart_site_changes]
        state["chartEvents"] = sorted(
            (e for e in chart_events if e["t"] >= cutoff), key=lambda e: e["t"])
        # basal_points are already chronological (seqNum walk); cap ~300
        state["basalSeries"] = [
            {"t": ts, "rate": rate} for ts, rate in basal_points if ts >= cutoff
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
                pass

        # attach last upload time (when pump last had new data)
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

        with self._lock:
            self._pump_state = state
        return state

    def cached_pump_state(self) -> dict:
        """copy of the last extracted pump state. never triggers a network fetch."""
        with self._lock:
            return dict(self._pump_state)

    def close(self):
        """release the underlying requests session."""
        self.sess.close()

    def get_latest_pump_data(self) -> Optional[dict]:
        if self._pump_state:
            return self._pump_state

        log.info(f"[Tandem] No cached pump state, fetching fresh data (device_id={self.device_id})")
        now = datetime.now(timezone.utc)
        min_date = (now - timedelta(days=7)).strftime("%Y-%m-%d")
        max_date = (now + timedelta(days=1)).strftime("%Y-%m-%d")

        meta = self.fetch_metadata()
        events = self.fetch_pump_events(min_date, max_date)
        if events:
            log.info(f"[Tandem] Got {len(events)} events from device {self.device_id}")
            return self.extract_pump_state(events, meta)
        log.warning(f"[Tandem] No event data returned for device {self.device_id}")
        return None
