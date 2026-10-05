"""
tandem source poller. checks pump metadata on a schedule fitted to the pump's
upload rhythm and pulls events when a new upload lands.

the pump uploads through the phone roughly hourly. right after an upload the
poller checks every QUIET_MAX (catches early manual syncs), from DUE_LEAD
before the expected upload it checks every DUE_INTERVAL, and once the upload
is overdue it backs off to OVERDUE_INTERVAL, then LONG_OVERDUE_INTERVAL. the
expected interval is the median of recent upload gaps measured on tandem's
own lastUploadDate, so poll timing never skews the stats.

every check is logged to tandem_upload_log.jsonl.
"""

import asyncio
import json
import logging
import os
import random
import statistics
from collections import deque
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Callable, Optional

from demo_data import generate_demo_pump_state

log = logging.getLogger("pumpdash")

# schedule (seconds)
QUIET_MAX = 20 * 60              # longest sleep between checks after an upload
DUE_LEAD = 4 * 60                # start fast checks this long before expected
DUE_INTERVAL = 3 * 60            # cadence while an upload is due
DUE_WINDOW_AFTER = 15 * 60       # keep the fast cadence this long past expected
OVERDUE_INTERVAL = 5 * 60        # upload late
LONG_OVERDUE_AFTER = 2 * 3600    # since last upload
LONG_OVERDUE_INTERVAL = 10 * 60  # phone out of range, pump offline, overnight
RETRY_INTERVAL = 3 * 60          # metadata or event fetch failed
DEFAULT_UPLOAD_INTERVAL = 60 * 60
MIN_EXPECTED, MAX_EXPECTED = 30 * 60, 120 * 60
MIN_SLEEP = 60
LOG_KEEP_LINES = 5000  # about two weeks of checks; older lines are trimmed
LOG_TRIM_EVERY = 500   # checks between trims while running, besides one at start

# the backend's data and log folder. user-writable; next to __file__ would be
# the PyInstaller onefile temp dir, wiped on exit
DATA_DIR = Path(os.environ.get("APPDATA") or Path.home()) / "PumpDash"
PATTERN_LOG = DATA_DIR / "tandem_upload_log.jsonl"


def _parse_utc(ts: Optional[str]) -> Optional[datetime]:
    """tandem utc timestamp ('...Z', optional millis) -> aware datetime."""
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _parse_naive(ts: Optional[str]) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(ts[:19]) if ts else None
    except ValueError:
        return None


def _read_log(trim: bool = False) -> list[dict]:
    """parsed upload-log entries, skipping torn lines (a hard kill can leave a
    partial last line). with trim, rewrites the file down to LOG_KEEP_LINES."""
    if not PATTERN_LOG.exists():
        return []
    try:
        lines = PATTERN_LOG.read_text(encoding="utf-8").splitlines()
    except OSError as e:
        log.warning(f"[TandemPoller] Could not read upload log: {e}")
        return []
    if trim and len(lines) > LOG_KEEP_LINES:
        lines = lines[-LOG_KEEP_LINES:]
        try:
            PATTERN_LOG.write_text("\n".join(lines) + "\n", encoding="utf-8")
        except OSError as e:
            log.warning(f"[TandemPoller] Could not trim upload log: {e}")
    entries = []
    for line in lines:
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(entry, dict):
            entries.append(entry)
    return entries


def next_check_delay(now: datetime, last_upload: Optional[datetime], expected: float) -> int:
    """seconds until the next metadata check. pure, for testing."""
    if last_upload is None:
        return OVERDUE_INTERVAL
    elapsed = (now - last_upload).total_seconds()
    due_start = expected - DUE_LEAD
    if elapsed < due_start:
        return int(max(MIN_SLEEP, min(QUIET_MAX, due_start - elapsed)))
    if elapsed < expected + DUE_WINDOW_AFTER:
        return DUE_INTERVAL
    if elapsed < LONG_OVERDUE_AFTER:
        return OVERDUE_INTERVAL
    return LONG_OVERDUE_INTERVAL


class TandemPoller:
    def __init__(self, tandem_mgr, broadcast_fn: Optional[Callable] = None):
        self.mgr = tandem_mgr
        self.broadcast = broadcast_fn
        self._running = False
        self._task: Optional[asyncio.Task] = None
        # newest maxDateWithEvents logged as a detection (drives the stats)
        self._last_seen_max: Optional[str] = None
        # newest maxDateWithEvents whose events were fetched; lags the above
        # only after a failed pull, which then retries on the next check
        self._last_max_event: Optional[str] = None
        self._last_upload: Optional[datetime] = None
        self._upload_gaps: deque = deque(maxlen=20)  # seconds
        self._logged_since_trim = 0

        DATA_DIR.mkdir(parents=True, exist_ok=True)

        # restore the last detection so a restart doesn't re-announce old
        # data, and seed the upload rhythm from logged history
        prev_upload = None
        prev_event = None
        for entry in _read_log(trim=True):
            if not entry.get("found_new_data"):
                continue
            self._last_seen_max = entry.get("max_event_timestamp")
            up = _parse_utc(entry.get("last_uploaded_at"))
            ev = _parse_naive(entry.get("max_event_timestamp"))
            if up and prev_upload:
                self._note_gap((up - prev_upload).total_seconds())
            elif ev and prev_event and not up:
                self._note_gap((ev - prev_event).total_seconds())
            prev_upload, prev_event = up, ev
            if up:
                self._last_upload = up
        self._last_max_event = self._last_seen_max

    def _note_gap(self, seconds: float):
        if 3 * 60 < seconds < 4 * 3600:
            self._upload_gaps.append(seconds)

    def expected_interval(self) -> float:
        if len(self._upload_gaps) >= 3:
            exp = statistics.median(self._upload_gaps)
        else:
            exp = DEFAULT_UPLOAD_INTERVAL
        return max(MIN_EXPECTED, min(MAX_EXPECTED, exp))

    def start(self):
        self._running = True
        self._task = asyncio.ensure_future(self._poll_loop())
        log.info("[TandemPoller] Started - adaptive schedule, "
                 f"expected upload every ~{round(self.expected_interval() / 60)} min")

    def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()

    def _log_check(self, found_new: bool, max_event_ts: Optional[str],
                   last_uploaded_at: Optional[str] = None, next_check_s: Optional[int] = None):
        entry = {
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "found_new_data": found_new,
            "max_event_timestamp": max_event_ts,
            "previous_max_event": self._last_seen_max,
            "last_uploaded_at": last_uploaded_at,
            "next_check_s": next_check_s,
        }
        try:
            with open(PATTERN_LOG, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
        except OSError as e:
            log.warning(f"[TandemPoller] Log error: {e}")
        self._logged_since_trim += 1
        if self._logged_since_trim >= LOG_TRIM_EVERY:
            self._logged_since_trim = 0
            _read_log(trim=True)

    async def _poll_loop(self):
        while self._running:
            delay = await self._check()
            if self.mgr.auth_retry_at is None:
                log.warning("[TandemPoller] Stopped: Tandem rejected the saved password")
                self._running = False
            if not self._running:
                break
            await asyncio.sleep(delay)

    async def _check(self) -> int:
        """one metadata check (plus an events pull when new data landed).
        returns seconds until the next check."""
        try:
            meta = await asyncio.to_thread(self.mgr.fetch_metadata)
            if not meta:
                self._log_check(False, None, next_check_s=RETRY_INTERVAL)
                return RETRY_INTERVAL

            uploaded_raw = meta.get("lastUploadedAt")
            uploaded = _parse_utc(uploaded_raw)
            if uploaded and (self._last_upload is None or uploaded > self._last_upload):
                if self._last_upload is not None:
                    self._note_gap((uploaded - self._last_upload).total_seconds())
                self._last_upload = uploaded

            max_event_ts = meta.get("maxDateWithEvents")
            is_new = max_event_ts is not None and max_event_ts != self._last_seen_max
            # also fetch while nothing is cached: if the pull at connect
            # failed, waiting for the next upload could leave the panel empty
            # for an hour or more
            needs_fetch = max_event_ts is not None and (
                max_event_ts != self._last_max_event or not self.mgr.cached_pump_state()
            )

            fetch_failed = False
            if needs_fetch:
                log.info(f"[TandemPoller] New data - maxEvent: {max_event_ts}")
                now = datetime.now(timezone.utc)
                min_date = (now - timedelta(days=7)).strftime("%Y-%m-%d")
                max_date = (now + timedelta(days=1)).strftime("%Y-%m-%d")
                events = await asyncio.to_thread(self.mgr.fetch_pump_events, min_date, max_date)
                if events:
                    pump_state = await asyncio.to_thread(self.mgr.extract_pump_state, events, meta)
                    # mark fetched only once applied, so a failed pull retries
                    # on the next check instead of waiting for the next upload
                    self._last_max_event = max_event_ts
                    if self.broadcast:
                        # raw state; the server estimates before sending
                        await self.broadcast({"type": "pump_update", "data": pump_state})
                    log.info(f"[TandemPoller] Got {len(events)} events")
                else:
                    fetch_failed = True
                    log.warning("[TandemPoller] Event pull failed, retrying next check")

            if fetch_failed:
                delay = RETRY_INTERVAL
            else:
                delay = next_check_delay(datetime.now(timezone.utc), self._last_upload,
                                         self.expected_interval())
            self._log_check(is_new, max_event_ts, uploaded_raw, delay)
            if is_new:
                self._last_seen_max = max_event_ts
            return delay

        except Exception as e:
            log.warning(f"[TandemPoller] Check error: {e}")
            self._log_check(False, None, next_check_s=RETRY_INTERVAL)
            return RETRY_INTERVAL

    @staticmethod
    def get_pattern_summary() -> dict:
        """upload log stats. gaps and detection times use tandem's own
        lastUploadDate when logged (exact, independent of poll timing), else
        the time of the check that saw the upload."""
        entries = _read_log()
        detections = [
            e.get("last_uploaded_at") or e.get("checked_at")
            for e in entries if e.get("found_new_data")
        ]
        detections = [d for d in detections if d]

        intervals = []
        for d1, d2 in zip(detections, detections[1:]):
            t1, t2 = _parse_utc(d1), _parse_utc(d2)
            if not t1 or not t2:
                continue
            mins = (t2 - t1).total_seconds() / 60
            if 3 < mins < 240:
                intervals.append(round(mins, 1))

        return {
            "total_checks": len(entries),
            "total_detections": len(detections),
            "check_schedule": "adaptive",
            "recent_upload_intervals": intervals[-20:],
            "avg_upload_interval": round(sum(intervals) / len(intervals), 1) if intervals else None,
            "recent_detections": detections[-20:],
        }


class DemoTandemPoller:
    """pushes a fresh simulated pump state about hourly, like real uploads."""

    def __init__(self, broadcast_fn: Optional[Callable] = None):
        self.broadcast = broadcast_fn
        self._running = False
        self._task: Optional[asyncio.Task] = None

    def start(self):
        self._running = True
        self._task = asyncio.ensure_future(self._poll_loop())
        log.info("[DemoTandemPoller] Started")

    def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()

    async def _poll_loop(self):
        while self._running:
            wait = (55 + random.randint(0, 10)) * 60
            await asyncio.sleep(wait)
            if not self._running:
                break
            pump_state = generate_demo_pump_state()
            if self.broadcast:
                await self.broadcast({"type": "pump_update", "data": pump_state})

    @staticmethod
    def get_pattern_summary() -> dict:
        return {
            "total_checks": 0,
            "total_detections": 0,
            "check_schedule": "adaptive",
            "recent_upload_intervals": [],
            "avg_upload_interval": None,
            "recent_detections": [],
            "demo": True,
        }
