"""
real-time pump state estimator.
projects iob and insulin remaining forward between tandem uploads
using tidepool/loopkit exponential curve (DIA=300min, peak=75min).
snaps back to ground truth when real data arrives.
"""

import math
from datetime import datetime


DIA_MINUTES = 300.0
PEAK_ACTIVITY_TIME = 75.0


def percent_effect_remaining(time_min, action_duration=DIA_MINUTES, peak_activity_time=PEAK_ACTIVITY_TIME):
    """loopkit exponential iob decay curve."""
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
    """iob from boluses, decay each individually from delivery time."""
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
    """project pump state forward to now. returns new dict."""
    if not pump_state:
        return pump_state

    result = dict(pump_state)

    last_ts_str = pump_state.get("lastEventTimestamp")
    if not last_ts_str:
        return result

    try:
        last_ts = datetime.fromisoformat(last_ts_str)
        now = datetime.now()
        elapsed_minutes = (now - last_ts).total_seconds() / 60
    except (ValueError, TypeError):
        return result

    if elapsed_minutes < 1:
        return result

    # --- Estimate IOB ---
    pump_iob = pump_state.get("iob")
    recent_boluses = pump_state.get("recentBoluses", [])
    active_ext = pump_state.get("activeExtendedBolus")

    # ignore stale extended boluses (missing timestamp or older than 8h);
    # a real extended bolus would have completed long before that
    if active_ext:
        ext_ts = active_ext.get("timestamp")
        ext_age_minutes = None
        if ext_ts:
            try:
                ext_age_minutes = (now - datetime.fromisoformat(ext_ts)).total_seconds() / 60
            except (ValueError, TypeError):
                ext_age_minutes = None
        if ext_age_minutes is None or ext_age_minutes > 8 * 60:
            active_ext = None

    if pump_iob is not None and pump_iob > 0:
        # the pump's iob includes insulin from control-iq elevated basal, not
        # just boluses. split it: the bolus part decays on the curve, the
        # remainder is basal-driven and control-iq actively maintains it, so
        # hold it flat while basal is running. decaying the whole number at
        # the tail speed of an old bolus collapses iob to near zero while the
        # pump itself reports it rising.
        bolus_iob_at_data = _calculate_bolus_iob(recent_boluses, last_ts) if recent_boluses else 0.0
        bolus_iob_now = _calculate_bolus_iob(recent_boluses, now) if recent_boluses else 0.0

        basal_component = max(0.0, pump_iob - bolus_iob_at_data)
        if bolus_iob_at_data > pump_iob > 0:
            # model overestimates the bolus part vs the pump's number; scale
            # the projection down so we never exceed what the pump reported
            bolus_iob_now *= pump_iob / bolus_iob_at_data

        # while suspended (commanded rate 0) nothing replenishes basal iob,
        # so let that part decay on the curve too
        if pump_state.get("currentBasalRate") == 0.0:
            basal_component *= percent_effect_remaining(elapsed_minutes)

        estimated_iob = basal_component + bolus_iob_now

        # Active extended bolus: add the full amount (being delivered now)
        if active_ext:
            estimated_iob += active_ext.get("units", 0)

        result["iob"] = round(max(0, estimated_iob), 2)
        result["iobEstimated"] = True

    # --- Estimate insulin remaining ---
    remaining = pump_state.get("insulinRemaining")
    # currentBasalRate (control-iq commanded rate, event 279, 0.0 while
    # suspended) beats lastBasalRate from the daily-basal event when present
    basal_rate = pump_state.get("currentBasalRate")
    if basal_rate is None:
        basal_rate = pump_state.get("lastBasalRate")

    if remaining is not None and basal_rate is not None and basal_rate > 0:
        basal_used = basal_rate * (elapsed_minutes / 60)
        ext_used = active_ext.get("units", 0) if active_ext else 0
        estimated_remaining = round(max(0, remaining - basal_used - ext_used), 1)
        result["insulinRemaining"] = estimated_remaining
        result["insulinRemainingEstimated"] = True

    result["dataAgeMinutes"] = round(elapsed_minutes, 1)

    return result