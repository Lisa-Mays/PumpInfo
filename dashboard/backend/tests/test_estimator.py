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


@pytest.mark.parametrize("snapshot_iob", [0.8, 0.0])
def test_bolus_after_iob_snapshot_is_counted(snapshot_iob):
    # the pump logs iob about every 10 min but uploads hourly; a bolus logged
    # after the last snapshot used to vanish from the estimate for an hour
    s = state(iob=snapshot_iob, recentBoluses=[{"units": 4.0, "timestamp": ago(8)}])
    out = estimate_pump_state(s, NOW)
    expected = snapshot_iob + 4.0 * percent_effect_remaining(8)
    assert out["iob"] == pytest.approx(expected, abs=0.01)
    assert out["iobEstimated"] is True


def test_bolus_before_snapshot_never_exceeds_pump_number():
    # the curve says more bolus iob than the pump reported: scale down
    s = state(iob=1.0, recentBoluses=[{"units": 5.0, "timestamp": ago(60)}])
    out = estimate_pump_state(s, NOW)
    assert out["iob"] <= 1.0


def test_basal_part_held_flat_while_running_and_decays_while_suspended():
    running = estimate_pump_state(state(iob=1.5), NOW)
    assert running["iob"] == pytest.approx(1.5)
    suspended = estimate_pump_state(state(iob=1.5, currentBasalRate=0.0, lastEventTimestamp=ago(90)), NOW)
    assert suspended["iob"] < 1.5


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
    # the bolus is 20 minutes old on the pump's clock, not "in the future"
    assert out["iob"] == pytest.approx(0.8 + 3.0 * percent_effect_remaining(20), abs=0.01)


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
