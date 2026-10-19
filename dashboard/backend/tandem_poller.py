"""
tandem source poller. checks pump metadata every ~5 minutes and pulls events
when a new upload lands.

the pump uploads through the phone every few minutes with sugarmate connected
(tandem as its data source), about hourly without. the poller does not chase
the uploads: it checks every CHECK_INTERVAL, give or take a random
CHECK_JITTER_MIN..CHECK_JITTER_MAX seconds either way, so an upload waits at
most about 6 minutes (typically about half that) to show, and the checks never
settle into a fixed phase against tandem's own timers.

the upload rhythm is still learned from gaps on tandem's own lastUploadDate
(see learn_rhythm). with a check every ~5 minutes only the newest upload per
check is seen, so the learned period cannot go below the check interval; it
decides fast vs slow (the retry delay after a failure), the dashboard's stale
limits and what the log says, not when to check.

only uploads that bring new events count toward the rhythm: the pump also
uploads at each profile time-segment boundary with nothing new.

after a failed check the next one waits RETRY_INTERVAL (FAST_RETRY_INTERVAL
in fast mode), or longer while the client is backing off (see
tandem_client.Cooldown). the provider's own fetch
at connect stands in for the first check, so starting up doesn't repeat it.

courtesy rules shared with the phone app (its PollingPolicy): checks never
come closer than MIN_CHECK_GAP; each 429 from tandem doubles the check
interval (up to RATE_LIMIT_MAX_FACTOR times) until the next sign-in; after
CIRCUIT_THRESHOLD failed checks in a row the poller pauses for
CIRCUIT_COOL_OFF, or until the window is brought back (resume_if_paused);
and a sign-in tandem has ended stops it until the user signs in again.

every check is logged to tandem_upload_log.jsonl.
"""

import asyncio
import json
import logging
import math
import os
import random
import statistics
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Callable, Iterable, Optional

from demo_data import generate_demo_pump_state

log = logging.getLogger("pumpdash")

# schedule (seconds): a check every CHECK_INTERVAL, give or take a random
# CHECK_JITTER_MIN..CHECK_JITTER_MAX seconds either way
CHECK_INTERVAL = 5 * 60
CHECK_JITTER_MIN, CHECK_JITTER_MAX = 1, 60
RETRY_INTERVAL = 3 * 60          # metadata or event fetch failed (minimum), slow rhythm
FAST_RETRY_INTERVAL = 60         # the same on the fast rhythm
MIN_CHECK_GAP = 45               # hard floor between two checks, whatever else says
CIRCUIT_THRESHOLD = 6            # failed checks in a row that pause the poller
CIRCUIT_COOL_OFF = 30 * 60       # how long it pauses
RATE_LIMIT_FACTOR = 2            # each 429 multiplies the check interval by this
RATE_LIMIT_MAX_FACTOR = 8

# sugarmate with tandem as its data source uploads every few minutes
FAST_UPLOAD_INTERVAL = 5 * 60
DEFAULT_UPLOAD_INTERVAL = FAST_UPLOAD_INTERVAL  # assumed until the rhythm is learned
FAST_MODE_MAX = 15 * 60          # learned period at or under this is fast mode

# rhythm learning (seconds)
MIN_EXPECTED, MAX_EXPECTED = 3 * 60, 120 * 60
MIN_GAP, MAX_GAP = 60, 4 * 3600  # upload gaps outside this say nothing about the rhythm
FAST_GAP_MAX = 15 * 60           # a gap this short means 5-minute uploads (sugarmate linked)
LEARNING_UPLOAD_INTERVAL = 3600  # judged by before any gap is seen: lenient, as on the phone
RHYTHM_SAMPLES = 24              # gaps kept: 2 h at 5-minute uploads
PERIOD_SAMPLES = 9               # newest gaps the rough period comes from
SHORT_CUTOFF, MERGE_CUTOFF = 0.15, 1.9  # gaps outside this many periods are another regime or merged
RHYTHM_LOG_EVERY = 12            # log the learned rhythm every this many uploads
LOG_KEEP_LINES = 5000  # about two weeks of checks either way; older lines are trimmed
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


def is_fast(expected: float) -> bool:
    """the learned rhythm is the 5-minute one, not a slow one (uploads missing)."""
    return expected <= FAST_MODE_MAX


@dataclass(frozen=True)
class Rhythm:
    """the pump's learned upload rhythm: seconds between uploads, and how
    many gaps it came from."""
    period: float
    samples: int = 0

    @property
    def fast(self) -> bool:
        return is_fast(self.period)

    def describe(self) -> str:
        p = round(self.period)
        return f"every {p // 60}:{p % 60:02d} (n={self.samples})"


def learn_rhythm(gaps: Iterable[float]) -> Optional[Rhythm]:
    """the upload rhythm from gaps between uploads (seconds, oldest first), or
    None with fewer than 3.

    the rough period is the median of the newest PERIOD_SAMPLES gaps, so a
    switch between a slow cadence and 5-minute uploads takes over within a few
    uploads. the period is then the mean of every kept gap of SHORT_CUTOFF to
    MERGE_CUTOFF rough periods: shorter or much longer ones are the other
    regime (an hourly gap is 12 five-minute periods), and one past
    MERGE_CUTOFF spans uploads that landed between checks."""
    gaps = list(gaps)
    recent = gaps[-PERIOD_SAMPLES:]
    if len(recent) < 3:
        return None
    rough = statistics.median(recent)
    single = [g for g in gaps if SHORT_CUTOFF * rough <= g <= MERGE_CUTOFF * rough]
    if len(single) < 3:
        single = recent
    return Rhythm(max(MIN_EXPECTED, min(MAX_EXPECTED, statistics.fmean(single))), len(single))


def next_check_delay(rng: Optional[random.Random] = None) -> int:
    """seconds until the next metadata check: CHECK_INTERVAL plus or minus a
    random CHECK_JITTER_MIN..CHECK_JITTER_MAX seconds, so 240-299 or 301-360,
    never on the interval itself."""
    r = rng or random
    offset = r.randint(CHECK_JITTER_MIN, CHECK_JITTER_MAX)
    return CHECK_INTERVAL + (offset if r.random() < 0.5 else -offset)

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
        self._upload_gaps: deque = deque(maxlen=RHYTHM_SAMPLES)  # seconds
        self._gaps_noted = 0
        self._logged_since_trim = 0
        # courtesy state (see the module docstring)
        self._failures = 0
        self._rate_factor = 1
        self._rate_limits_seen = getattr(tandem_mgr, "rate_limits", 0)
        self._paused = False
        self._wake: Optional[asyncio.Event] = None
        self.last_check_at: Optional[datetime] = None
        self.next_check_at: Optional[datetime] = None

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
        if MIN_GAP <= seconds < MAX_GAP:
            self._upload_gaps.append(seconds)

    def rhythm(self) -> Optional[Rhythm]:
        """the learned upload rhythm, or None before 3 gaps (5-minute uploads assumed)."""
        return learn_rhythm(self._upload_gaps)

    def expected_interval(self) -> float:
        r = self.rhythm()
        return r.period if r else DEFAULT_UPLOAD_INTERVAL

    def rhythm_learning(self) -> bool:
        """no upload gap seen yet, so learned_interval is a lenient placeholder."""
        return not self._upload_gaps

    def learned_interval(self) -> Optional[float]:
        """seconds between uploads as the dashboard should judge the pump: the
        5-minute rhythm (sugarmate linked to tandem source) once any of the
        last three gaps is 15 min or less, the observed period, 30 min to 2 h,
        for a pump that uploads hourly on its own, and an hour before any gap
        is seen, so a new install never calls an hourly pump disconnected."""
        gaps = list(self._upload_gaps)
        if not gaps:
            return float(LEARNING_UPLOAD_INTERVAL)
        r = self.rhythm()
        observed = r.period if r else statistics.median(gaps[-3:])
        if any(g <= FAST_GAP_MAX for g in gaps[-3:]):
            return float(max(MIN_GAP, observed)) if observed <= FAST_GAP_MAX else float(FAST_UPLOAD_INTERVAL)
        return float(min(2 * 3600, max(30 * 60, observed)))

    def start(self):
        self._running = True
        self._task = asyncio.ensure_future(self._poll_loop())
        r = self.rhythm()
        log.info("[TandemPoller] Started - adaptive schedule, "
                 + (f"upload rhythm {r.describe()} ({'fast' if r.fast else 'slow'})" if r
                    else "upload rhythm not learned yet (5-minute uploads assumed)"))

    def _retry_delay(self) -> int:
        """after a failed check: RETRY_INTERVAL (FAST_RETRY_INTERVAL in fast
        mode), or longer while the client is backing off, so the next check
        isn't refused before it starts. CIRCUIT_THRESHOLD failures in a row
        pause the poller for CIRCUIT_COOL_OFF."""
        self._failures += 1
        r = self.rhythm()
        # not learned yet counts as fast: 5-minute uploads are assumed
        base = FAST_RETRY_INTERVAL if r is None or r.fast else RETRY_INTERVAL
        delay = max(base, math.ceil(self.mgr.retry_after()))
        if self._failures >= CIRCUIT_THRESHOLD:
            if not self._paused:
                log.warning(f"[TandemPoller] {self._failures} checks failed in a row; "
                            f"pausing for {CIRCUIT_COOL_OFF // 60} min")
            self._paused = True
            delay = max(delay, CIRCUIT_COOL_OFF)
        return delay

    def _ok_delay(self) -> int:
        """after a good check: the usual 5 minutes give or take, slowed by any
        rate limiting since sign-in"""
        self._failures = 0
        self._paused = False
        return next_check_delay() * self._rate_factor

    def _note_rate_limits(self) -> None:
        """each 429 the client saw since the last check slows every later check"""
        seen = getattr(self.mgr, "rate_limits", 0)
        if not isinstance(seen, int) or seen <= self._rate_limits_seen:
            return
        before = self._rate_factor
        for _ in range(seen - self._rate_limits_seen):
            self._rate_factor = min(RATE_LIMIT_MAX_FACTOR, self._rate_factor * RATE_LIMIT_FACTOR)
        self._rate_limits_seen = seen
        if self._rate_factor != before:
            log.warning(f"[TandemPoller] Rate limited; checks now every "
                        f"{CHECK_INTERVAL * self._rate_factor // 60} min until the next sign-in")

    @property
    def paused(self) -> bool:
        """too many failed checks in a row: waiting out CIRCUIT_COOL_OFF"""
        return self._paused

    def resume_if_paused(self) -> bool:
        """the window was brought back: a paused poller checks again now
        (still no sooner than MIN_CHECK_GAP after the last check)"""
        if not self._paused or self._wake is None:
            return False
        log.info("[TandemPoller] Resuming after a pause")
        self._failures = 0
        self._paused = False
        self._wake.set()
        return True

    def schedule(self) -> dict:
        """when tandem was last checked and will be next, for settings > updates"""
        def iso(t):
            return t.isoformat() if t else None
        return {
            "lastCheckAt": iso(self.last_check_at),
            "nextCheckAt": iso(self.next_check_at),
            "paused": self._paused,
            "rateLimitFactor": self._rate_factor,
            "stopped": not self._running,
        }

    def _note_meta(self, meta: dict) -> tuple[bool, Optional[str], Optional[str]]:
        """fold one metadata result into the upload rhythm. returns (is_new,
        lastUploadedAt, maxDateWithEvents)."""
        uploaded_raw = meta.get("lastUploadedAt")
        uploaded = _parse_utc(uploaded_raw)
        max_event_ts = meta.get("maxDateWithEvents")
        is_new = max_event_ts is not None and max_event_ts != self._last_seen_max

        # an upload with no new events leaves the schedule alone
        if is_new and uploaded and (self._last_upload is None or uploaded > self._last_upload):
            if self._last_upload is not None:
                before = self.rhythm()
                self._note_gap((uploaded - self._last_upload).total_seconds())
                after = self.rhythm()
                self._gaps_noted += 1
                switched = after is not None and (before is None or before.fast != after.fast)
                if switched or (after and self._gaps_noted % RHYTHM_LOG_EVERY == 0):
                    log.info(f"[TandemPoller] Upload rhythm {'now ' if switched else ''}"
                             f"{'fast' if after.fast else 'slow'}: {after.describe()}")
            self._last_upload = uploaded
        return is_new, uploaded_raw, max_event_ts

    def _first_delay(self) -> int:
        """seconds before the first check. when the provider has just fetched
        (connect plus cold start), that fetch counts as the first check rather
        than being repeated a second later; after a failed one, any backoff is
        waited out first."""
        meta = self.mgr.recent_metadata()
        state = self.mgr.cached_pump_state()
        uploaded = meta and (meta.get("lastUploadedAt") or meta.get("maxDateWithEvents"))
        if not (meta and state and state.get("lastUploadedAt") == uploaded):
            return math.ceil(self.mgr.retry_after())
        is_new, uploaded_raw, max_event_ts = self._note_meta(meta)
        self._last_max_event = max_event_ts  # that fetch pulled the events through here
        delay = self._ok_delay()
        self._log_check(is_new, max_event_ts, uploaded_raw, delay)
        if is_new:
            self._last_seen_max = max_event_ts
        return delay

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

    async def _sleep(self, delay: float) -> None:
        """sleep delay seconds, or until resume_if_paused, but never less
        than MIN_CHECK_GAP after the last check"""
        now = datetime.now(timezone.utc)
        if self.last_check_at is not None:
            floor = MIN_CHECK_GAP - (now - self.last_check_at).total_seconds()
            delay = max(delay, floor)
        delay = max(0.0, delay)
        self.next_check_at = now + timedelta(seconds=delay)
        if delay <= 0:
            return
        self._wake = asyncio.Event()
        try:
            await asyncio.wait_for(self._wake.wait(), delay)
            # woken early: keep the floor between checks
            if self.last_check_at is not None:
                gap = (datetime.now(timezone.utc) - self.last_check_at).total_seconds()
                if gap < MIN_CHECK_GAP:
                    await asyncio.sleep(MIN_CHECK_GAP - gap)
        except asyncio.TimeoutError:
            pass

    async def _poll_loop(self):
        delay = self._first_delay()
        if delay:
            await self._sleep(delay)
        while self._running:
            delay = await self._check()
            if self.mgr.auth_retry_at is None:
                log.warning("[TandemPoller] Stopped: Tandem needs you to sign in again")
                self._running = False
                self.next_check_at = None
            if not self._running:
                break
            await self._sleep(delay)

    async def _check(self) -> int:
        """one metadata check (plus an events pull when new data landed).
        returns seconds until the next check."""
        self.last_check_at = datetime.now(timezone.utc)
        try:
            meta = await asyncio.to_thread(self.mgr.fetch_metadata)
            self._note_rate_limits()
            if not meta:
                delay = self._retry_delay()
                self._log_check(False, None, next_check_s=delay)
                return delay

            is_new, uploaded_raw, max_event_ts = self._note_meta(meta)

            # also fetch while nothing is cached: if the pull at connect
            # failed, waiting for the next upload would leave the panel empty
            # until it lands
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
                delay = self._retry_delay()
            else:
                delay = self._ok_delay()
            self._log_check(is_new, max_event_ts, uploaded_raw, delay)
            if is_new:
                self._last_seen_max = max_event_ts
            return delay

        except Exception as e:
            log.warning(f"[TandemPoller] Check error: {e}")
            self._note_rate_limits()
            delay = self._retry_delay()
            self._log_check(False, None, next_check_s=delay)
            return delay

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
        gaps = []
        for d1, d2 in zip(detections, detections[1:]):
            t1, t2 = _parse_utc(d1), _parse_utc(d2)
            if not t1 or not t2:
                continue
            secs = (t2 - t1).total_seconds()
            if MIN_GAP <= secs < MAX_GAP:
                intervals.append(round(secs / 60, 1))
                gaps.append(secs)

        # the same window and statistics the poller schedules by
        r = learn_rhythm(gaps[-RHYTHM_SAMPLES:])
        typical = round(r.period / 60, 1) if r else None
        return {
            "total_checks": len(entries),
            "total_detections": len(detections),
            "check_schedule": f"every {CHECK_INTERVAL // 60} min +/- {CHECK_JITTER_MIN}-{CHECK_JITTER_MAX} s",
            "recent_upload_intervals": intervals[-20:],
            "avg_upload_interval": round(sum(intervals[-20:]) / len(intervals[-20:]), 1) if intervals else None,
            "typical_upload_interval": typical,
            "upload_rhythm": None if r is None else ("fast" if r.fast else "slow"),
            "recent_detections": detections[-20:],
        }


class DemoTandemPoller:
    """pushes a fresh simulated pump state about every 5 minutes, like real uploads."""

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
            wait = 270 + random.randint(0, 60)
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
            "check_schedule": f"every {CHECK_INTERVAL // 60} min +/- {CHECK_JITTER_MIN}-{CHECK_JITTER_MAX} s",
            "recent_upload_intervals": [],
            "avg_upload_interval": None,
            "typical_upload_interval": None,
            "upload_rhythm": None,
            "recent_detections": [],
            "demo": True,
        }
