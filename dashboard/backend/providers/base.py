"""the two data-source contracts the server talks to. implemented by dexcom
share (cgm), tandem source (pump) and the demo simulator (both)."""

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

    @property
    def auth_rejected(self) -> bool:
        """the service refused the saved password and polling stopped."""
        return False


class PumpProvider(ABC):
    """insulin pump data source.

    raw state dicts are what the pump last reported; estimate() turns a raw
    state into a display-ready one (iob and insulin projected between
    uploads). the server estimates every pump payload it sends, always from
    the raw state.
    """

    @abstractmethod
    async def connect(self) -> Optional[dict]:
        """authenticate / prime the provider. returns metadata when available.
        raises ConnectionError on bad creds."""

    @abstractmethod
    async def get_latest_state(self) -> Optional[dict]:
        """freshest raw pump state; may fetch if nothing is cached."""

    @abstractmethod
    def cached_state(self) -> Optional[dict]:
        """raw cached state only, never a network call."""

    @abstractmethod
    def estimate(self, state: dict) -> dict:
        """raw state -> display state (estimated values between uploads)."""

    @abstractmethod
    def create_poller(self, broadcast_fn: Callable) -> Poller:
        """background watcher that broadcasts pump updates."""

    @abstractmethod
    def pattern_summary(self) -> dict:
        """upload-cadence stats for this provider."""

    @property
    def auth_rejected(self) -> bool:
        """the service refused the saved password and polling stopped."""
        return False

    def close(self) -> None:
        """release sessions/resources. optional."""
