"""picks the live or demo implementation of each provider."""

from .base import CGMProvider, PumpProvider, Poller
from .demo import DemoCGMProvider, DemoPumpProvider
from .dexcom import DexcomCGMProvider
from .tandem import TandemPumpProvider

__all__ = [
    "CGMProvider", "PumpProvider", "Poller",
    "create_cgm_provider", "create_pump_provider",
    "DemoCGMProvider", "DemoPumpProvider",
    "DexcomCGMProvider", "TandemPumpProvider",
]


def create_cgm_provider(demo: bool, username: str = "", password: str = "", region: str = "us") -> CGMProvider:
    if demo:
        return DemoCGMProvider()
    return DexcomCGMProvider(username, password, region)


def create_pump_provider(demo: bool, email: str = "", password: str = "", **kwargs) -> PumpProvider:
    """kwargs (region, session, on_session) go to TandemPumpProvider"""
    if demo:
        return DemoPumpProvider()
    return TandemPumpProvider(email or None, password or None, **kwargs)
