"""demo providers: simulated cgm + pump so the app runs with no accounts."""

from typing import Callable, Optional

from demo_data import DemoGlucoseSimulator, generate_demo_pump_state
from tandem_poller import DemoTandemPoller
from .base import CGMProvider, PumpProvider, Poller


class DemoCGMProvider(CGMProvider):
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
    def __init__(self):
        self._state: Optional[dict] = None

    async def connect(self) -> Optional[dict]:
        self._state = generate_demo_pump_state()
        return None  # no metadata concept in demo

    async def get_latest_state(self) -> Optional[dict]:
        if self._state is None:
            self._state = generate_demo_pump_state()
        return self._state

    def cached_state(self) -> Optional[dict]:
        return self._state

    def estimate(self, state: dict) -> dict:
        return state  # demo state is already display-ready

    def create_poller(self, broadcast_fn: Callable) -> Poller:
        async def broadcast(message: dict):
            # keep the server's 60 s refresh on the newest simulated upload
            self._state = message["data"]
            await broadcast_fn(message)

        return DemoTandemPoller(broadcast_fn=broadcast)

    def pattern_summary(self) -> dict:
        return DemoTandemPoller.get_pattern_summary()
