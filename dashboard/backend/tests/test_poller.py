import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

import tandem_poller as tp


@pytest.fixture(autouse=True)
def fresh_log():
    tp.DATA_DIR.mkdir(parents=True, exist_ok=True)
    if tp.PATTERN_LOG.exists():
        tp.PATTERN_LOG.unlink()
    yield


def write_log(entries, extra_line=None):
    text = "\n".join(json.dumps(e) for e in entries) + "\n"
    if extra_line:
        text += extra_line
    tp.PATTERN_LOG.write_text(text, encoding="utf-8")


T0 = datetime(2026, 10, 4, 10, 0, tzinfo=timezone.utc)


class FixedRng:
    """stands in for random: randint gives the offset, random the sign draw."""
    def __init__(self, offset, sign_draw):
        self.offset, self.sign_draw = offset, sign_draw

    def randint(self, a, b):
        assert (a, b) == (tp.CHECK_JITTER_MIN, tp.CHECK_JITTER_MAX)
        return self.offset

    def random(self):
        return self.sign_draw


@pytest.mark.parametrize("offset,sign_draw,expected", [
    (1, 0.2, 301), (60, 0.2, 360),     # late by 1..60 s
    (1, 0.8, 299), (60, 0.8, 240),     # early by 1..60 s
    (37, 0.49, 337), (37, 0.5, 263),
])
def test_next_check_is_5_min_give_or_take_1_to_60_s(offset, sign_draw, expected):
    assert tp.next_check_delay(FixedRng(offset, sign_draw)) == expected


def test_next_check_spreads_over_the_whole_range_and_never_lands_on_5_min():
    import random
    rng = random.Random(42)
    delays = [tp.next_check_delay(rng) for _ in range(5000)]
    assert set(delays) == set(range(240, 300)) | set(range(301, 361))
    assert 0.45 < sum(d < 300 for d in delays) / len(delays) < 0.55


def test_learn_rhythm_needs_three_gaps():
    assert tp.learn_rhythm([]) is None
    assert tp.learn_rhythm([300, 300]) is None
    r = tp.learn_rhythm([300, 300, 300])
    assert r.period == 300 and r.samples == 3


def test_learn_rhythm_from_jittered_uploads():
    jitter = [-40, 25, -10, 60, 5, -30, 15, 45, -20, 0, 35, -50]
    r = tp.learn_rhythm([300 + j for j in jitter])
    assert r.period == pytest.approx(300 + 35 / 12)     # mean gap
    assert r.samples == 12 and r.fast


def test_a_gap_spanning_uploads_between_checks_stays_out_of_the_rhythm():
    r = tp.learn_rhythm([300] * 6 + [600, 300, 610])
    assert r.period == 300 and r.samples == 7


def test_wide_jitter_keeps_the_true_period():
    # on a fixed 5-minute grid, each upload up to 2 min either side: single gaps run 60..540 s
    rnd = __import__("random").Random(7)
    ups = sorted(i * 300 + rnd.uniform(-120, 120) for i in range(30))
    r = tp.learn_rhythm([b - a for a, b in zip(ups, ups[1:])][-tp.RHYTHM_SAMPLES:])
    assert 285 <= r.period <= 315


def test_learn_rhythm_drops_the_other_regime():
    # hourly history, then 5-minute uploads: hourly gaps are 12 periods, not noise
    r = tp.learn_rhythm([3600] * 8 + [300] * 5)
    assert r.period == 300 and r.samples == 5
    # and back: 5-minute history, then hourly
    r = tp.learn_rhythm([300] * 15 + [3600] * 5)
    assert r.period == 3600 and not r.fast


def test_rhythm_describes_itself():
    assert tp.Rhythm(302.5, 12).describe() == "every 5:02 (n=12)"


def test_fast_mode_threshold():
    assert tp.is_fast(5 * 60) and tp.is_fast(tp.FAST_MODE_MAX)
    assert not tp.is_fast(tp.FAST_MODE_MAX + 1) and not tp.is_fast(60 * 60)


def _hourly_log(n, start=datetime(2026, 10, 4, 10, 0, tzinfo=timezone.utc), gap=timedelta(hours=1)):
    return [{"checked_at": (start + i * gap).isoformat(), "found_new_data": True,
             "max_event_timestamp": f"seed-{i}",
             "last_uploaded_at": (start + i * gap).strftime("%Y-%m-%dT%H:%M:%SZ")} for i in range(n)]


def test_learned_interval_answers_from_the_first_gap():
    # nothing seen yet: an hour, so an hourly pump is never called disconnected
    write_log(_hourly_log(1))
    assert tp.TandemPoller(None).learned_interval() == 3600
    write_log(_hourly_log(2))
    assert tp.TandemPoller(None).learned_interval() == 3600
    write_log(_hourly_log(4))
    assert tp.TandemPoller(None).learned_interval() == 3600
    # one short gap is enough to judge by the 5-minute rhythm
    write_log(_hourly_log(2, gap=timedelta(minutes=5)))
    assert tp.TandemPoller(None).learned_interval() == 300


def test_learned_interval_turns_fast_with_the_first_5_minute_gap():
    write_log(_hourly_log(4) + _hourly_log(2, start=datetime(2026, 10, 4, 13, 0, tzinfo=timezone.utc), gap=timedelta(minutes=5))[1:])
    p = tp.TandemPoller(None)
    assert list(p._upload_gaps)[-2:] == [3600, 300]
    assert p.learned_interval() == 300


def test_gaps_down_to_a_minute_count_toward_the_rhythm():
    write_log(_hourly_log(4, gap=timedelta(minutes=4, seconds=50)))
    p = tp.TandemPoller(None)
    assert list(p._upload_gaps) == [290, 290, 290]
    assert tp.is_fast(p.expected_interval())


def test_hourly_rhythm_turns_fast_once_5_minute_uploads_start():
    """sugarmate connected: uploads every 5 min after an hourly history. the
    probe sees each one, and the rhythm flips once they are the median."""
    async def run():
        mgr = FakeMgr()
        write_log(_hourly_log(5))  # 4 hourly gaps
        p = tp.TandemPoller(mgr)
        assert not tp.is_fast(p.expected_interval())

        # the first upload after the hourly history, then every 5 minutes
        delay = None
        for i, ago in enumerate([25.5, 20.5, 15.5, 10.5, 5.5, 0.5]):
            mgr.meta = {"lastUploadedAt": _stamp(ago), "maxDateWithEvents": f"2026-10-14T19:{i:02d}:00"}
            delay = await p._check()
        assert list(p._upload_gaps)[-5:] == [300] * 5
        assert tp.is_fast(p.expected_interval()) and p.learned_interval() == 300
        assert 240 <= delay <= 360 and delay != 300
        assert mgr.fetches == 6

    asyncio.run(run())


def test_a_slow_rhythm_still_checks_every_5_min():
    async def run():
        mgr = FakeMgr()
        write_log(_hourly_log(5))
        p = tp.TandemPoller(mgr)
        mgr.meta = {"lastUploadedAt": _stamp(1), "maxDateWithEvents": "2026-10-14T19:00:00"}
        delay = await p._check()
        assert not tp.is_fast(p.expected_interval())
        assert 240 <= delay <= 360 and delay != 300

    asyncio.run(run())


def test_rhythm_survives_a_restart():
    start = datetime(2026, 10, 14, 23, 49, 40, tzinfo=timezone.utc)
    jitter = [0, -40, 25, -10, 60, 5, -30, 15, 45, -20, 0, 35, -50]
    entries, t = [], start
    for i, j in enumerate(jitter):
        t += timedelta(seconds=300 + j) if i else timedelta(0)
        entries.append({"checked_at": t.isoformat(), "found_new_data": True, "max_event_timestamp": f"e{i}",
                        "last_uploaded_at": t.strftime("%Y-%m-%dT%H:%M:%SZ")})
    write_log(entries)
    r = tp.TandemPoller(None).rhythm()
    assert r.fast and r.samples == 12
    assert r.period == pytest.approx(300 + 35 / 12, abs=0.01)


def test_fast_rhythm_drops_back_to_hourly():
    async def run():
        mgr = FakeMgr()
        write_log(_hourly_log(10, gap=timedelta(minutes=5)))  # 9 fast gaps
        p = tp.TandemPoller(mgr)
        assert tp.is_fast(p.expected_interval())
        # sugarmate disconnected: hourly uploads again
        for i, ago in enumerate([300, 240, 180, 120, 60, 0.5]):
            mgr.meta = {"lastUploadedAt": _stamp(ago), "maxDateWithEvents": f"2026-10-15T0{i}:00:00"}
            await p._check()
        assert not tp.is_fast(p.expected_interval())

    asyncio.run(run())


def test_failed_check_in_fast_mode_retries_within_a_minute():
    async def run():
        mgr = FakeMgr()  # meta None: the check fails
        write_log(_hourly_log(5, gap=timedelta(minutes=5)))
        p = tp.TandemPoller(mgr)
        assert await p._check() == tp.FAST_RETRY_INTERVAL
        mgr.backoff = 200.5
        assert await p._check() == 201

    asyncio.run(run())


def test_restore_survives_a_torn_line_and_seeds_rhythm():
    write_log([
        {"checked_at": "2026-10-04T10:03:00+00:00", "found_new_data": True, "max_event_timestamp": "a", "last_uploaded_at": "2026-10-04T10:00:00Z"},
        {"checked_at": "2026-10-04T11:04:00+00:00", "found_new_data": True, "max_event_timestamp": "b", "last_uploaded_at": "2026-10-04T11:01:00Z"},
        {"checked_at": "2026-10-04T12:03:00+00:00", "found_new_data": True, "max_event_timestamp": "c", "last_uploaded_at": "2026-10-04T12:02:00Z"},
    ], extra_line='{"checked_at": "2026-10-04T12:0')
    p = tp.TandemPoller(None)
    assert p._last_seen_max == "c" and p._last_max_event == "c"
    assert list(p._upload_gaps) == [61 * 60, 61 * 60]


def test_summary_uses_tandem_upload_times():
    write_log([
        {"checked_at": "2026-10-04T10:03:00+00:00", "found_new_data": True, "last_uploaded_at": "2026-10-04T10:00:30Z"},
        {"checked_at": "2026-10-04T11:05:00+00:00", "found_new_data": True, "last_uploaded_at": "2026-10-04T11:01:30.250Z"},
        {"checked_at": "2026-10-04T11:10:00+00:00", "found_new_data": False},
    ])
    s = tp.TandemPoller.get_pattern_summary()
    assert s["total_checks"] == 3 and s["total_detections"] == 2
    assert s["recent_upload_intervals"] == [61.0]
    assert s["recent_detections"][-1] == "2026-10-04T11:01:30.250Z"
    assert s["typical_upload_interval"] is None and s["upload_rhythm"] is None  # too few gaps


def test_summary_reports_the_fast_rhythm():
    write_log(_hourly_log(5) + _hourly_log(8, start=datetime(2026, 10, 4, 15, 5, tzinfo=timezone.utc),
                                           gap=timedelta(minutes=5)))
    s = tp.TandemPoller.get_pattern_summary()
    assert s["typical_upload_interval"] == 5.0 and s["upload_rhythm"] == "fast"
    assert s["recent_upload_intervals"][-7:] == [5.0] * 7
    assert s["check_schedule"] == "every 5 min +/- 1-60 s"


def test_log_trimmed_on_start():
    write_log([{"checked_at": "x", "found_new_data": False}] * (tp.LOG_KEEP_LINES + 50))
    tp.TandemPoller(None)
    assert len(tp.PATTERN_LOG.read_text().splitlines()) == tp.LOG_KEEP_LINES


def test_log_trimmed_while_running():
    p = tp.TandemPoller(None)
    write_log([{"checked_at": "x", "found_new_data": False}] * tp.LOG_KEEP_LINES)
    for _ in range(tp.LOG_TRIM_EVERY):
        p._log_check(False, None)
    assert len(tp.PATTERN_LOG.read_text().splitlines()) == tp.LOG_KEEP_LINES


class FakeMgr:
    def __init__(self):
        self.auth_retry_at = 0.0
        self.meta = None
        self.fail = False
        self.fetches = 0
        self.state = {}
        self.recent = None  # what recent_metadata() hands back
        self.backoff = 0.0  # what retry_after() reports

    def fetch_metadata(self):
        return self.meta

    def recent_metadata(self):
        return self.recent

    def retry_after(self):
        return self.backoff

    def fetch_pump_events(self, a, b):
        self.fetches += 1
        return None if self.fail else [{"name": "LID_DAILY_BASAL"}]

    def extract_pump_state(self, events, meta):
        self.state = {"iob": 1.0}
        return self.state

    def cached_pump_state(self):
        return self.state


def test_failed_pull_retries_soon_and_upload_is_logged_once():
    async def run():
        mgr, sent = FakeMgr(), []

        async def broadcast(msg):
            sent.append(msg)

        p = tp.TandemPoller(mgr, broadcast)
        uploaded = (datetime.now(timezone.utc) - timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        mgr.meta = {"lastUploadedAt": uploaded, "maxDateWithEvents": "2026-10-04T10:00:00"}
        mgr.fail = True
        assert await p._check() == tp.FAST_RETRY_INTERVAL  # 5-minute uploads assumed
        mgr.fail = False
        delay = await p._check()
        # the window the next 5-minute upload lands in opens 3:45 after this one
        assert mgr.fetches == 2 and len(sent) == 1 and 240 <= delay <= 360
        await p._check()
        assert mgr.fetches == 2  # nothing new, no pull
        lines = [json.loads(line) for line in tp.PATTERN_LOG.read_text().splitlines()]
        assert sum(1 for line in lines if line["found_new_data"]) == 1

    asyncio.run(run())


def _stamp(minutes_ago):
    t = datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def test_upload_without_new_events_leaves_the_schedule_alone():
    """the pump bumps lastUploadedAt at each profile segment boundary with no
    new events. that must not restart the clock, or the poller sleeps through
    the real upload that follows."""
    async def run():
        mgr = FakeMgr()
        p = tp.TandemPoller(mgr)
        first, empty, second = _stamp(50), _stamp(20), _stamp(1)

        mgr.meta = {"lastUploadedAt": first, "maxDateWithEvents": "2026-10-04T10:00:00"}
        await p._check()
        assert p._last_upload == tp._parse_utc(first)

        mgr.meta = {"lastUploadedAt": empty, "maxDateWithEvents": "2026-10-04T10:00:00"}
        delay = await p._check()
        assert p._last_upload == tp._parse_utc(first)
        assert list(p._upload_gaps) == []
        assert 240 <= delay <= 360

        mgr.meta = {"lastUploadedAt": second, "maxDateWithEvents": "2026-10-04T11:00:00"}
        await p._check()
        assert p._last_upload == tp._parse_utc(second)
        assert list(p._upload_gaps) == [49 * 60]
        assert mgr.fetches == 2

    asyncio.run(run())


def test_events_that_land_after_the_upload_stamp_still_count():
    """tandem can update lastUploadedAt a check or two before the events
    show up. the upload counts once its events do."""
    async def run():
        mgr = FakeMgr()
        p = tp.TandemPoller(mgr)
        first, second = _stamp(62), _stamp(2)

        mgr.meta = {"lastUploadedAt": first, "maxDateWithEvents": "2026-10-04T10:00:00"}
        await p._check()
        mgr.meta = {"lastUploadedAt": second, "maxDateWithEvents": "2026-10-04T10:00:00"}
        await p._check()
        assert p._last_upload == tp._parse_utc(first)

        mgr.meta = {"lastUploadedAt": second, "maxDateWithEvents": "2026-10-04T11:00:00"}
        await p._check()
        assert p._last_upload == tp._parse_utc(second)
        assert list(p._upload_gaps) == [60 * 60]

    asyncio.run(run())


def test_empty_cache_is_fetched_even_without_a_new_upload():
    """the pull at connect failed, and the upload log from the last run
    already has the current upload: the next check still fetches."""
    async def run():
        mgr, sent = FakeMgr(), []

        async def broadcast(msg):
            sent.append(msg)

        max_event = "2026-10-04T10:00:00"
        write_log([{"checked_at": "x", "found_new_data": True, "max_event_timestamp": max_event,
                    "last_uploaded_at": "2026-10-04T10:01:00Z"}])
        p = tp.TandemPoller(mgr, broadcast)
        mgr.meta = {"lastUploadedAt": "2026-10-04T10:01:00Z", "maxDateWithEvents": max_event}
        await p._check()
        assert mgr.fetches == 1 and len(sent) == 1
        await p._check()
        assert mgr.fetches == 1  # cached now, and nothing new

    asyncio.run(run())


def test_poller_stops_once_the_password_is_rejected(monkeypatch):
    async def run():
        mgr = FakeMgr()
        p = tp.TandemPoller(mgr)
        checks = []

        async def check():
            checks.append(1)
            mgr.auth_retry_at = None
            return 1

        monkeypatch.setattr(p, "_check", check)
        p._running = True
        await asyncio.wait_for(p._poll_loop(), 1)
        assert checks == [1] and not p._running

    asyncio.run(run())


def test_failed_check_waits_out_the_client_backoff():
    async def run():
        mgr = FakeMgr()  # meta None: the check fails
        p = tp.TandemPoller(mgr)
        mgr.backoff = 1500.2
        assert await p._check() == 1501
        mgr.backoff = 0
        # rhythm not learned yet: 5-minute uploads are assumed, so the fast retry
        assert await p._check() == tp.FAST_RETRY_INTERVAL

    asyncio.run(run())


def test_connect_fetch_stands_in_for_the_first_check():
    mgr = FakeMgr()
    uploaded = _stamp(2)
    mgr.recent = {"lastUploadedAt": uploaded, "maxDateWithEvents": "2026-10-04T10:00:00"}
    mgr.state = {"iob": 1.0, "lastUploadedAt": uploaded}
    p = tp.TandemPoller(mgr)
    assert 240 <= p._first_delay() <= 360
    assert p._last_upload == tp._parse_utc(uploaded)
    # the first real check sees the same upload and pulls nothing
    mgr.meta = mgr.recent
    asyncio.run(p._check())
    assert mgr.fetches == 0
    lines = [json.loads(line) for line in tp.PATTERN_LOG.read_text().splitlines()]
    assert [line["found_new_data"] for line in lines] == [True, False]


def test_first_check_after_a_failed_connect_fetch_waits_out_any_backoff():
    mgr = FakeMgr()
    p = tp.TandemPoller(mgr)
    mgr.backoff = 400.5
    assert p._first_delay() == 401
    mgr.backoff = 0
    assert p._first_delay() == 0
    # metadata from connect but no pump state: the fetch failed, check now
    mgr.recent = {"lastUploadedAt": _stamp(2), "maxDateWithEvents": "2026-10-04T10:00:00"}
    assert p._first_delay() == 0


def test_repeated_failures_pause_the_poller_until_resumed():
    async def run():
        mgr = FakeMgr()  # meta None: every check fails
        p = tp.TandemPoller(mgr)
        delays = [await p._check() for _ in range(tp.CIRCUIT_THRESHOLD)]
        assert all(d < tp.CIRCUIT_COOL_OFF for d in delays[:-1])
        assert delays[-1] >= tp.CIRCUIT_COOL_OFF and p.paused
        p._wake = asyncio.Event()
        assert p.resume_if_paused() and not p.paused and p._wake.is_set()
        assert not p.resume_if_paused()  # nothing to resume now
        mgr.meta = {"lastUploadedAt": _stamp(1), "maxDateWithEvents": "2026-10-04T10:00:00"}
        assert 240 <= await p._check() <= 360

    asyncio.run(run())


def test_each_rate_limit_slows_every_later_check():
    async def run():
        mgr = FakeMgr()
        mgr.rate_limits = 0
        p = tp.TandemPoller(mgr)
        mgr.meta = {"lastUploadedAt": _stamp(1), "maxDateWithEvents": "2026-10-04T10:00:00"}
        mgr.rate_limits = 1
        assert 480 <= await p._check() <= 720
        mgr.rate_limits = 5
        assert 1920 <= await p._check() <= 2880  # capped at 8 times
        assert p.schedule()["rateLimitFactor"] == tp.RATE_LIMIT_MAX_FACTOR

    asyncio.run(run())


def test_sleep_keeps_the_floor_between_checks_and_reports_the_next_one():
    async def run():
        p = tp.TandemPoller(FakeMgr())
        p.last_check_at = datetime.now(timezone.utc)
        task = asyncio.ensure_future(p._sleep(0))
        await asyncio.sleep(0.05)
        assert not task.done()  # held to MIN_CHECK_GAP
        nxt = p.next_check_at
        assert nxt is not None and (nxt - p.last_check_at).total_seconds() >= tp.MIN_CHECK_GAP - 1
        assert p.schedule()["nextCheckAt"] == nxt.isoformat()
        task.cancel()

    asyncio.run(run())
