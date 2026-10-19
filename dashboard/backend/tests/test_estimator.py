from datetime import datetime, timedelta

import pytest

from pump_estimator import estimate_pump_state, percent_effect_remaining

NOW = datetime(2026, 10, 3, 12, 0, 0)


def ago(minutes: float) -> str:
    return (NOW - timedelta(minutes=minutes)).isoformat(timespec="seconds")


def state(**kw) -> dict:
    base = {"lastEventTimestamp": ago(12), "iob": 0.8, "recentBoluses": [],
            "currentBasalRate": 0.6, "insulinRemaining": 100.0}
    base.update(kw)
    return base


def test_curve_shape():
    assert percent_effect_remaining(0) == 1.0
    assert percent_effect_remaining(300) == pytest.approx(0.0, abs=1e-9)
    assert percent_effect_remaining(301) == 0.0
    values = [percent_effect_remaining(m) for m in range(0, 301, 10)]
    assert values == sorted(values, reverse=True)


def test_recent_report_is_shown_as_the_pump_reported_it():
    # uploads every 5 minutes: up to 10 minutes old, the pump's own numbers, unprojected
    s = state(lastEventTimestamp=ago(9), recentBoluses=[{"units": 4.0, "timestamp": ago(3)}])
    out = estimate_pump_state(s, NOW)
    assert out["iob"] == 0.8 and out["insulinRemaining"] == 100.0
    assert "iobEstimated" not in out and "insulinRemainingEstimated" not in out
    assert out["dataAgeMinutes"] == 9
    assert "iobEstimated" not in estimate_pump_state(state(lastEventTimestamp=ago(10)), NOW)
    # past 10 minutes insulin remaining is projected and marked; iob never is
    old = estimate_pump_state(state(lastEventTimestamp=ago(11)), NOW)
    assert old["iob"] == 0.8 and old["iobEstimated"] is False
    assert old["insulinRemainingEstimated"] is True
    assert old["insulinRemaining"] == pytest.approx(99.9)


@pytest.mark.parametrize("age", [11, 60, 300])
def test_iob_is_always_the_pumps_own_number(age):
    # however old the report, and whatever was delivered since: the pump's number
    s = state(iob=1.5, lastEventTimestamp=ago(age), currentBasalRate=0.0,
              recentBoluses=[{"units": 4.0, "timestamp": ago(8), "afterSnapshot": True}])
    out = estimate_pump_state(s, NOW)
    assert out["iob"] == 1.5 and out["iobEstimated"] is False


def test_insulin_remaining_uses_basal_since_snapshot():
    out = estimate_pump_state(state(lastEventTimestamp=ago(60), currentBasalRate=0.6), NOW)
    assert out["insulinRemaining"] == pytest.approx(99.4)
    assert out["insulinRemainingEstimated"] is True
    assert out["dataAgeMinutes"] == 60


def test_pump_clock_ahead_never_adds_insulin():
    out = estimate_pump_state(state(lastEventTimestamp=(NOW + timedelta(minutes=30)).isoformat()), NOW)
    assert out["insulinRemaining"] == 100.0
    assert out["dataAgeMinutes"] == 0


def test_carbs_today_resets_at_midnight():
    s = state(dailyCarbs=120, carbsByDay={"2026-10-02": 120})
    assert estimate_pump_state(s, NOW)["dailyCarbs"] == 0
    s = state(dailyCarbs=0, carbsByDay={"2026-10-03": 45})
    assert estimate_pump_state(s, NOW)["dailyCarbs"] == 45


def test_estimate_does_not_mutate_input():
    s = state(recentBoluses=[{"units": 2.0, "timestamp": ago(5)}])
    before = dict(s)
    estimate_pump_state(s, NOW)
    assert s == before


def test_missing_snapshot_returns_state_unchanged():
    s = {"iob": 1.0, "batteryPercent": 80}
    assert estimate_pump_state(s, NOW) == s


def test_utc_snapshot_time_measures_elapsed_on_the_pump_clock():
    from datetime import timezone

    # pump clock an hour ahead of the pc (a missed dst change); the snapshot was
    # really 30 minutes ago, which the utc time shows
    utc_now = datetime(2026, 10, 3, 16, 0, 0, tzinfo=timezone.utc)
    s = state(
        lastEventTimestamp=(NOW + timedelta(minutes=30)).isoformat(),
        lastEventUtc=(utc_now - timedelta(minutes=30)).isoformat(),
        recentBoluses=[{"units": 3.0, "timestamp": (NOW + timedelta(minutes=40)).isoformat(), "afterSnapshot": True}],
    )
    out = estimate_pump_state(s, utc_now)
    assert out["dataAgeMinutes"] == 30
    assert out["insulinRemaining"] == pytest.approx(99.7)
    assert out["iob"] == 0.8


def test_carbs_day_follows_the_pump_clock():
    from datetime import timezone

    # a pump clock set days off: "today" is the pump's day, whatever the pc's zone
    s = state(
        lastEventTimestamp="2026-10-01T12:00:00",
        lastEventUtc="2026-10-04T03:40:00+00:00",
        carbsByDay={"2026-10-01": 60},
    )
    out = estimate_pump_state(s, datetime(2026, 10, 4, 3, 50, tzinfo=timezone.utc))
    assert out["dailyCarbs"] == 60
