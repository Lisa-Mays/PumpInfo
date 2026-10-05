"""dexcom share cgm provider. thin adapter over dexcom_client.DexcomPoller."""

import asyncio
import logging
from typing import Callable, Optional

from dexcom_client import DexcomPoller, merge_reading, reading_to_dict
from .base import CGMProvider

log = logging.getLogger("pumpdash")


class DexcomCGMProvider(CGMProvider):
    def __init__(self, username: str, password: str, region: str = "us"):
        self._poller = DexcomPoller(username, password, region)

    async def connect(self) -> None:
        # raises ConnectionError with a user-friendly message on failure
        await self._poller.test_connection()

    def start(self, callback: Optional[Callable] = None) -> None:
        self._poller.start(callback=callback)

    def stop(self) -> None:
        self._poller.stop()

    def get_current_state(self) -> dict:
        return self._poller.get_current_state()

    @property
    def auth_rejected(self) -> bool:
        return self._poller.auth_rejected

    async def get_history_state(self, hours: int) -> dict:
        minutes = hours * 60
        max_count = hours * 12
        try:
            readings = await asyncio.to_thread(
                self._poller.dexcom.get_glucose_readings, minutes, max_count
            )
            history = sorted((d for d in map(reading_to_dict, readings) if d), key=lambda r: r["timestamp"])
            state = self._poller.get_current_state()
            # the bulk endpoint can trail the current-reading endpoint; merge so
            # the returned series ends on the same sample the display shows
            history, _ = merge_reading(history, state.get("current"))
            return {**state, "history": history}
        except Exception as e:
            log.warning(f"[Dexcom] Extended history error: {e}")
            return self._poller.get_current_state()
