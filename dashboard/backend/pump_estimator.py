"""
Real-time pump state estimator.

Projects insulin remaining and IOB forward between Tandem Source uploads.
Uses last known basal rate and IOB decay to keep values "current" even when
the pump hasn't uploaded in over an hour.

When real data arrives from Tandem Source, values snap back to ground truth.

IOB decay model (no active extended bolus):
  Tandem uses a 5-hour insulin action curve. IOB decays roughly exponentially.
  IOB(t) = IOB_0 * e^(-t/tau), tau ≈ 100 minutes.

IOB model (active extended bolus):
  When an extended bolus is running, insulin is being actively delivered
  which ADDS to IOB. Our decay model would pull IOB down when it should
  be going up. Instead, we show: last_known_IOB + full extended bolus amount.
  This slightly overestimates (some of the ext bolus IOB has started decaying)
  but it's much closer to reality than decaying alone. Better to overestimate
  than underestimate IOB — safer for dosing decisions.
"""

import math
from datetime import datetime, timezone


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

    now = datetime.now()
    elapsed_minutes = (now - last_ts).total_seconds() / 60

    if elapsed_minutes < 1:
        return result

    # --- Estimate IOB ---
    iob = pump_state.get("iob")
    active_ext = pump_state.get("activeExtendedBolus")

    if iob is not None and iob > 0:
        if active_ext:
            # Extended bolus is delivering insulin — IOB is going UP, not down.
            # Show: last known IOB + full extended bolus amount.
            # This overestimates slightly (early-delivered ext insulin has started
            # decaying) but is much closer to the Tandem app's real-time value
            # than decaying alone. Snaps to ground truth on next upload.
            ext_units = active_ext.get("units", 0)
            estimated_iob = round(iob + ext_units, 2)
            result["iob"] = estimated_iob
            result["iobEstimated"] = True
        else:
            # No active extended bolus — normal exponential decay
            decay = math.exp(-elapsed_minutes / IOB_TAU_MINUTES)
            estimated_iob = round(iob * decay, 2)
            result["iob"] = estimated_iob
            result["iobEstimated"] = True

    # --- Estimate insulin remaining ---
    remaining = pump_state.get("insulinRemaining")
    basal_rate = pump_state.get("lastBasalRate")

    if remaining is not None and basal_rate is not None and basal_rate > 0:
        basal_used = basal_rate * (elapsed_minutes / 60)
        # Also subtract extended bolus delivery from remaining
        ext_used = active_ext.get("units", 0) if active_ext else 0
        estimated_remaining = round(max(0, remaining - basal_used - ext_used), 1)
        result["insulinRemaining"] = estimated_remaining
        result["insulinRemainingEstimated"] = True

    result["dataAgeMinutes"] = round(elapsed_minutes, 1)

    return result