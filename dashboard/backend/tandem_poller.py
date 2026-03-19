"""
Self-adapting Tandem Source poller.

Phase 1 — LEARNING (first ~10 successful detections):
  Check every 15 min. Log every check. Build a pattern map.

Phase 2 — ADAPTIVE (once pattern is established):
  Sleep until predicted upload window opens, then check every 60s
  through the window. If we miss, fall back to 15-min checks until
  next window.

The pattern model tracks:
  - Average interval between uploads (e.g. ~60 min)
  - Jitter: how many minutes early/late uploads land (e.g. ±7 min)
  - The polling window = [avg - jitter - 2min buffer, avg + jitter + 2min buffer]

Example: if uploads arrive every 58-66 min (avg=62, jitter=4):
  - Window opens at last_upload + 54min (62 - 4 - 4 buffer)
  - Poll every 60s through the window
  - Window closes at last_upload + 70min (62 + 4 + 4 buffer)
  - If missed, fall back to 15-min checks

All checks are logged to tandem_upload_log.jsonl forever.
Pattern model is saved to tandem_pattern.json and reloaded on restart.
"""

import asyncio
import json
import math
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Callable, Optional

LEARNING_INTERVAL = 5 * 60        # 5 min during learning phase (catch uploads faster)
ADAPTIVE_POLL_INTERVAL = 60       # 1 min during active window
MIN_DETECTIONS_FOR_ADAPTIVE = 10  # need this many data points before switching
BUFFER_MINUTES = 4                # extra padding on each side of predicted window
FALLBACK_INTERVAL = 15 * 60       # if we miss the window, revert to this

DATA_DIR = Path(__file__).parent / "data"
PATTERN_LOG = DATA_DIR / "tandem_upload_log.jsonl"
PATTERN_MODEL = DATA_DIR / "tandem_pattern.json"


class PatternModel:
    """Statistical model of Tandem upload timing."""

    def __init__(self):
        self.intervals: list[float] = []  # minutes between consecutive uploads
        self.avg_interval: float = 0
        self.std_dev: float = 0
        self.min_interval: float = 0
        self.max_interval: float = 0
        self.jitter: float = 0            # max deviation from average
        self.window_start_offset: float = 0  # minutes after last upload to start polling
        self.window_end_offset: float = 0    # minutes after last upload to stop polling
        self.is_ready: bool = False
        self.detection_count: int = 0

    def update(self, intervals: list[float]):
        """Recalculate model from observed intervals."""
        self.intervals = intervals
        self.detection_count = len(intervals) + 1  # intervals = gaps between N+1 detections

        if len(intervals) < MIN_DETECTIONS_FOR_ADAPTIVE - 1:
            self.is_ready = False
            return

        self.avg_interval = sum(intervals) / len(intervals)
        self.min_interval = min(intervals)
        self.max_interval = max(intervals)

        # Standard deviation
        variance = sum((x - self.avg_interval) ** 2 for x in intervals) / len(intervals)
        self.std_dev = math.sqrt(variance)

        # Jitter = max observed deviation from mean
        self.jitter = max(abs(x - self.avg_interval) for x in intervals)

        # Polling window with buffer
        self.window_start_offset = max(0, self.avg_interval - self.jitter - BUFFER_MINUTES)
        self.window_end_offset = self.avg_interval + self.jitter + BUFFER_MINUTES

        self.is_ready = True

    def save(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        data = {
            "avg_interval": round(self.avg_interval, 2),
            "std_dev": round(self.std_dev, 2),
            "min_interval": round(self.min_interval, 2),
            "max_interval": round(self.max_interval, 2),
            "jitter": round(self.jitter, 2),
            "window_start_offset": round(self.window_start_offset, 2),
            "window_end_offset": round(self.window_end_offset, 2),
            "is_ready": self.is_ready,
            "detection_count": self.detection_count,
            "intervals": [round(x, 2) for x in self.intervals[-50:]],
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        PATTERN_MODEL.write_text(json.dumps(data, indent=2))

    def load(self) -> bool:
        if not PATTERN_MODEL.exists():
            return False
        try:
            data = json.loads(PATTERN_MODEL.read_text())
            self.intervals = data.get("intervals", [])
            self.avg_interval = data.get("avg_interval", 0)
            self.std_dev = data.get("std_dev", 0)
            self.min_interval = data.get("min_interval", 0)
            self.max_interval = data.get("max_interval", 0)
            self.jitter = data.get("jitter", 0)
            self.window_start_offset = data.get("window_start_offset", 0)
            self.window_end_offset = data.get("window_end_offset", 0)
            self.is_ready = data.get("is_ready", False)
            self.detection_count = data.get("detection_count", 0)
            return True
        except Exception:
            return False

    def to_dict(self) -> dict:
        return {
            "phase": "adaptive" if self.is_ready else "learning",
            "detection_count": self.detection_count,
            "detections_needed": max(0, MIN_DETECTIONS_FOR_ADAPTIVE - self.detection_count),
            "avg_interval_minutes": round(self.avg_interval, 1) if self.avg_interval else None,
            "std_dev_minutes": round(self.std_dev, 1) if self.std_dev else None,
            "jitter_minutes": round(self.jitter, 1) if self.jitter else None,
            "polling_window": {
                "start_offset_minutes": round(self.window_start_offset, 1),
                "end_offset_minutes": round(self.window_end_offset, 1),
                "window_duration_minutes": round(self.window_end_offset - self.window_start_offset, 1),
            } if self.is_ready else None,
            "recent_intervals": [round(x, 1) for x in self.intervals[-20:]],
        }


class TandemPoller:
    """Self-adapting Tandem Source poller with pattern learning."""

    def __init__(self, tandem_mgr, broadcast_fn: Optional[Callable] = None):
        self.mgr = tandem_mgr
        self.broadcast = broadcast_fn
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._last_max_event: Optional[str] = None
        self._last_detection_time: Optional[datetime] = None
        self._detection_timestamps: list[datetime] = []
        self.model = PatternModel()

        DATA_DIR.mkdir(parents=True, exist_ok=True)

        # Load saved model + detection history
        self.model.load()
        self._load_detection_history()

    def _load_detection_history(self):
        """Rebuild detection timestamps from the log file."""
        if not PATTERN_LOG.exists():
            return
        try:
            with open(PATTERN_LOG) as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    entry = json.loads(line)
                    if entry.get("found_new_data"):
                        ts = datetime.fromisoformat(entry["checked_at"].replace("Z", "+00:00"))
                        self._detection_timestamps.append(ts)
                        self._last_max_event = entry.get("max_event_timestamp")

            if self._detection_timestamps:
                self._last_detection_time = self._detection_timestamps[-1]
                # Rebuild intervals and update model
                intervals = self._calc_intervals()
                if intervals:
                    self.model.update(intervals)
                    self.model.save()

            print(f"[TandemPoller] Loaded {len(self._detection_timestamps)} historical detections")
            if self.model.is_ready:
                print(f"[TandemPoller] ADAPTIVE mode — avg {self.model.avg_interval:.0f}min "
                      f"(±{self.model.jitter:.0f}min), window: "
                      f"{self.model.window_start_offset:.0f}-{self.model.window_end_offset:.0f}min")
            else:
                remaining = max(0, MIN_DETECTIONS_FOR_ADAPTIVE - len(self._detection_timestamps))
                print(f"[TandemPoller] LEARNING mode — {remaining} more detections needed")
        except Exception as e:
            print(f"[TandemPoller] History load error: {e}")

    def _calc_intervals(self) -> list[float]:
        """Calculate intervals in minutes between consecutive detections."""
        intervals = []
        for i in range(1, len(self._detection_timestamps)):
            delta = (self._detection_timestamps[i] - self._detection_timestamps[i - 1]).total_seconds() / 60
            # Filter out unreasonable intervals (>4hr likely means app was off)
            if 5 < delta < 240:
                intervals.append(delta)
        return intervals

    def start(self):
        self._running = True
        self._task = asyncio.ensure_future(self._main_loop())
        phase = "ADAPTIVE" if self.model.is_ready else "LEARNING"
        print(f"[TandemPoller] Started in {phase} mode")

    def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()

    def _log_check(self, found_new: bool, max_event_ts: Optional[str], phase: str):
        entry = {
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "found_new_data": found_new,
            "max_event_timestamp": max_event_ts,
            "previous_max_event": self._last_max_event,
            "phase": phase,
            "model_ready": self.model.is_ready,
        }
        try:
            with open(PATTERN_LOG, "a") as f:
                f.write(json.dumps(entry) + "\n")
        except Exception as e:
            print(f"[TandemPoller] Log error: {e}")

    async def _check_for_new_data(self, loop) -> bool:
        """Check metadata endpoint. Returns True if new data found."""
        try:
            meta = await loop.run_in_executor(None, self.mgr.fetch_metadata)
            if not meta:
                self._log_check(False, None, "adaptive" if self.model.is_ready else "learning")
                return False

            max_event_ts = meta.get("maxDateWithEvents")
            is_new = max_event_ts != self._last_max_event and max_event_ts is not None
            phase = "adaptive" if self.model.is_ready else "learning"
            self._log_check(is_new, max_event_ts, phase)

            if is_new:
                now = datetime.now(timezone.utc)
                print(f"[TandemPoller] NEW DATA at {now.strftime('%H:%M:%S')} — maxEvent: {max_event_ts}")
                self._last_max_event = max_event_ts
                self._last_detection_time = now
                self._detection_timestamps.append(now)

                # Update model with new interval data
                intervals = self._calc_intervals()
                if intervals:
                    self.model.update(intervals)
                    self.model.save()
                    if self.model.is_ready:
                        print(f"[TandemPoller] Model updated — avg {self.model.avg_interval:.0f}min "
                              f"(±{self.model.jitter:.0f}min), window: "
                              f"{self.model.window_start_offset:.0f}-{self.model.window_end_offset:.0f}min")

                # Fetch full events
                await self._fetch_and_broadcast(loop)
                return True
            else:
                return False

        except Exception as e:
            print(f"[TandemPoller] Check error: {e}")
            self._log_check(False, None, "error")
            return False

    async def _fetch_and_broadcast(self, loop):
        """Fetch last 3 days of events, decode, broadcast."""
        now = datetime.now(timezone.utc)
        min_date = (now - timedelta(days=7)).strftime("%Y-%m-%d")
        max_date = (now + timedelta(days=1)).strftime("%Y-%m-%d")
        raw = await loop.run_in_executor(None, lambda: self.mgr.fetch_pump_events(min_date, max_date))
        if raw:
            from event_decoder import decode_events
            events = decode_events(raw)
            pump_state = self.mgr.extract_pump_state(events)
            if self.broadcast:
                await self.broadcast({"type": "pump_update", "data": pump_state})
            print(f"[TandemPoller] Decoded {len(events)} events")

    async def _main_loop(self):
        """Core loop: switches between learning and adaptive phases automatically."""
        loop = asyncio.get_event_loop()

        # Initial check
        await self._check_for_new_data(loop)

        while self._running:
            if self.model.is_ready and self._last_detection_time:
                await self._adaptive_cycle(loop)
            else:
                await self._learning_cycle(loop)

    async def _learning_cycle(self, loop):
        """Learning phase: check every 15 minutes."""
        await asyncio.sleep(LEARNING_INTERVAL)
        if not self._running:
            return
        found = await self._check_for_new_data(loop)

        # Check if we've graduated to adaptive
        if self.model.is_ready:
            print(f"[TandemPoller] === GRADUATED TO ADAPTIVE MODE ===")
            print(f"[TandemPoller] Upload pattern: every ~{self.model.avg_interval:.0f}min "
                  f"(range: {self.model.min_interval:.0f}-{self.model.max_interval:.0f}min)")
            print(f"[TandemPoller] Polling window: {self.model.window_start_offset:.0f}-"
                  f"{self.model.window_end_offset:.0f}min after last upload")

    async def _adaptive_cycle(self, loop):
        """Adaptive phase: sleep until window opens, then poll every 60s."""
        now = datetime.now(timezone.utc)
        since_last = (now - self._last_detection_time).total_seconds() / 60

        window_opens = self.model.window_start_offset
        window_closes = self.model.window_end_offset

        if since_last < window_opens:
            # Sleep until window opens
            sleep_seconds = (window_opens - since_last) * 60
            next_check = now + timedelta(seconds=sleep_seconds)
            print(f"[TandemPoller] Sleeping {sleep_seconds/60:.0f}min until window opens at "
                  f"{next_check.strftime('%H:%M:%S')}")
            await asyncio.sleep(sleep_seconds)
            if not self._running:
                return

        # We're in the window — poll every 60s
        window_start_time = datetime.now(timezone.utc)
        print(f"[TandemPoller] >>> Window OPEN — polling every {ADAPTIVE_POLL_INTERVAL}s")

        while self._running:
            found = await self._check_for_new_data(loop)
            if found:
                print(f"[TandemPoller] >>> Window hit! Caught upload.")
                return  # Back to main loop, which will compute next window

            # Check if we've exceeded the window
            elapsed_in_window = (datetime.now(timezone.utc) - window_start_time).total_seconds() / 60
            total_since_last = (datetime.now(timezone.utc) - self._last_detection_time).total_seconds() / 60

            if total_since_last > window_closes:
                print(f"[TandemPoller] >>> Window CLOSED — missed this cycle. "
                      f"Falling back to {FALLBACK_INTERVAL//60}min checks.")
                # Fall back to learning-style checks until we catch the next one
                await asyncio.sleep(FALLBACK_INTERVAL)
                if not self._running:
                    return
                found = await self._check_for_new_data(loop)
                if found:
                    return
                # If still no data, keep falling back
                continue

            await asyncio.sleep(ADAPTIVE_POLL_INTERVAL)

    @staticmethod
    def get_pattern_summary() -> dict:
        """Return current model state + log stats for the /tandem/patterns endpoint."""
        model = PatternModel()
        if model.load():
            result = model.to_dict()
        else:
            result = {"phase": "no_data", "detection_count": 0}

        # Add log stats
        if PATTERN_LOG.exists():
            total_checks = 0
            new_data_count = 0
            with open(PATTERN_LOG) as f:
                for line in f:
                    if not line.strip():
                        continue
                    total_checks += 1
                    try:
                        entry = json.loads(line)
                        if entry.get("found_new_data"):
                            new_data_count += 1
                    except json.JSONDecodeError:
                        continue
            result["total_checks"] = total_checks
            result["total_detections"] = new_data_count
            result["hit_rate"] = f"{(new_data_count/total_checks*100):.1f}%" if total_checks > 0 else "0%"
        else:
            result["total_checks"] = 0

        return result


class DemoTandemPoller:
    """Demo version — simulates periodic pump updates with realistic timing."""

    def __init__(self, broadcast_fn: Optional[Callable] = None):
        self.broadcast = broadcast_fn
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self.model = PatternModel()
        # Seed demo model
        self.model.avg_interval = 61.3
        self.model.jitter = 5.2
        self.model.window_start_offset = 52.1
        self.model.window_end_offset = 70.5
        self.model.is_ready = True
        self.model.detection_count = 24
        self.model.intervals = [58, 63, 60, 65, 57, 62, 59, 64, 61, 66, 58, 63, 60, 62]

    def start(self):
        self._running = True
        self._task = asyncio.ensure_future(self._poll_loop())
        print("[DemoTandemPoller] Started — simulating ~hourly pump updates")

    def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()

    async def _poll_loop(self):
        import random
        from demo_data import generate_demo_pump_state

        while self._running:
            # Simulate realistic interval: avg 61min ±5min
            wait = (56 + random.randint(0, 10)) * 60
            await asyncio.sleep(wait)
            if not self._running:
                break
            pump_state = generate_demo_pump_state()
            if self.broadcast:
                await self.broadcast({"type": "pump_update", "data": pump_state})
            print(f"[DemoTandemPoller] Pump update (next in ~{wait//60}min)")

    @staticmethod
    def get_pattern_summary() -> dict:
        return {
            "phase": "adaptive",
            "detection_count": 24,
            "detections_needed": 0,
            "avg_interval_minutes": 61.3,
            "std_dev_minutes": 2.8,
            "jitter_minutes": 5.2,
            "polling_window": {
                "start_offset_minutes": 52.1,
                "end_offset_minutes": 70.5,
                "window_duration_minutes": 18.4,
            },
            "recent_intervals": [58, 63, 60, 65, 57, 62, 59, 64, 61, 66, 58, 63, 60, 62],
            "total_checks": 312,
            "total_detections": 24,
            "hit_rate": "7.7%",
            "demo": True,
        }