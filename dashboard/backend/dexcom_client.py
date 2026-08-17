"""
dexcom glucose poller. wraps pydexcom with async polling + ws push.
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Callable, Optional

from pydexcom import Dexcom
from pydexcom.errors import AccountError, SessionError, DexcomError, ArgumentError

log = logging.getLogger("pumpdash")

POLL_INTERVAL = 60  # cgm updates every 5 min, 60s catches it fast
HISTORY_MINUTES = 1440  # 24h for avg bg / tir
HISTORY_MAX_COUNT = 288  # 12 per hour * 24 hours

TREND_ARROWS = {
    "DoubleUp": "⇈",
    "SingleUp": "↑",
    "FortyFiveUp": "↗",
    "Flat": "→",
    "FortyFiveDown": "↘",
    "SingleDown": "↓",
    "DoubleDown": "⇊",
    "NotComputable": "?",
    "RateOutOfRange": "-",
    "None": "-",
}

TREND_DESCRIPTIONS = {
    "DoubleUp": "Rising quickly",
    "SingleUp": "Rising",
    "FortyFiveUp": "Rising slightly",
    "Flat": "Steady",
    "FortyFiveDown": "Falling slightly",
    "SingleDown": "Falling",
    "DoubleDown": "Falling quickly",
    "NotComputable": "Unable to determine",
    "RateOutOfRange": "Rate out of range",
    "None": "None",
}


def reading_to_dict(reading) -> dict:
    """pydexcom reading to dict."""
    if reading is None:
        return None

    trend_dir = reading.trend_direction if hasattr(reading, "trend_direction") else "None"
    ts = reading.datetime if hasattr(reading, "datetime") else datetime.now(timezone.utc)

    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)

    age_seconds = (datetime.now(timezone.utc) - ts).total_seconds()

    return {
        "value": reading.value,
        "mmolL": round(reading.mmol_l, 1) if hasattr(reading, "mmol_l") else round(reading.value * 0.0555, 1),
        "trend": trend_dir,
        "trendArrow": TREND_ARROWS.get(trend_dir, "?"),
        "trendDescription": TREND_DESCRIPTIONS.get(trend_dir, "Unknown"),
        "timestamp": ts.isoformat(),
        "isStale": age_seconds > 600,  # >10 min
    }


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

    async def test_connection(self):
        """test creds, raises on failure."""
        loop = asyncio.get_event_loop()
        try:
            self.dexcom = await loop.run_in_executor(None, self._create_dexcom)
        except AccountError as e:
            msg = str(e).lower()
            if "password" in msg or "invalid" in msg:
                raise ConnectionError("Incorrect Dexcom username or password. Make sure this is the account of the person wearing the sensor, not a Follow/caregiver account.")
            elif "not found" in msg or "account" in msg:
                raise ConnectionError("Dexcom account not found. Check your username/email and make sure sharing is enabled in the Dexcom app.")
            else:
                raise ConnectionError(f"Dexcom login failed: {e}")
        except ArgumentError as e:
            raise ConnectionError(f"Invalid login details: {e}")
        except DexcomError as e:
            raise ConnectionError(f"Dexcom service error: {e}. Try again in a moment.")
        except Exception as e:
            raise ConnectionError(f"Could not connect to Dexcom: {e}")

        try:
            reading = await loop.run_in_executor(None, self.dexcom.get_current_glucose_reading)
            self._current_reading = reading_to_dict(reading)
        except SessionError:
            raise ConnectionError("Connected to Dexcom but couldn't fetch data. Make sure sharing is enabled and the CGM is active.")
        except Exception as e:
            # auth worked but no data, might be ok (sensor warmup etc)
            log.info(f"[Dexcom] Auth OK but no reading yet: {e}")
            self._current_reading = None

    def _create_dexcom(self) -> Dexcom:
        from pydexcom.const import Region
        region_map = {"us": Region.US, "ous": Region.OUS, "jp": Region.JP}
        return Dexcom(username=self.username, password=self.password, region=region_map.get(self.region, Region.US))

    def start(self, callback: Optional[Callable] = None):
        """start async polling loop."""
        self._callback = callback
        self._running = True
        self._task = asyncio.ensure_future(self._poll_loop())

    def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
            self._task = None

    def _merge_current_into_history(self, reading: Optional[dict]) -> bool:
        """upsert the latest reading into the history buffer so the chart never
        trails the big number. the 10-min bulk refetch is only a backfill pass;
        this is what keeps the tail of the series live."""
        self._history, changed = merge_reading(self._history, reading)
        return changed

    async def _poll_loop(self):
        """main polling loop."""
        loop = asyncio.get_event_loop()

        while self._running:
            try:
                if not self.dexcom:
                    self.dexcom = await loop.run_in_executor(None, self._create_dexcom)

                reading = await loop.run_in_executor(None, self.dexcom.get_current_glucose_reading)
                new_reading = reading_to_dict(reading)

                changed = (
                    self._current_reading is None
                    or new_reading is None
                    or new_reading.get("timestamp") != self._current_reading.get("timestamp")
                    or new_reading.get("value") != self._current_reading.get("value")
                )

                self._current_reading = new_reading

                # history is heavier, refetch it every 10th poll (~10 min) as a
                # backfill/reconcile pass. between refetches the current reading
                # is merged in below, so the series tail stays current.
                self._poll_count += 1
                history_changed = False

                if self._poll_count % 10 == 1:
                    try:
                        readings = await loop.run_in_executor(
                            None,
                            lambda: self.dexcom.get_glucose_readings(HISTORY_MINUTES, HISTORY_MAX_COUNT),
                        )
                        self._history = [reading_to_dict(r) for r in readings if r]
                        self._history.sort(key=lambda r: r["timestamp"] if r else "")
                        history_changed = True
                    except Exception as e:
                        log.warning(f"[Dexcom] History fetch error: {e}")

                if self._merge_current_into_history(new_reading):
                    history_changed = True

                # push when either half moved, not just the current reading, so
                # a refreshed history isn't held back by an unchanged value
                if (changed or history_changed) and self._callback:
                    state = self.get_current_state()
                    await self._callback({"type": "glucose_update", "data": state})

            except (SessionError, AccountError) as e:
                log.warning(f"[Dexcom] Poll auth error, recreating client: {e}")
                self.dexcom = None
            except Exception as e:
                log.warning(f"[Dexcom] Poll error: {e}")
                # some auth failures surface as generic exceptions, match by message
                if "session" in str(e).lower() or "auth" in str(e).lower():
                    self.dexcom = None

            await asyncio.sleep(POLL_INTERVAL)

    def get_current_state(self) -> dict:
        return {
            "current": self._current_reading,
            "history": self._history,
            "status": "connected" if self._current_reading else "waiting",
        }