"""provider registry. the server picks providers here and only ever talks to
the CGMProvider / PumpProvider interfaces after that."""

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


def create_pump_provider(demo: bool, email: str = "", password: str = "") -> PumpProvider:
    if demo:
        return DemoPumpProvider()
    return TandemPumpProvider(email, password)
