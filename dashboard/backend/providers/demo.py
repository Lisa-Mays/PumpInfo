"""demo providers: simulated cgm + pump so the app runs with no accounts."""

import logging
from typing import Callable, Optional

from demo_data import DemoGlucoseSimulator, generate_demo_pump_state
from tandem_poller import DemoTandemPoller
from .base import CGMProvider, PumpProvider, Poller

log = logging.getLogger("pumpdash")


class DemoCGMProvider(CGMProvider):
    id = "demo"

    def __init__(self):
        self._sim = DemoGlucoseSimulator()

    async def connect(self) -> None:
        pass  # nothing to verify

    def start(self, callback: Optional[Callable] = None) -> None:
        self._sim.start(callback=callback)

    def stop(self) -> None:
        self._sim.stop()

    def get_current_state(self) -> dict:
        return self._sim.get_current_state()

    async def get_history_state(self, hours: int) -> dict:
        return self._sim.get_current_state(hours=hours)


class DemoPumpProvider(PumpProvider):
    id = "demo"

    def __init__(self):
        self._state: Optional[dict] = None

    async def connect(self) -> Optional[dict]:
        self._state = generate_demo_pump_state()
        return None  # no metadata concept in demo

    async def fetch_metadata(self) -> Optional[dict]:
        return None

    async def get_latest_state(self) -> Optional[dict]:
        if self._state is None:
            self._state = generate_demo_pump_state()
        return self._state

    def cached_state(self) -> Optional[dict]:
        # None on purpose: demo skips the glucose-update piggyback,
        # matching the pre-provider behavior
        return None

    def estimate(self, state: dict) -> dict:
        return state  # demo state is already display-ready

    async def sync(self, days: int) -> tuple[int, dict]:
        self._state = generate_demo_pump_state()
        return 42, self._state

    def create_poller(self, broadcast_fn: Callable) -> Poller:
        return DemoTandemPoller(broadcast_fn=broadcast_fn)

    def pattern_summary(self) -> dict:
        return DemoTandemPoller.get_pattern_summary()
