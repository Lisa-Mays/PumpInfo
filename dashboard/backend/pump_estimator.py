"""
real-time pump state estimator.
projects iob and insulin remaining forward between tandem uploads
using tidepool/loopkit exponential curve (DIA=300min, peak=75min).
snaps back to ground truth when real data arrives.
"""

import math
from datetime import datetime, timezone
from typing import Optional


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


def _calculate_bolus_iob(boluses: list, at_time: datetime) -> float:
    """iob from boluses, each decayed individually from its delivery time."""
    total_iob = 0.0
    for bolus in boluses:
        delivered_at = _parse(bolus.get("timestamp"))
        units = bolus.get("units") or 0
        if delivered_at is None or units <= 0:
            continue
        age_minutes = max(0.0, (at_time - delivered_at).total_seconds() / 60)
        total_iob += units * percent_effect_remaining(age_minutes)
    return total_iob


def _parse(ts: Optional[str]) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(ts) if ts else None
    except (ValueError, TypeError):
        return None


def _after_snapshot(bolus: dict, last_ts: datetime) -> bool:
    """true when the pump's iob snapshot does not include this bolus yet.
    extraction marks it by log order; states without the mark fall back to
    comparing times."""
    flag = bolus.get("afterSnapshot")
    if flag is not None:
        return bool(flag)
    if bolus.get("type") == "extended":
        return False
    delivered_at = _parse(bolus.get("timestamp"))
    return delivered_at is not None and delivered_at > last_ts


def _pump_now(last_ts: Optional[datetime], last_utc: Optional[datetime], now: datetime) -> datetime:
    """the current time on the pump's own clock, which every pump timestamp
    uses. lastEventUtc (tandem's utc time for the newest snapshot) maps the
    pump clock onto real time, so a pump clock that runs off or missed a dst
    change doesn't skew elapsed times; without it, the pc's local time."""
    if last_ts is not None and last_utc is not None and last_utc.tzinfo is not None:
        return last_ts + (now.astimezone(timezone.utc) - last_utc)
    return now.astimezone().replace(tzinfo=None)


def estimate_pump_state(pump_state: dict, now: Optional[datetime] = None) -> dict:
    """project a raw pump state forward to now (a naive `now` is pc-local).
    returns a new dict. always pass the raw extracted state: estimating an
    estimate would decay it twice.
    """
    if not pump_state:
        return pump_state

    result = dict(pump_state)
    # lastEventTimestamp is the newest daily-basal event (81), which is also
    # when the pump last reported its own iob
    last_ts = _parse(pump_state.get("lastEventTimestamp"))
    last_utc = _parse(pump_state.get("lastEventUtc"))
    pump_now = _pump_now(last_ts, last_utc, now or datetime.now(timezone.utc))

    # carbs-today is bucketed by pump-local date at extraction; re-pick the
    # day here so the total resets at midnight without waiting for an upload
    carbs_by_day = pump_state.get("carbsByDay")
    if carbs_by_day is not None:
        result["dailyCarbs"] = carbs_by_day.get(pump_now.strftime("%Y-%m-%d"), 0)

    if last_ts is None:
        return result
    # a pump clock ahead of the pc, with no utc time to correct it, would make this negative
    elapsed_minutes = max(0.0, (pump_now - last_ts).total_seconds() / 60)

    pump_iob = pump_state.get("iob")
    recent_boluses = pump_state.get("recentBoluses") or []
    active_ext = pump_state.get("activeExtendedBolus")

    # ignore stale extended boluses (missing timestamp or older than 8h);
    # a real extended bolus would have completed long before that
    if active_ext:
        ext_ts = _parse(active_ext.get("timestamp"))
        if ext_ts is None or (pump_now - ext_ts).total_seconds() / 60 > 8 * 60:
            active_ext = None

    # the pump logs iob only with event 81 (about every 10 min) but uploads
    # hourly, so a bolus delivered after the last 81 is not in pump_iob yet
    after = [b for b in recent_boluses if _after_snapshot(b, last_ts)]
    before = [b for b in recent_boluses if not _after_snapshot(b, last_ts)]

    if pump_iob is not None:
        # the pump's iob includes insulin from control-iq elevated basal, not
        # just boluses. split it: the bolus part decays on the curve, the
        # remainder is basal-driven and control-iq actively maintains it, so
        # hold it flat while basal is running. decaying the whole number at
        # the tail speed of an old bolus collapses iob to near zero while the
        # pump itself reports it rising.
        bolus_iob_at_data = _calculate_bolus_iob(before, last_ts)
        bolus_iob_now = _calculate_bolus_iob(before, pump_now)

        basal_component = max(0.0, pump_iob - bolus_iob_at_data)
        if bolus_iob_at_data > pump_iob:
            # the curve gives more bolus iob than the pump reported; scale the
            # projection down so it never exceeds the pump's own number
            bolus_iob_now *= pump_iob / bolus_iob_at_data

        # while suspended (commanded rate 0) nothing replenishes basal iob,
        # so let that part decay on the curve too
        if pump_state.get("currentBasalRate") == 0.0:
            basal_component *= percent_effect_remaining(elapsed_minutes)

        estimated_iob = basal_component + bolus_iob_now + _calculate_bolus_iob(after, pump_now)

        # active extended bolus: add the full amount (being delivered now)
        if active_ext:
            estimated_iob += active_ext.get("units", 0)

        result["iob"] = round(max(0.0, estimated_iob), 2)
        result["iobEstimated"] = True

    remaining = pump_state.get("insulinRemaining")
    # currentBasalRate (control-iq commanded rate, event 279, 0.0 while
    # suspended) beats lastBasalRate from the daily-basal event when present
    basal_rate = pump_state.get("currentBasalRate")
    if basal_rate is None:
        basal_rate = pump_state.get("lastBasalRate")

    if remaining is not None and basal_rate is not None and basal_rate > 0:
        basal_used = basal_rate * (elapsed_minutes / 60)
        ext_used = active_ext.get("units", 0) if active_ext else 0
        result["insulinRemaining"] = round(max(0.0, remaining - basal_used - ext_used), 1)
        result["insulinRemainingEstimated"] = True

    result["dataAgeMinutes"] = round(elapsed_minutes, 1)
    return result
