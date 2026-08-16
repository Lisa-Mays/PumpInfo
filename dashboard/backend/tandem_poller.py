"""
tandem source poller. checks metadata every 5 min, pulls events if new.
logs every check to tandem_upload_log.jsonl.
"""

import asyncio
import json
import logging
import os
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Callable, Optional

log = logging.getLogger("pumpdash")

CHECK_INTERVAL = 5 * 60  # 5 minutes

# user-writable dir (same convention as server.py's log dir);
# __file__ would point into the PyInstaller onefile temp dir
DATA_DIR = Path(os.environ.get("APPDATA") or Path.home()) / "PumpDash"
PATTERN_LOG = DATA_DIR / "tandem_upload_log.jsonl"


class TandemPoller:
    def __init__(self, tandem_mgr, broadcast_fn: Optional[Callable] = None):
        self.mgr = tandem_mgr
        self.broadcast = broadcast_fn
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self._last_max_event: Optional[str] = None

        DATA_DIR.mkdir(parents=True, exist_ok=True)

        # Load last known max event from log
        if PATTERN_LOG.exists():
            try:
                with open(PATTERN_LOG, encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        entry = json.loads(line)
                        if entry.get("found_new_data"):
                            self._last_max_event = entry.get("max_event_timestamp")
            except Exception as e:
                log.warning(f"[TandemPoller] Could not recover upload log: {e}")

    def start(self):
        self._running = True
        self._task = asyncio.ensure_future(self._poll_loop())
        log.info(f"[TandemPoller] Started - checking every {CHECK_INTERVAL // 60} min")

    def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()

    def _log_check(self, found_new: bool, max_event_ts: Optional[str]):
        entry = {
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "found_new_data": found_new,
            "max_event_timestamp": max_event_ts,
            "previous_max_event": self._last_max_event,
        }
        try:
            with open(PATTERN_LOG, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry) + "\n")
        except Exception as e:
            log.warning(f"[TandemPoller] Log error: {e}")

    async def _poll_loop(self):
        loop = asyncio.get_event_loop()

        # Initial check right away
        await self._check(loop)

        while self._running:
            await asyncio.sleep(CHECK_INTERVAL)
            if not self._running:
                break
            await self._check(loop)

    async def _check(self, loop):
        try:
            meta = await loop.run_in_executor(None, self.mgr.fetch_metadata)
            if not meta:
                self._log_check(False, None)
                return

            max_event_ts = meta.get("maxDateWithEvents")
            is_new = max_event_ts != self._last_max_event and max_event_ts is not None

            self._log_check(is_new, max_event_ts)

            if is_new:
                log.info(f"[TandemPoller] New data - maxEvent: {max_event_ts}")
                self._last_max_event = max_event_ts

                # Pull full events
                now = datetime.now(timezone.utc)
                min_date = (now - timedelta(days=7)).strftime("%Y-%m-%d")
                max_date = (now + timedelta(days=1)).strftime("%Y-%m-%d")

                raw = await loop.run_in_executor(
                    None, lambda: self.mgr.fetch_pump_events(min_date, max_date)
                )
                if raw:
                    from event_decoder import decode_events
                    events = decode_events(raw)
                    pump_state = self.mgr.extract_pump_state(events)

                    if self.broadcast:
                        await self.broadcast({"type": "pump_update", "data": pump_state})

                    log.info(f"[TandemPoller] Decoded {len(events)} events")

        except Exception as e:
            log.warning(f"[TandemPoller] Check error: {e}")
            self._log_check(False, None)

    @staticmethod
    def get_pattern_summary() -> dict:
        """upload log stats."""
        if not PATTERN_LOG.exists():
            return {"total_checks": 0, "total_detections": 0}

        total_checks = 0
        detections = []
        with open(PATTERN_LOG, encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                total_checks += 1
                try:
                    entry = json.loads(line)
                    if entry.get("found_new_data"):
                        detections.append(entry["checked_at"])
                except json.JSONDecodeError:
                    continue

        # Calculate intervals
        intervals = []
        for i in range(1, len(detections)):
            t1 = datetime.fromisoformat(detections[i - 1].replace("Z", "+00:00") if "Z" in detections[i - 1] else detections[i - 1])
            t2 = datetime.fromisoformat(detections[i].replace("Z", "+00:00") if "Z" in detections[i] else detections[i])
            mins = (t2 - t1).total_seconds() / 60
            if 3 < mins < 240:
                intervals.append(round(mins, 1))

        return {
            "total_checks": total_checks,
            "total_detections": len(detections),
            "check_interval_minutes": CHECK_INTERVAL // 60,
            "recent_upload_intervals": intervals[-20:],
            "avg_upload_interval": round(sum(intervals) / len(intervals), 1) if intervals else None,
        }


class DemoTandemPoller:
    """demo version, simulates periodic pump updates."""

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
        import random
        from demo_data import generate_demo_pump_state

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
            "check_interval_minutes": 5,
            "demo": True,
        }