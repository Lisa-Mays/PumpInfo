"""
Real-time pump state estimator.

Projects insulin remaining and IOB forward between Tandem Source uploads.
When real data arrives, values snap back to ground truth.

IOB decay uses a ratio method with the LoopKit/Tidepool exponential curve:
  1. Calculate bolus IOB at the data timestamp using per-dose decay
  2. Calculate bolus IOB at now using per-dose decay
  3. The ratio (now / then) captures the correct non-linear decay shape
  4. Multiply the pump's actual IOB by this ratio

This anchors to the pump's real IOB (which includes basal adjustments
from Control-IQ that we can't see) while using the per-dose curve to
predict the correct decay trajectory. The curve implementation comes
from Tidepool's PyLoopKit (DIA=300min, peak=75min).
"""

import math
from datetime import datetime, timedelta


DIA_MINUTES = 300.0
PEAK_ACTIVITY_TIME = 75.0


def percent_effect_remaining(time_min, action_duration=DIA_MINUTES, peak_activity_time=PEAK_ACTIVITY_TIME):
    """LoopKit exponential IOB decay curve."""
    if time_min <= 0:
        return 1.0
    if time_min > action_duration:
        return 0.0

    tau = (peak_activity_time * (1 - peak_activity_time / action_duration) /
           (1 - 2 * peak_activity_time / action_duration))
    a = 2 * tau / action_duration
    S = 1 / (1 - a + (1 + a) * math.exp(-action_duration / tau))

    return 1 - S * (1 - a) * ((pow(time_min, 2) / (tau * action_duration * (1 - a))
                               - time_min / tau - 1) * math.exp(-time_min / tau) + 1)


def _calculate_bolus_iob(recent_boluses: list, at_time: datetime) -> float:
    """Calculate IOB from boluses by decaying each individually from delivery time."""
    total_iob = 0.0
    for bolus in recent_boluses:
        ts_str = bolus.get("timestamp")
        units = bolus.get("units", 0)
        if not ts_str or units <= 0:
            continue
        try:
            delivered_at = datetime.fromisoformat(ts_str)
            age_minutes = (at_time - delivered_at).total_seconds() / 60
            if age_minutes < 0:
                age_minutes = 0
            remaining = units * percent_effect_remaining(age_minutes)
            total_iob += remaining
        except (ValueError, TypeError):
            continue
    return total_iob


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
    pump_iob = pump_state.get("iob")
    recent_boluses = pump_state.get("recentBoluses", [])
    active_ext = pump_state.get("activeExtendedBolus")

    if pump_iob is not None and pump_iob > 0:
        if recent_boluses:
            # Ratio method: use per-dose curve to calculate how much the bolus
            # IOB decayed from data time to now, then apply that ratio to the
            # pump's actual IOB. This anchors to the pump's real number (which
            # includes Control-IQ basal adjustments) while using the per-dose
            # curve for the correct non-linear decay shape.
            bolus_iob_at_data = _calculate_bolus_iob(recent_boluses, last_ts)
            bolus_iob_now = _calculate_bolus_iob(recent_boluses, now)

            if bolus_iob_at_data > 0.01:
                decay_ratio = bolus_iob_now / bolus_iob_at_data
                estimated_iob = pump_iob * decay_ratio
            else:
                # No significant bolus IOB — fall back to aggregate curve decay
                estimated_iob = pump_iob * percent_effect_remaining(elapsed_minutes)
        else:
            # No bolus history — fall back to aggregate curve decay
            estimated_iob = pump_iob * percent_effect_remaining(elapsed_minutes)

        # Active extended bolus: add the full amount (being delivered now)
        if active_ext:
            estimated_iob += active_ext.get("units", 0)

        result["iob"] = round(max(0, estimated_iob), 2)
        result["iobEstimated"] = True

    # --- Estimate insulin remaining ---
    remaining = pump_state.get("insulinRemaining")
    basal_rate = pump_state.get("lastBasalRate")

    if remaining is not None and basal_rate is not None and basal_rate > 0:
        basal_used = basal_rate * (elapsed_minutes / 60)
        ext_used = active_ext.get("units", 0) if active_ext else 0
        estimated_remaining = round(max(0, remaining - basal_used - ext_used), 1)
        result["insulinRemaining"] = estimated_remaining
        result["insulinRemainingEstimated"] = True

    result["dataAgeMinutes"] = round(elapsed_minutes, 1)

    return result