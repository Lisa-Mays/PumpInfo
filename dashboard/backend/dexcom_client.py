"""
Dexcom real-time glucose poller.
Uses pydexcom for the Share API, wraps it with async polling + WebSocket push.
Polls every 30 seconds to catch new readings ASAP (CGM reads every 5 min).
"""

import asyncio
import threading
from datetime import datetime, timezone
from typing import Callable, Optional, Awaitable

from pydexcom import Dexcom
from pydexcom.errors import AccountError, SessionError, DexcomError, ArgumentError

POLL_INTERVAL = 60  # seconds — CGM updates every 5 min, 60s catches it quickly without hammering API
HISTORY_MINUTES = 1440  # 24 hours — always keep full day for Avg BG / TIR calculations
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
    """Convert a pydexcom GlucoseReading to a serializable dict."""
    if reading is None:
        return None

    trend_dir = reading.trend_direction if hasattr(reading, "trend_direction") else "None"
    ts = reading.datetime if hasattr(reading, "datetime") else datetime.now(timezone.utc)

    # Make timezone-aware if naive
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

    async def test_connection(self):
        """Test that credentials work. Raises with friendly message on failure."""
        loop = asyncio.get_event_loop()
        try:
            self.dexcom = await loop.run_in_executor(None, self._create_dexcom)
        except AccountError as e:
            msg = str(e).lower()
            if "password" in msg or "invalid" in msg:
                raise ConnectionError("Incorrect Dexcom username or password. Use the same login as Dexcom Follow or the Dexcom app.")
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
            # Auth worked but no data — might be OK (sensor warmup, etc)
            print(f"[Dexcom] Auth OK but no reading yet: {e}")
            self._current_reading = None

    def _create_dexcom(self) -> Dexcom:
        from pydexcom.const import Region
        region_map = {"us": Region.US, "ous": Region.OUS, "jp": Region.JP}
        return Dexcom(username=self.username, password=self.password, region=region_map.get(self.region, Region.US))

    def start(self, callback: Optional[Callable] = None):
        """Start the async polling loop."""
        self._callback = callback
        self._running = True
        self._task = asyncio.ensure_future(self._poll_loop())

    def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
            self._task = None

    async def _poll_loop(self):
        """Main polling loop — runs every 30 seconds."""
        loop = asyncio.get_event_loop()

        while self._running:
            try:
                # Ensure dexcom client exists
                if not self.dexcom:
                    self.dexcom = await loop.run_in_executor(None, self._create_dexcom)

                # Fetch current reading
                reading = await loop.run_in_executor(None, self.dexcom.get_current_glucose_reading)
                new_reading = reading_to_dict(reading)

                # Only broadcast if value changed or new timestamp
                changed = (
                    self._current_reading is None
                    or new_reading is None
                    or new_reading.get("timestamp") != self._current_reading.get("timestamp")
                    or new_reading.get("value") != self._current_reading.get("value")
                )

                self._current_reading = new_reading

                # Fetch history less frequently (piggyback every 5th poll)
                if not hasattr(self, "_poll_count"):
                    self._poll_count = 0
                self._poll_count += 1

                if self._poll_count % 10 == 1:  # Every ~5 min
                    try:
                        readings = await loop.run_in_executor(
                            None,
                            lambda: self.dexcom.get_glucose_readings(HISTORY_MINUTES, HISTORY_MAX_COUNT),
                        )
                        self._history = [reading_to_dict(r) for r in readings if r]
                        self._history.sort(key=lambda r: r["timestamp"] if r else "")
                    except Exception as e:
                        print(f"[Dexcom] History fetch error: {e}")

                # Push to WebSocket clients
                if changed and self._callback:
                    state = self.get_current_state()
                    await self._callback({"type": "glucose_update", "data": state})

            except Exception as e:
                print(f"[Dexcom] Poll error: {e}")
                # On auth errors, recreate client
                if "session" in str(e).lower() or "auth" in str(e).lower():
                    self.dexcom = None

            await asyncio.sleep(POLL_INTERVAL)

    def get_current_state(self) -> dict:
        return {
            "current": self._current_reading,
            "history": self._history,
            "status": "connected" if self._current_reading else "waiting",
        }