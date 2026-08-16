"""tandem source pump provider. thin adapter over tandem_client.TandemManager."""

import asyncio
import logging
from datetime import datetime, timezone, timedelta
from typing import Callable, Optional

from tandem_client import TandemManager
from tandem_poller import TandemPoller
from pump_estimator import estimate_pump_state
from .base import PumpProvider, Poller

log = logging.getLogger("pumpdash")


async def _in_executor(fn, *args):
    return await asyncio.get_running_loop().run_in_executor(None, lambda: fn(*args))


class TandemPumpProvider(PumpProvider):
    id = "tandem"

    def __init__(self, email: str, password: str):
        self.mgr = TandemManager(email, password)

    async def connect(self) -> Optional[dict]:
        ok = await _in_executor(self.mgr.authenticate)
        if not ok:
            raise ConnectionError("Tandem authentication failed")
        return await _in_executor(self.mgr.fetch_metadata)

    async def fetch_metadata(self) -> Optional[dict]:
        return await _in_executor(self.mgr.fetch_metadata)

    async def get_latest_state(self) -> Optional[dict]:
        return await _in_executor(self.mgr.get_latest_pump_data)

    def cached_state(self) -> Optional[dict]:
        return self.mgr.cached_pump_state()

    def estimate(self, state: dict) -> dict:
        return estimate_pump_state(state)

    async def sync(self, days: int) -> tuple[int, dict]:
        now = datetime.now(timezone.utc)
        min_date = (now - timedelta(days=days)).strftime("%Y-%m-%d")
        max_date = (now + timedelta(days=1)).strftime("%Y-%m-%d")
        events = await _in_executor(self.mgr.fetch_pump_events, min_date, max_date)
        if events is None:
            raise RuntimeError("Failed to fetch pump events")
        state = await _in_executor(self.mgr.extract_pump_state, events)
        return len(events), state

    def create_poller(self, broadcast_fn: Callable) -> Poller:
        return TandemPoller(self.mgr, broadcast_fn=broadcast_fn)

    def pattern_summary(self) -> dict:
        return TandemPoller.get_pattern_summary()

    def close(self) -> None:
        self.mgr.close()
