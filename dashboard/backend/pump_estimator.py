"""
real-time pump state estimator.

iob is never estimated: it is the pump's own number at any age, and the
dashboard says how old it is. insulin remaining is shown as reported while
the newest report is ESTIMATE_AFTER_MINUTES old or less; past that it is run
forward at the current basal rate (less any running extended bolus) and
marked estimated. it snaps back to the pump's number when real data arrives.

the loopkit curve below is kept for the tests and the demo.
"""

import math
from datetime import datetime, timezone
from typing import Optional


DIA_MINUTES = 300.0
PEAK_ACTIVITY_TIME = 75.0

# up to this old, the pump's own numbers are shown; only older reports are
# projected forward and marked estimated
ESTIMATE_AFTER_MINUTES = 10.0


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


def _parse(ts: Optional[str]) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(ts) if ts else None
    except (ValueError, TypeError):
        return None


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

    # a recent report: show what the pump said, not a projection
    if elapsed_minutes <= ESTIMATE_AFTER_MINUTES:
        result["dataAgeMinutes"] = round(elapsed_minutes, 1)
        return result

    # iob is always the pump's own number, exactly as it last reported it,
    # never projected: the dashboard colours it by the report's age instead
    # (green to 10 minutes, yellow to 15, red after), as the phone app does
    result["iobEstimated"] = False

    active_ext = pump_state.get("activeExtendedBolus")
    # ignore stale extended boluses (missing timestamp or older than 8h);
    # a real extended bolus would have completed long before that
    if active_ext:
        ext_ts = _parse(active_ext.get("timestamp"))
        if ext_ts is None or (pump_now - ext_ts).total_seconds() / 60 > 8 * 60:
            active_ext = None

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
