"""
Real-time pump state estimator.

Projects insulin remaining and IOB forward between Tandem Source uploads.
Uses last known basal rate and IOB decay to keep values "current" even when
the pump hasn't uploaded in over an hour.

When real data arrives from Tandem Source, values snap back to ground truth.

IOB decay model:
  Tandem uses a 5-hour insulin action curve. IOB decays roughly exponentially.
  We use a simple exponential decay: IOB(t) = IOB_0 * e^(-t/tau)
  where tau ≈ 100 minutes (tuned so IOB halves in ~70 min, matches typical curves).
  This is approximate — Control-IQ uses a more complex model — but it's close
  enough for display purposes between hourly updates.
"""

import math
from datetime import datetime, timezone


# IOB decay time constant in minutes.
# At tau=100: IOB halves every ~69 min, reaches ~5% at 5 hours.
IOB_TAU_MINUTES = 100.0


def estimate_pump_state(pump_state: dict) -> dict:
    """
    Take the last known pump state and project it forward to now.
    Returns a new dict with estimated values. Does NOT modify the original.
    """
    if not pump_state:
        return pump_state

    result = dict(pump_state)

    last_ts_str = pump_state.get("lastEventTimestamp")
    if not last_ts_str:
        return result

    try:
        last_ts = datetime.fromisoformat(last_ts_str)
    except (ValueError, TypeError):
        return result

    # Make timezone-naive for comparison (events are in local time)
    now = datetime.now()
    elapsed_minutes = (now - last_ts).total_seconds() / 60

    if elapsed_minutes < 1:
        return result  # Data is fresh, no estimation needed

    # --- Estimate IOB decay ---
    iob = pump_state.get("iob")
    if iob is not None and iob > 0:
        decay = math.exp(-elapsed_minutes / IOB_TAU_MINUTES)
        estimated_iob = round(iob * decay, 2)
        result["iob"] = estimated_iob
        result["iobEstimated"] = True

    # --- Estimate insulin remaining ---
    remaining = pump_state.get("insulinRemaining")
    basal_rate = pump_state.get("lastBasalRate")

    if remaining is not None and basal_rate is not None and basal_rate > 0:
        # Basal delivered since last data = rate * time
        basal_used = basal_rate * (elapsed_minutes / 60)
        estimated_remaining = round(max(0, remaining - basal_used), 1)
        result["insulinRemaining"] = estimated_remaining
        result["insulinRemainingEstimated"] = True

    # Mark how stale the data is
    result["dataAgeMinutes"] = round(elapsed_minutes, 1)

    return result