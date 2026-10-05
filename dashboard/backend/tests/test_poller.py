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


@pytest.mark.parametrize("minutes_since,expected", [
    (1, 20 * 60),          # just uploaded: quiet cadence
    (50, 6 * 60),          # last quiet sleep ends at the due window
    (57, 3 * 60),          # due: fast checks
    (70, 3 * 60),          # still within the due window
    (90, 5 * 60),          # overdue
    (180, 10 * 60),        # long overdue
])
def test_next_check_delay(minutes_since, expected):
    assert tp.next_check_delay(T0 + timedelta(minutes=minutes_since), T0, 60 * 60) == expected


def test_no_upload_seen_yet_checks_every_5_min():
    assert tp.next_check_delay(T0, None, 3600) == tp.OVERDUE_INTERVAL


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

    def fetch_metadata(self):
        return self.meta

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
        assert await p._check() == tp.RETRY_INTERVAL
        mgr.fail = False
        delay = await p._check()
        assert mgr.fetches == 2 and len(sent) == 1 and 15 * 60 <= delay <= 20 * 60
        await p._check()
        assert mgr.fetches == 2  # nothing new, no pull
        lines = [json.loads(line) for line in tp.PATTERN_LOG.read_text().splitlines()]
        assert sum(1 for line in lines if line["found_new_data"]) == 1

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
