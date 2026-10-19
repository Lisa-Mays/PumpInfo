from datetime import datetime, timedelta

import tandem_client as tc
from pump_estimator import estimate_pump_state


def raw(code, ts, seq, **props):
    return {"eventCode": code, "pumpDateTime": ts.strftime("%Y-%m-%dT%H:%M:%S"),
            "sequenceNumber": seq, "eventProperties": props}


def extract(raw_events):
    m = tc.TandemManager("e", "p")
    events = [e for e in map(tc.normalize_pump_log_event, raw_events) if e]
    return m.extract_pump_state(events, meta={"lastUploadedAt": "2026-10-03T12:00:00Z"})


def test_unknown_codes_are_dropped():
    assert tc.normalize_pump_log_event({"eventCode": 219, "eventProperties": {}}) is None


def test_insulin_remaining_counts_from_the_newest_fill():
    t = datetime(2026, 9, 1, 8, 0, 0)  # fill and readings on one pump-local day
    s = extract([
        raw(33, t - timedelta(days=3), 1, insulinVolume=150),
        raw(33, t, 2, insulinVolume=200),
        raw(61, t + timedelta(minutes=5), 3, primeSize=0.3),
        raw(81, t + timedelta(hours=1), 4, dailyTotalBasal=1.0, iob=0.5),
        raw(20, t + timedelta(hours=2), 5, bolusId=1, insulinDelivered=3.0, completionStatus=3),
        raw(81, t + timedelta(hours=3), 6, dailyTotalBasal=2.0, iob=1.0),
    ])
    assert s["insulinRemaining"] == round(200 - 0.3 - 3.0 - 2.0, 1)
    assert s["iob"] == 1.0
    assert s["lastEventTimestamp"] == (t + timedelta(hours=3)).isoformat()


def test_carbs_bucketed_by_day_from_wizard_messages():
    today = datetime.now().replace(hour=9, minute=0, second=0, microsecond=0)
    s = extract([
        raw(64, today - timedelta(days=1), 1, carbAmount=30, bolusId=1),
        raw(64, today, 2, carbAmount=45, bolusId=2),
        raw(64, today + timedelta(hours=1), 3, carbAmount=10, bolusId=3),
    ])
    assert s["carbsByDay"] == {(today - timedelta(days=1)).strftime("%Y-%m-%d"): 30,
                               today.strftime("%Y-%m-%d"): 55}
    assert s["dailyCarbs"] == 55


def test_carbs_entered_events_win_over_wizard():
    today = datetime.now().replace(hour=9, minute=0, second=0, microsecond=0)
    s = extract([raw(64, today, 1, carbAmount=45, bolusId=1), raw(48, today, 2, carbs=40)])
    assert s["dailyCarbs"] == 40


def test_missing_sequence_number_does_not_crash():
    t = datetime.now().replace(microsecond=0)
    events = [{"name": "LID_DAILY_BASAL", "timestamp": t.isoformat(), "seqNum": None, "iob": 1.0},
              {"name": "LID_DAILY_BASAL", "timestamp": t.isoformat(), "seqNum": 5, "iob": 2.0}]
    tc.TandemManager("e", "p").extract_pump_state(events, meta={})


def test_sensor_session_start_cleared_by_later_stop():
    t = datetime.now().replace(microsecond=0)
    started = extract([raw(394, t - timedelta(days=2), 1, cgmTimestamp=1)])
    assert started["cgmSessionStart"] == (t - timedelta(days=2)).isoformat()
    stopped = extract([raw(394, t - timedelta(days=2), 1), raw(447, t - timedelta(days=1), 2)])
    assert "cgmSessionStart" not in stopped


def test_battery_prefers_pump_displayed_percent():
    t = datetime.now().replace(microsecond=0)
    s = extract([raw(81, t, 1, liPoMV=3700, iob=0), raw(271, t + timedelta(minutes=1), 2, ibc=64)])
    assert s["batteryPercent"] == 64
    assert tc.battery_percent_lookup(3700) == 20


def test_extended_bolus_completed_after_snapshot_is_not_counted_twice():
    # 3 U extended over 2 h; the last 81 already holds nearly all of it
    now = datetime.now().replace(microsecond=0)
    s = extract([
        raw(81, now - timedelta(minutes=125), 1, iob=0.3, dailyTotalBasal=5.0, lastBasalRate=0.0),
        raw(59, now - timedelta(minutes=122), 2, bolusId=9, bolexSize=3.0),
        raw(81, now - timedelta(minutes=5), 3, iob=2.9, dailyTotalBasal=5.5, lastBasalRate=0.0),
        raw(21, now - timedelta(minutes=2), 4, bolusId=9, insulinDelivered=3.0),
    ])
    assert 2.5 <= estimate_pump_state(s, now)["iob"] <= 2.9


def test_snapshot_order_survives_a_pump_clock_set_back():
    # the clock went back an hour between the bolus and the 81 that holds it
    now = datetime.now().replace(microsecond=0)
    s = extract([
        raw(20, now + timedelta(minutes=40), 1, bolusId=1, insulinDelivered=4.0, completionStatus=3),
        raw(81, now - timedelta(minutes=5), 2, iob=3.9, dailyTotalBasal=1.0),
    ])
    assert estimate_pump_state(s, now)["iob"] <= 3.9


def test_bolus_logged_after_snapshot_is_marked_but_iob_stays_the_pumps():
    # the report is over 10 minutes old; iob is still the pump's own number,
    # never projected to include the bolus logged after it
    now = datetime.now().replace(microsecond=0)
    s = extract([
        raw(81, now - timedelta(minutes=12), 1, iob=0.5, dailyTotalBasal=1.0),
        raw(20, now - timedelta(minutes=3), 2, bolusId=1, insulinDelivered=4.0, completionStatus=3),
    ])
    assert [b["afterSnapshot"] for b in s["recentBoluses"]] == [True]
    assert estimate_pump_state(s, now)["iob"] == 0.5


def test_snapshot_carries_tandems_utc_time():
    evt = raw(81, datetime(2026, 10, 4, 16, 0, 31), 1, iob=4.1, dailyTotalBasal=8.0)
    evt["estimatedDateTime"] = "2026-10-04T20:02:54Z"
    s = extract([evt])
    assert s["lastEventTimestamp"] == "2026-10-04T16:00:31"
    assert s["lastEventUtc"] == "2026-10-04T20:02:54Z"


def test_latest_event_of_any_type_dates_the_feed():
    # the 81 snapshot lands every 10 min; cgm and basal events every ~5, so
    # the newest event says how current the feed is, not the snapshot
    snap = raw(81, datetime(2026, 10, 15, 2, 30, 31), 1, iob=1.2, dailyTotalBasal=8.0)
    snap["estimatedDateTime"] = "2026-10-15T06:32:55Z"
    cgm = raw(399, datetime(2026, 10, 15, 2, 32, 59), 2, currentGlucoseDisplayValue=140, glucoseValueStatus=0)
    cgm["estimatedDateTime"] = "2026-10-15T06:35:23Z"
    older = raw(279, datetime(2026, 10, 15, 2, 27, 13), 3, commandedRate=700)
    older["estimatedDateTime"] = "2026-10-15T06:29:37Z"   # logged later by sequence, older in time
    s = extract([snap, cgm, older])
    assert s["lastEventUtc"] == "2026-10-15T06:32:55Z"
    assert s["latestEventUtc"] == "2026-10-15T06:35:23Z"


def test_no_utc_times_leaves_the_feed_time_unset():
    s = extract([raw(81, datetime(2026, 10, 15, 2, 30, 31), 1, iob=1.2, dailyTotalBasal=8.0)])
    assert s["latestEventUtc"] is None


def test_displayed_times_use_tandems_utc_and_math_keeps_the_pump_clock():
    # pump clock an hour ahead of real time (a missed dst change)
    now = datetime.now().replace(microsecond=0)

    def ev(code, t, seq, **props):
        e = raw(code, t, seq, **props)
        e["estimatedDateTime"] = (t - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        return e

    s = extract([
        ev(81, now - timedelta(minutes=20), 1, iob=1.0, dailyTotalBasal=2.0),
        ev(399, now - timedelta(minutes=15), 2, currentGlucoseDisplayValue=140, glucoseValueStatus=0),
        ev(279, now - timedelta(minutes=15), 3, commandedRate=700),
        ev(20, now - timedelta(minutes=10), 4, bolusId=1, insulinDelivered=2.0, completionStatus=3),
    ])
    utc = (now - timedelta(minutes=10, hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert s["lastBolus"]["timestamp"] == utc
    assert s["chartEvents"][0]["t"] == utc
    assert s["cgmReadings"][0]["timestamp"].endswith("Z")
    assert s["basalSeries"][0]["t"].endswith("Z")
    # the estimate's inputs stay on the pump clock
    assert s["recentBoluses"][0]["timestamp"] == (now - timedelta(minutes=10)).isoformat()
    assert s["lastEventTimestamp"] == (now - timedelta(minutes=20)).isoformat()


def test_extended_bolus_shows_tandems_utc_and_keeps_the_pump_clock_for_math():
    now = datetime.now().replace(microsecond=0)
    e = raw(59, now - timedelta(minutes=5), 1, bolusId=3, bolexSize=1.5)
    e["estimatedDateTime"] = (now - timedelta(minutes=5, hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    ext = extract([e])["activeExtendedBolus"]
    assert ext["timestamp"] == (now - timedelta(minutes=5)).isoformat()
    assert ext["shown"] == e["estimatedDateTime"]


def test_utc_time_without_an_offset_is_dropped():
    """read in the dashboard as pc-local, a bare time would shift every pump time by hours"""
    e = raw(81, datetime(2026, 10, 4, 12, 0), 1, iob=1.0)
    for value, kept in (("2026-10-04T16:00:00Z", True), ("2026-10-04T16:00:00+00:00", True),
                        ("2026-10-04T16:00:00", False), ("garbage", False), (None, False), (5, False)):
        e["estimatedDateTime"] = value
        assert tc.normalize_pump_log_event(e)["utc"] == (value if kept else None)
