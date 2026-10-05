"""dexcom share poller: pydexcom on a worker thread, pushing updates through a callback."""

import asyncio
import functools
import logging
from datetime import datetime, timezone
from typing import Callable, Optional

from pydexcom import Dexcom
from pydexcom.const import Region
from pydexcom.errors import AccountError, AccountErrorEnum, SessionError, DexcomError, ArgumentError

from errors import AUTH_RETRY_DELAYS, AuthError

log = logging.getLogger("pumpdash")

POLL_INTERVAL = 60  # cgm updates every 5 min, 60s catches it fast
REQUEST_TIMEOUT = 30  # seconds
HISTORY_MINUTES = 1440  # 24h for avg bg / tir
HISTORY_MAX_COUNT = 288  # 12 per hour * 24 hours

class _TimeoutDexcom(Dexcom):
    """pydexcom sends every request, including the login inside its
    constructor, without a timeout; a socket left hanging after sleep/resume
    would stall the poller forever. this gives its session a default timeout
    before the first request. relies on pydexcom 0.5's _get_session/_session,
    which requirements.txt pins."""

    def _get_session(self):
        if not getattr(self._session, "_pumpdash_timeout", False):
            self._session.request = functools.partial(self._session.request, timeout=REQUEST_TIMEOUT)
            self._session._pumpdash_timeout = True
        return super()._get_session()


def reading_to_dict(reading) -> Optional[dict]:
    """pydexcom reading -> {value, timestamp}, the two fields the dashboard
    uses (it computes its own trend). None when the reading has no usable
    time: stamping it "now" would show a stale value as fresh."""
    if reading is None:
        return None
    ts = getattr(reading, "datetime", None)
    if not isinstance(ts, datetime):
        log.warning("[Dexcom] Dropping a reading with no timestamp")
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    # utc so readings sort and merge as strings across a dst change
    return {"value": reading.value, "timestamp": ts.astimezone(timezone.utc).isoformat()}


def merge_reading(history: list[dict], reading: Optional[dict]) -> tuple[list[dict], bool]:
    """upsert a reading into a chronological history list, keyed on timestamp.

    Share's history endpoint can lag its own current-reading endpoint, so the
    newest sample often only exists on `current`. Merging it keeps the chart's
    last point and the big number describing the same sample.

    Returns (history, changed).
    """
    if not reading or not reading.get("timestamp"):
        return history, False
    ts = reading["timestamp"]
    for i in range(len(history) - 1, -1, -1):
        existing = history[i]
        if not existing:
            continue
        existing_ts = existing.get("timestamp", "")
        if existing_ts == ts:
            if existing.get("value") == reading.get("value"):
                return history, False
            history[i] = reading
            return history, True
        # chronological, so once we're past the timestamp there's no match
        if existing_ts < ts:
            break
    history = sorted([*history, reading], key=lambda r: r["timestamp"] if r else "")
    if len(history) > HISTORY_MAX_COUNT:
        history = history[-HISTORY_MAX_COUNT:]
    return history, True


class DexcomPoller:
    def __init__(self, username: str, password: str, region: str = "us"):
        self.username = username
        self.password = password
        self.region = region
        self.dexcom: Optional[Dexcom] = None
        self._current_reading: Optional[dict] = None
        self._history: list[dict] = []
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._callback: Optional[Callable] = None
        self._poll_count = 0
        # set when dexcom refuses the saved password mid-session. it is retried
        # on AUTH_RETRY_DELAYS, then polling stops: dexcom locks the account
        # after repeated failures, which also signs the user out of their app
        self.auth_rejected = False
        self._rejections = 0

    async def test_connection(self):
        """test creds, raises on failure (AuthError for rejected credentials)."""
        try:
            self.dexcom = await asyncio.to_thread(self._create_dexcom)
        except AccountError as e:
            if e.enum == AccountErrorEnum.MAX_ATTEMPTS:
                raise AuthError("Dexcom locked the account after too many sign-in attempts. Wait a while, then try again.")
            raise AuthError("Incorrect Dexcom username or password. Make sure this is the account of the person wearing the sensor, not a Follow/caregiver account.")
        except ArgumentError as e:
            raise AuthError(f"Invalid login details: {e}")
        except DexcomError as e:
            raise ConnectionError(f"Dexcom service error: {e}. Try again in a moment.")
        except Exception as e:
            raise ConnectionError(f"Could not connect to Dexcom: {e}")

        try:
            reading = await asyncio.to_thread(self.dexcom.get_current_glucose_reading)
            self._current_reading = reading_to_dict(reading)
        except SessionError:
            raise ConnectionError("Connected to Dexcom but couldn't fetch data. Make sure sharing is enabled and the CGM is active.")
        except Exception as e:
            # auth worked but no data, might be ok (sensor warmup etc)
            log.info(f"[Dexcom] Auth OK but no reading yet: {e}")
            self._current_reading = None

    def _create_dexcom(self) -> Dexcom:
        region = {"us": Region.US, "ous": Region.OUS, "jp": Region.JP}.get(self.region, Region.US)
        return _TimeoutDexcom(username=self.username, password=self.password, region=region)

    def start(self, callback: Optional[Callable] = None):
        self._callback = callback
        self._running = True
        self._task = asyncio.ensure_future(self._poll_loop())

    def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
            self._task = None

    async def _poll_loop(self):
        while self._running:
            try:
                if not self.dexcom:
                    self.dexcom = await asyncio.to_thread(self._create_dexcom)
                    self.auth_rejected = False
                    self._rejections = 0

                reading = await asyncio.to_thread(self.dexcom.get_current_glucose_reading)
                new_reading = reading_to_dict(reading)

                changed = (
                    self._current_reading is None
                    or new_reading is None
                    or new_reading.get("timestamp") != self._current_reading.get("timestamp")
                    or new_reading.get("value") != self._current_reading.get("value")
                )

                self._current_reading = new_reading

                # history is heavier: refetch it every 10th poll (~10 min) as a backfill pass
                self._poll_count += 1
                history_changed = False

                if self._poll_count % 10 == 1:
                    try:
                        readings = await asyncio.to_thread(
                            self.dexcom.get_glucose_readings, HISTORY_MINUTES, HISTORY_MAX_COUNT
                        )
                        self._history = sorted(
                            (d for d in map(reading_to_dict, readings) if d), key=lambda r: r["timestamp"]
                        )
                        history_changed = True
                    except Exception as e:
                        log.warning(f"[Dexcom] History fetch error: {e}")

                # merge every new reading so the chart's tail stays level with the big number
                self._history, merged = merge_reading(self._history, new_reading)
                history_changed = history_changed or merged

                # push when either half moved, not just the current reading, so
                # a refreshed history isn't held back by an unchanged value
                if (changed or history_changed) and self._callback:
                    state = self.get_current_state()
                    await self._callback({"type": "glucose_update", "data": state})

            except AccountError as e:
                self.dexcom = None
                self.auth_rejected = True
                if self._rejections >= len(AUTH_RETRY_DELAYS):
                    self._running = False
                    log.error(f"[Dexcom] Sign-in rejected ({e}); stopped until signed in again")
                    return
                delay = AUTH_RETRY_DELAYS[self._rejections]
                self._rejections += 1
                log.warning(f"[Dexcom] Sign-in rejected ({e}); trying once more in {delay // 60} min")
                await asyncio.sleep(delay - POLL_INTERVAL)
            except SessionError as e:
                log.warning(f"[Dexcom] Session expired, signing in again: {e}")
                self.dexcom = None
            except Exception as e:
                log.warning(f"[Dexcom] Poll error: {e}")

            await asyncio.sleep(POLL_INTERVAL)

    def get_current_state(self) -> dict:
        return {
            "current": self._current_reading,
            "history": self._history,
            "status": "connected" if self._current_reading else "waiting",
        }
