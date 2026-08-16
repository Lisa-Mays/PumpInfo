"""
provider contracts. pumpdash itself doesn't mean "mobi + g7" — it means
"a cgm provider and a pump provider." anything implementing these two
interfaces can drive the dashboard.

implementations today: dexcom share (cgm), tandem source (pump), demo (both).
a future official api would be one new file, not a rewrite.
"""

from abc import ABC, abstractmethod
from typing import Callable, Optional, Protocol


class Poller(Protocol):
    """background task that watches for new pump data and broadcasts it."""
    def start(self) -> None: ...
    def stop(self) -> None: ...


class CGMProvider(ABC):
    """continuous glucose data source.

    lifecycle: connect() once (raises ConnectionError on bad creds/service),
    then start(callback) to begin polling. callback receives ws-ready messages:
    {"type": "glucose_update", "data": <state dict>}.

    state dict shape (the frontend contract):
    {"current": <reading|None>, "history": [<reading>...], "status": str}
    """

    #: short machine name, e.g. "dexcom", "demo"
    id: str = "cgm"

    @abstractmethod
    async def connect(self) -> None:
        """verify credentials / prime the connection. raises ConnectionError."""

    @abstractmethod
    def start(self, callback: Optional[Callable] = None) -> None:
        """begin background polling; push updates through callback."""

    @abstractmethod
    def stop(self) -> None:
        """stop background polling."""

    @abstractmethod
    def get_current_state(self) -> dict:
        """latest cached state (never a network call)."""

    @abstractmethod
    async def get_history_state(self, hours: int) -> dict:
        """state with extended history for the requested window.
        may hit the network; must fall back to cached state on failure."""


class PumpProvider(ABC):
    """insulin pump data source.

    raw state dicts are whatever the pump reports; estimate() upgrades a raw
    state to a display-ready one (interpolated iob/insulin between uploads).
    the server only estimates for live snapshots, never for sync responses.
    """

    #: short machine name, e.g. "tandem", "demo"
    id: str = "pump"

    @abstractmethod
    async def connect(self) -> Optional[dict]:
        """authenticate / prime the provider. returns metadata when available.
        raises ConnectionError on bad creds."""

    @abstractmethod
    async def fetch_metadata(self) -> Optional[dict]:
        """device metadata (thresholds, last upload, etc.)."""

    @abstractmethod
    async def get_latest_state(self) -> Optional[dict]:
        """freshest raw pump state; may fetch if nothing is cached."""

    @abstractmethod
    def cached_state(self) -> Optional[dict]:
        """raw cached state only — never a network call. None disables the
        glucose-update piggyback (the demo provider uses that)."""

    @abstractmethod
    def estimate(self, state: dict) -> dict:
        """raw state -> display state (estimated values between uploads)."""

    @abstractmethod
    async def sync(self, days: int) -> tuple[int, dict]:
        """full event refetch. returns (event_count, raw_state).
        raises RuntimeError when the fetch fails."""

    @abstractmethod
    def create_poller(self, broadcast_fn: Callable) -> Poller:
        """background watcher that broadcasts pump updates."""

    @abstractmethod
    def pattern_summary(self) -> dict:
        """upload-cadence stats for this provider."""

    def close(self) -> None:
        """release sessions/resources. optional."""
