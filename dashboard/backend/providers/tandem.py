"""tandem source pump provider. thin adapter over tandem_client.TandemManager."""

import asyncio
from typing import Callable, Optional

from tandem_client import TandemManager
from tandem_poller import TandemPoller
from pump_estimator import estimate_pump_state
from .base import PumpProvider, Poller


class TandemPumpProvider(PumpProvider):
    def __init__(self, email: str, password: str):
        self.mgr = TandemManager(email, password)

    async def connect(self) -> Optional[dict]:
        # raises ConnectionError (AuthError for a rejected password)
        await asyncio.to_thread(self.mgr.authenticate)
        return await asyncio.to_thread(self.mgr.fetch_metadata)

    async def get_latest_state(self) -> Optional[dict]:
        return await asyncio.to_thread(self.mgr.get_latest_pump_data)

    def cached_state(self) -> Optional[dict]:
        return self.mgr.cached_pump_state()

    def estimate(self, state: dict) -> dict:
        return estimate_pump_state(state)

    def create_poller(self, broadcast_fn: Callable) -> Poller:
        return TandemPoller(self.mgr, broadcast_fn=broadcast_fn)

    def pattern_summary(self) -> dict:
        return TandemPoller.get_pattern_summary()

    @property
    def auth_rejected(self) -> bool:
        return self.mgr.auth_rejected

    def close(self) -> None:
        self.mgr.close()
