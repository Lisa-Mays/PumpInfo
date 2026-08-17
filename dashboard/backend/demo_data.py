"""
demo data generator. simulated glucose + pump state for UI development,
up to 24h of history.
"""

import asyncio
import random
import math
from datetime import datetime, timezone, timedelta
from typing import Callable, Optional

TREND_ARROWS = {
    "DoubleUp": "⇈", "SingleUp": "↑", "FortyFiveUp": "↗",
    "Flat": "→", "FortyFiveDown": "↘", "SingleDown": "↓",
    "DoubleDown": "⇊",
}

TREND_DESCRIPTIONS = {
    "DoubleUp": "Rising quickly", "SingleUp": "Rising",
    "FortyFiveUp": "Rising slightly", "Flat": "Steady",
    "FortyFiveDown": "Falling slightly", "SingleDown": "Falling",
    "DoubleDown": "Falling quickly",
}


class DemoGlucoseSimulator:
    """fake glucose data with sinusoidal drift + noise."""

    def __init__(self):
        self._base = 130.0
        self._phase = random.uniform(0, 2 * math.pi)
        self._amplitude = 40.0
        self._period = 7200       # ~2hr cycle
        self._noise = 8.0
        self._start_time = datetime.now(timezone.utc) - timedelta(hours=24)
        self._current_value = 130
        self._trend = "Flat"
        self._history: list[dict] = []
        # newest sample; always identical to self._history[-1] so the chart's
        # last point and the big number can never disagree
        self._current_reading: Optional[dict] = None
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._callback: Optional[Callable] = None

        self._generate_history(hours=24)

    @staticmethod
    def _bucket(ts: datetime) -> datetime:
        """floor to the 5-min sample grid a real CGM reports on."""
        return ts.replace(minute=ts.minute - ts.minute % 5, second=0, microsecond=0)

    def _generate_history(self, hours: int = 24):
        """prefill history at 5-min intervals."""
        now = self._bucket(datetime.now(timezone.utc))
        readings_count = hours * 12  # 12 per hour at 5-min intervals
        self._current_value = 130  # reset for clean generation
        for i in range(readings_count, -1, -1):
            ts = now - timedelta(minutes=i * 5)
            elapsed = (ts - self._start_time).total_seconds()
            value = self._calc_glucose(elapsed)
            self._history.append(self._make_reading(value, ts))

        if self._history:
            self._current_value = self._history[-1]["value"]
            self._current_reading = self._history[-1]

    def _calc_glucose(self, elapsed_seconds: float) -> int:
        """sinusoidal glucose with noise, clamped 45-350."""
        # Primary wave: ~2hr cycle (post-meal)
        primary = math.sin(2 * math.pi * elapsed_seconds / self._period + self._phase)
        # Secondary wave: ~6hr slow drift (diurnal)
        secondary = 0.4 * math.sin(2 * math.pi * elapsed_seconds / 21600 + self._phase * 0.7)
        # Tertiary: ~12hr overnight pattern
        tertiary = 0.2 * math.sin(2 * math.pi * elapsed_seconds / 43200)

        value = self._base + self._amplitude * (primary + secondary + tertiary) + random.gauss(0, self._noise)
        return max(45, min(350, round(value)))

    def _calc_trend(self, new_val: int, old_val: int) -> str:
        diff = new_val - old_val
        if diff > 15: return "DoubleUp"
        if diff > 8: return "SingleUp"
        if diff > 3: return "FortyFiveUp"
        if diff < -15: return "DoubleDown"
        if diff < -8: return "SingleDown"
        if diff < -3: return "FortyFiveDown"
        return "Flat"

    def _make_reading(self, value: int, ts: datetime) -> dict:
        trend = self._calc_trend(value, self._current_value) if self._current_value else "Flat"
        self._current_value = value
        self._trend = trend
        return {
            "value": value,
            "mmolL": round(value * 0.0555, 1),
            "trend": trend,
            "trendArrow": TREND_ARROWS.get(trend, "→"),
            "trendDescription": TREND_DESCRIPTIONS.get(trend, "Steady"),
            "timestamp": ts.isoformat(),
            "isStale": False,
        }

    def start(self, callback: Optional[Callable] = None):
        self._callback = callback
        self._running = True
        self._task = asyncio.ensure_future(self._poll_loop())

    def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()

    async def _poll_loop(self):
        """wake every 60s; emit a new sample when the 5-min grid advances."""
        while self._running:
            try:
                bucket = self._bucket(datetime.now(timezone.utc))
                last_ts = self._history[-1]["timestamp"] if self._history else None

                if last_ts != bucket.isoformat():
                    elapsed = (bucket - self._start_time).total_seconds()
                    reading = self._make_reading(self._calc_glucose(elapsed), bucket)
                    self._history.append(reading)
                    self._current_reading = reading
                    # keep max 288 readings (24hrs)
                    if len(self._history) > 288:
                        self._history = self._history[-288:]

                    if self._callback:
                        await self._callback({
                            "type": "glucose_update",
                            "data": self.get_current_state(),
                        })
            except Exception as e:
                print(f"[Demo] Error: {e}")

            await asyncio.sleep(60)

    def get_current_state(self, hours: int = 24) -> dict:
        """current reading + history for requested hours. `current` is the last
        entry of `history`, never a separately generated sample."""
        cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
        filtered = [r for r in self._history if r["timestamp"] >= cutoff.isoformat()]
        return {
            "current": self._current_reading,
            "history": filtered,
            "status": "connected",
        }


def generate_demo_pump_state() -> dict:
    """fake pump status data."""
    now = datetime.now(timezone.utc)

    # chart overlay markers spread over the demo window
    suspend_at = now - timedelta(hours=6)
    chart_events = [
        {"t": (now - timedelta(hours=20)).isoformat(), "type": "siteChange", "units": None, "carbs": None},
        {"t": (now - timedelta(hours=8)).isoformat(), "type": "food", "units": 3.1, "carbs": 30},
        {"t": suspend_at.isoformat(), "type": "suspend", "units": None, "carbs": None},
        {"t": (now - timedelta(hours=5)).isoformat(), "type": "correction", "units": 1.5, "carbs": None},
        {"t": (now - timedelta(hours=3)).isoformat(), "type": "food", "units": 5.2, "carbs": 45},
        {"t": (now - timedelta(minutes=90)).isoformat(), "type": "autoCorrection", "units": 0.6, "carbs": None},
    ]

    # basal wiggling 0.3-0.9 u/h at 5-min cadence, zeroed 30min after suspend
    basal_series = []
    for i in range(288):
        t = now - timedelta(minutes=(287 - i) * 5)
        if suspend_at <= t < suspend_at + timedelta(minutes=30):
            rate = 0.0
        else:
            rate = round(0.6 + 0.3 * math.sin(i / 10), 2)
        basal_series.append({"t": t.isoformat(), "rate": rate})

    return {
        "batteryPercent": random.randint(55, 95),
        "insulinRemaining": round(random.uniform(80, 200), 1),
        "lastChargeTime": (now - timedelta(hours=random.randint(6, 36))).isoformat(),
        "lastSiteChange": (now - timedelta(hours=random.randint(12, 60))).isoformat(),
        "cgmSessionStart": (now - timedelta(days=8)).isoformat(),
        "lastUploadedAt": (now - timedelta(minutes=random.randint(3, 20))).isoformat(),
        "lastBolus": {
            "units": round(random.uniform(0.5, 6.0), 2),
            "carbs": random.choice([15, 25, 30, 45, 60, None]),
            "timestamp": (now - timedelta(minutes=random.randint(30, 180))).isoformat(),
            "type": "standard",
        },
        "iob": round(random.uniform(0.2, 4.5), 2),
        "dailyCarbs": random.randint(80, 220),
        "currentBasalRate": 0.5,
        "userMode": "standard",
        "controlIq": "on",
        "highThreshold": 180,
        "lowThreshold": 70,
        "siteChangeDays": 3,
        "chartEvents": chart_events,
        "basalSeries": basal_series,
    }