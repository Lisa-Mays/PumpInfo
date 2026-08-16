# Data manager for parsing and handling pump/CGM data
import os
import json
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone

from get_mobi_events import fetch_pump_events, fetch_last_upload

PARSED_PATH = "parsed_events.json"
RAW_BIN_PATH = "pump_data.bin"
DECODE_SCRIPT = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "decode_mobi_events.py"
)


class DiabetesDataManager:
    def __init__(self):
        self.max_event_timestamp = None
        self.last_bolus_amount = None
        self.last_bolus_time = None
        self.last_bolus_carbs = None
        self.last_bolus_type = None  # Track if it's automatic/override
        self.last_charge_time = None
        self.battery_percent = None
        self.data_callbacks = []  # List of functions to call when data updates
        self._refresh_lock = threading.Lock()

    def track_pump_upload(self, max_event_timestamp):
        # Track pump upload patterns in app state
        if not max_event_timestamp:
            return

        state = self.load_app_state()
        current_time = datetime.now(timezone.utc).isoformat()

        # Create new upload entry
        upload_entry = {
            "check_timestamp": current_time,
            "max_event_timestamp": max_event_timestamp,
            "pump_delay_minutes": None,
        }

        # Calculate delay if possible
        try:
            check_time = datetime.fromisoformat(current_time.replace("Z", "+00:00"))
            event_time = datetime.fromisoformat(
                max_event_timestamp.replace("Z", "+00:00")
            )
            delay_seconds = (check_time - event_time).total_seconds()
            upload_entry["pump_delay_minutes"] = round(delay_seconds / 60, 1)
        except Exception:
            pass  # Delay calculation failed, leave as None

        # Add to recent uploads list
        recent_uploads = state.get("upload_tracking", {}).get("recent_uploads", [])

        # Only add if this is actually new data (different max_event_timestamp)
        if (
            not recent_uploads
            or recent_uploads[0].get("max_event_timestamp") != max_event_timestamp
        ):
            recent_uploads.insert(0, upload_entry)  # Add to front

            # Keep only last 48 entries
            if len(recent_uploads) > 48:
                recent_uploads = recent_uploads[:48]

            state.setdefault("upload_tracking", {})["recent_uploads"] = recent_uploads
            self.save_app_state(state)

            print(f"Tracked pump upload: latest event at {max_event_timestamp}")
            if upload_entry["pump_delay_minutes"] is not None:
                print(
                    f"  Upload delay: {upload_entry['pump_delay_minutes']:.1f} minutes"
                )

    def get_upload_patterns(self):
        # Get upload pattern analysis
        state = self.load_app_state()
        uploads = state.get("upload_tracking", {}).get("recent_uploads", [])

        if len(uploads) < 2:
            return {"status": "insufficient_data", "upload_count": len(uploads)}

        # Calculate time intervals between uploads
        intervals = []
        delays = []

        for i in range(len(uploads) - 1):
            try:
                current = datetime.fromisoformat(
                    uploads[i]["check_timestamp"].replace("Z", "+00:00")
                )
                previous = datetime.fromisoformat(
                    uploads[i + 1]["check_timestamp"].replace("Z", "+00:00")
                )
                interval_minutes = (current - previous).total_seconds() / 60
                intervals.append(interval_minutes)

                # Collect delay data
                if uploads[i]["pump_delay_minutes"] is not None:
                    delays.append(uploads[i]["pump_delay_minutes"])
            except Exception:
                continue

        # Calculate statistics
        analysis = {
            "status": "analyzed",
            "upload_count": len(uploads),
            "interval_stats": {},
            "delay_stats": {},
        }

        if intervals:
            analysis["interval_stats"] = {
                "average_minutes": round(sum(intervals) / len(intervals), 1),
                "min_minutes": round(min(intervals), 1),
                "max_minutes": round(max(intervals), 1),
            }

        if delays:
            analysis["delay_stats"] = {
                "average_delay_minutes": round(sum(delays) / len(delays), 1),
                "min_delay_minutes": round(min(delays), 1),
                "max_delay_minutes": round(max(delays), 1),
            }

        return analysis

    def add_data_callback(self, callback):
        # Add a callback function to be called when data is updated
        self.data_callbacks.append(callback)

    def notify_data_updated(self):
        # Call all registered callbacks when data is updated
        for callback in self.data_callbacks:
            try:
                callback()
            except Exception as e:
                print(f"Error in data callback: {e}")

    def load_metadata_async(self):
        # Load pump metadata in background thread
        def worker():
            data = fetch_last_upload()
            if isinstance(data, dict):
                self.max_event_timestamp = data.get("maxDateWithEvents")
            self.notify_data_updated()

        threading.Thread(target=worker, daemon=True).start()

    def refresh_data_async(self):
        # Refresh pump data in background thread (smart refresh)
        def worker():
            if not self._refresh_lock.acquire(blocking=False):
                return
            try:
                print("Refreshing pump data...")
                now_utc = datetime.now(timezone.utc)

                # Check what data we already have
                last_entry_time = self.get_last_entry_timestamp(PARSED_PATH)

                if last_entry_time:
                    # Pump timestamps are local time; compare naive values to local now
                    if last_entry_time.tzinfo is None:
                        now_cmp = datetime.now()
                    else:
                        now_cmp = now_utc

                    time_since_last = (
                        now_cmp - last_entry_time
                    ).total_seconds() / 60  # minutes

                    print(f"Time since last entry: {time_since_last:.1f} minutes")

                    # If data is recent (< 30 minutes), skip refresh
                    if time_since_last <= 30:
                        print("Data is current, skipping refresh")
                        return

                    # Otherwise, pull yesterday, today, and tomorrow data and merge
                    today = now_utc.date()
                    yesterday = today - timedelta(days=1)
                    tomorrow = today + timedelta(days=1)
                    start_date = yesterday.strftime("%Y-%m-%d")
                    end_date = tomorrow.strftime("%Y-%m-%d")

                    print(f"Pulling 3-day window: {start_date} to {end_date}")
                    ok = fetch_pump_events(start_date, end_date, RAW_BIN_PATH)

                    if ok:
                        # Check if the downloaded data is actually new
                        current_file_size = (
                            os.path.getsize(RAW_BIN_PATH)
                            if os.path.exists(RAW_BIN_PATH)
                            else 0
                        )
                        state = self.load_app_state()
                        last_download_size = state.get("download_tracking", {}).get(
                            "last_refresh_size", 0
                        )

                        # If file sizes are identical, likely no new data
                        if (
                            current_file_size == last_download_size
                            and current_file_size > 0
                        ):
                            print(
                                f"Downloaded file size ({current_file_size} bytes) matches previous download - no new data, skipping merge"
                            )
                            return

                        print(
                            f"New data detected (size: {current_file_size} bytes, previous: {last_download_size} bytes)"
                        )
                        # Record the new download size so the dedup check works
                        state.setdefault("download_tracking", {})[
                            "last_refresh_size"
                        ] = current_file_size
                        self.save_app_state(state)
                        # Parse and merge with existing data
                        temp_path = "temp_refresh_events.json"
                        result = subprocess.run(
                            [
                                sys.executable,
                                DECODE_SCRIPT,
                                RAW_BIN_PATH,
                                temp_path,
                            ],
                            check=False,
                        )
                        if result.returncode != 0:
                            print("Event decoding failed, skipping merge")
                            return

                        # Merge today's data with existing data
                        if self.merge_event_data(PARSED_PATH, temp_path):
                            print("Successfully merged refreshed data")
                            if os.path.exists(temp_path):
                                os.remove(temp_path)
                        else:
                            print("Merge failed during refresh")
                            if os.path.exists(temp_path):
                                os.remove(temp_path)
                            return
                    else:
                        print("Failed to fetch today's data during refresh")
                        return
                else:
                    # No existing data, do a full 7-day download
                    print("No existing data found, doing full refresh")
                    end_dt = now_utc.date()
                    start_dt = end_dt - timedelta(days=7)
                    min_date = start_dt.strftime("%Y-%m-%d")
                    max_date = end_dt.strftime("%Y-%m-%d")

                    ok = fetch_pump_events(min_date, max_date, RAW_BIN_PATH)
                    if not ok:
                        print("Full refresh failed")
                        return

                    result = subprocess.run(
                        [
                            sys.executable,
                            DECODE_SCRIPT,
                            RAW_BIN_PATH,
                            PARSED_PATH,
                        ],
                        check=False,
                    )
                    if result.returncode != 0:
                        print("Event decoding failed, skipping this refresh")
                        return

                # Update metadata and bolus data
                data = fetch_last_upload()
                if isinstance(data, dict):
                    self.max_event_timestamp = data.get("maxDateWithEvents")
                    # Track this upload for pattern analysis
                    self.track_pump_upload(self.max_event_timestamp)

                # Load updated bolus data
                self.load_bolus_data()
                self.notify_data_updated()
                print("Data refresh complete")

            except Exception as e:
                print(f"Data refresh error: {e}")
            finally:
                self._refresh_lock.release()

        threading.Thread(target=worker, daemon=True).start()

    def auto_sync_last_days(self, days=7):
        # Auto-sync data on startup with smart refresh
        def worker():
            if not self._refresh_lock.acquire(blocking=False):
                return
            try:
                now_utc = datetime.now(timezone.utc)
                end_dt = now_utc.date()
                start_dt = end_dt - timedelta(days=days)

                # Check what data we already have
                last_entry_time = self.get_last_entry_timestamp(PARSED_PATH)

                if last_entry_time:
                    # Pump timestamps are local time; compare naive values to local now
                    if last_entry_time.tzinfo is None:
                        now_cmp = datetime.now()
                    else:
                        now_cmp = now_utc

                    time_since_last = (
                        now_cmp - last_entry_time
                    ).total_seconds() / 60  # minutes

                    print(
                        f"Last entry: {last_entry_time.strftime('%Y-%m-%d %H:%M:%S')}"
                    )
                    print(f"Time since last entry: {time_since_last:.1f} minutes")

                    # If last entry is very recent (within 5 minutes), check if we have good coverage
                    if time_since_last <= 5:
                        if self.parsed_has_full_coverage(PARSED_PATH, start_dt, end_dt):
                            print(
                                f"Data is current ({time_since_last:.1f}m old) and covers last {days} days; skipping fetch."
                            )
                            self.load_bolus_data()
                            self.notify_data_updated()
                            return

                    # If last entry is older than 5 minutes, pull today's data
                    if time_since_last > 5:
                        print(
                            f"Data is stale ({time_since_last:.1f}m old), fetching today's data..."
                        )
                        today_str = end_dt.strftime("%Y-%m-%d")
                        ok = fetch_pump_events(today_str, today_str, RAW_BIN_PATH)

                        if ok:
                            # Parse and merge with existing data
                            temp_path = "temp_today_events.json"
                            result = subprocess.run(
                                [
                                    sys.executable,
                                    DECODE_SCRIPT,
                                    RAW_BIN_PATH,
                                    temp_path,
                                ],
                                check=False,
                            )
                            if result.returncode != 0:
                                print("Event decoding failed, skipping merge")
                                return

                            # Merge today's data with existing data
                            if self.merge_event_data(PARSED_PATH, temp_path):
                                print(
                                    "Successfully merged today's data with existing events"
                                )
                                if os.path.exists(temp_path):
                                    os.remove(temp_path)
                            else:
                                # If merge fails, fall back to full sync
                                print("Merge failed, performing full sync...")
                                self.full_sync(start_dt, end_dt)
                                return
                        else:
                            print("Failed to fetch today's data, using existing data")

                        # Update metadata and bolus data
                        data = fetch_last_upload()
                        if isinstance(data, dict):
                            self.max_event_timestamp = data.get("maxDateWithEvents")

                        self.load_bolus_data()
                        self.notify_data_updated()
                        return

                # No existing data or data doesn't have good coverage - do full sync
                print(f"Performing full sync for last {days} days...")
                self.full_sync(start_dt, end_dt)

            except Exception as e:
                print(f"Auto-sync error: {e}")
                # Fall back to full sync on error
                try:
                    end_dt = datetime.now(timezone.utc).date()
                    start_dt = end_dt - timedelta(days=days)
                    self.full_sync(start_dt, end_dt)
                except Exception:
                    pass
            finally:
                self._refresh_lock.release()

        threading.Thread(target=worker, daemon=True).start()

    def full_sync(self, start_dt, end_dt):
        # Perform a full sync for the specified date range
        min_date = start_dt.strftime("%Y-%m-%d")
        max_date = end_dt.strftime("%Y-%m-%d")

        print(f"Full sync: {min_date} to {max_date}")
        ok = fetch_pump_events(min_date, max_date, RAW_BIN_PATH)
        if not ok:
            print("Full sync failed")
            return

        print("Parsing downloaded events...")
        result = subprocess.run(
            [sys.executable, DECODE_SCRIPT, RAW_BIN_PATH, PARSED_PATH],
            check=False,
        )
        if result.returncode != 0:
            print("Event decoding failed, skipping this sync")
            return

        # Update metadata and bolus data
        data = fetch_last_upload()
        if isinstance(data, dict):
            self.max_event_timestamp = data.get("maxDateWithEvents")
            # Track this upload for pattern analysis
            self.track_pump_upload(self.max_event_timestamp)

        self.load_bolus_data()
        self.notify_data_updated()

    def get_last_entry_timestamp(self, path):
        # Get the timestamp of the most recent entry in the parsed events file
        try:
            if not os.path.isfile(path):
                return None

            with open(path, "r", encoding="utf-8") as f:
                events = json.load(f)

            if not isinstance(events, list) or not events:
                return None

            # Find the most recent timestamp
            latest_timestamp = None
            for event in events:
                ts_str = event.get("timestamp")
                if not ts_str:
                    continue
                try:
                    ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                    if latest_timestamp is None or ts > latest_timestamp:
                        latest_timestamp = ts
                except Exception:
                    continue

            return latest_timestamp

        except Exception as e:
            print(f"Error getting last entry timestamp: {e}")
            return None

    def merge_event_data(self, existing_path, new_path):
        # Merge new event data with existing data, removing duplicates
        try:
            existing_events = []
            new_events = []

            # Load existing events
            if os.path.isfile(existing_path):
                with open(existing_path, "r", encoding="utf-8") as f:
                    existing_data = json.load(f)
                    if isinstance(existing_data, list):
                        existing_events = existing_data

            # Load new events
            if os.path.isfile(new_path):
                with open(new_path, "r", encoding="utf-8") as f:
                    new_data = json.load(f)
                    if isinstance(new_data, list):
                        new_events = new_data

            if not new_events:
                print("No new events to merge")
                return True

            # Create a set of existing event identifiers for deduplication
            existing_ids = set()
            for event in existing_events:
                # Use timestamp + event_id + seqNum as unique identifier
                event_id = (
                    event.get("timestamp", ""),
                    event.get("event_id", ""),
                    event.get("seqNum", ""),
                )
                existing_ids.add(event_id)

            # Add new events that aren't duplicates
            added_count = 0
            for event in new_events:
                event_id = (
                    event.get("timestamp", ""),
                    event.get("event_id", ""),
                    event.get("seqNum", ""),
                )
                if event_id not in existing_ids:
                    existing_events.append(event)
                    added_count += 1

            # Sort by timestamp
            existing_events.sort(key=lambda x: x.get("timestamp", ""))

            # Write back to existing file
            with open(existing_path, "w", encoding="utf-8") as f:
                json.dump(existing_events, f, indent=2)

            print(f"Merged {added_count} new events into existing data")
            return True

        except Exception as e:
            print(f"Error merging event data: {e}")
            return False

    def load_bolus_data(self):
        # Load the most recent bolus data from parsed events
        try:
            if not os.path.exists(PARSED_PATH):
                print("No parsed events file found")
                self._reset_bolus_data()
                return

            with open(PARSED_PATH, "r", encoding="utf-8") as f:
                events = json.load(f)

            if not isinstance(events, list):
                print("Invalid events data format")
                self._reset_bolus_data()
                return

            # Sort events by timestamp (most recent first)
            sorted_events = sorted(
                events, key=lambda x: x.get("timestamp", ""), reverse=True
            )

            # --- Battery percent extraction ---
            battery_event = next(
                (e for e in sorted_events if "batteryPercentAppRounded" in e), None
            )
            if battery_event:
                self.battery_percent = battery_event.get("batteryPercentAppRounded")
            else:
                self.battery_percent = None

            # Find the most recent completed bolus
            last_bolus = None
            last_carbs = None
            bolus_type = "manual"  # Default assumption

            for event in sorted_events:
                event_name = event.get("name", "")

                # Look for completed bolus events
                if event_name in ["LID_BOLUS_COMPLETED", "LID_BOLEX_COMPLETED"]:
                    if last_bolus is None:  # This is the most recent bolus
                        completion_status = event.get("completionstatus", 0)
                        # Accept completion status 3 (normal) and 0 (potentially overridden)
                        if completion_status in [0, 3]:
                            last_bolus = event

                            # Determine bolus type based on completion status and delivery
                            if event_name == "LID_BOLEX_COMPLETED":
                                # Check if this is a completed extended bolus vs canceled
                                if event.get("insulindelivered", 0) > 0:
                                    bolus_type = "extended"
                                else:
                                    # This was a canceled extended bolus, look for the regular bolus
                                    continue

                            # Check for override indicators
                            insulin_delivered = event.get("insulindelivered", 0)
                            insulin_requested = event.get("insulinrequested", 0)

                            # Override detection: completion status 0 OR significant delivery vs request mismatch
                            if completion_status == 0:
                                bolus_type = "override"
                            elif (
                                insulin_requested > 0
                                and abs(insulin_delivered - insulin_requested) > 0.1
                            ):
                                # Significant difference between requested and delivered
                                bolus_type = "override"
                            # Look for corresponding activation event and BG reading for additional context
                            bolus_id = event.get("bolusid")
                            if bolus_id is not None and bolus_type == "manual":
                                bg_reading_before = None
                                activation_event = None

                                # Find the BG reading and activation for this bolus
                                for check_event in sorted_events:
                                    # Look for BG reading just before this bolus
                                    if check_event.get(
                                        "name"
                                    ) == "LID_BG_READING_TAKEN" and check_event.get(
                                        "timestamp", ""
                                    ) <= event.get(
                                        "timestamp", ""
                                    ):
                                        # Check if this BG reading is recent (within 5 minutes)
                                        try:
                                            bg_time = datetime.fromisoformat(
                                                check_event["timestamp"].replace(
                                                    "Z", "+00:00"
                                                )
                                            )
                                            bolus_time = datetime.fromisoformat(
                                                event["timestamp"].replace(
                                                    "Z", "+00:00"
                                                )
                                            )
                                            if (
                                                bolus_time - bg_time
                                            ).total_seconds() <= 300:  # 5 minutes
                                                bg_reading_before = check_event
                                        except Exception:
                                            pass

                                    # Find activation event
                                    if (
                                        check_event.get("name")
                                        in [
                                            "LID_BOLUS_ACTIVATED",
                                            "LID_BOLEX_ACTIVATED",
                                        ]
                                        and check_event.get("bolusid") == bolus_id
                                    ):
                                        activation_event = check_event

                                # Determine if this might be an automatic correction or override
                                if bg_reading_before and activation_event:
                                    bg_value = bg_reading_before.get("BG", 0)
                                    target_bg = bg_reading_before.get("targetbg", 120)
                                    selected_iob = activation_event.get(
                                        "selectediob", 1
                                    )

                                    # Check for override: selectediob = 0 typically indicates override
                                    if selected_iob == 0:
                                        bolus_type = "override"
                                    # If BG is significantly above target and there are no carbs,
                                    # this might be a correction bolus
                                    elif (
                                        bg_value > target_bg + 50
                                    ):  # Significantly high BG
                                        # Check if there are carbs at the same timestamp
                                        has_carbs = any(
                                            e.get("name") == "LID_CARBS_ENTERED"
                                            and abs(
                                                (
                                                    datetime.fromisoformat(
                                                        e.get("timestamp", "").replace(
                                                            "Z", "+00:00"
                                                        )
                                                    )
                                                    - datetime.fromisoformat(
                                                        event.get(
                                                            "timestamp", ""
                                                        ).replace("Z", "+00:00")
                                                    )
                                                ).total_seconds()
                                            )
                                            <= 300
                                            for e in sorted_events
                                            if e.get("timestamp")
                                        )
                                        if not has_carbs:
                                            bolus_type = "correction"

            # Look for carb entries with the same bolus ID or matching timestamps
            if last_bolus is not None and bolus_type == "manual":
                bolus_id = last_bolus.get("bolusid")
                bolus_timestamp = last_bolus.get("timestamp", "")

                # First try: Look for carbs with the exact same timestamp as the bolus
                for event in sorted_events:
                    if (
                        event.get("name") == "LID_CARBS_ENTERED"
                        and event.get("timestamp") == bolus_timestamp
                    ):
                        last_carbs = event
                        break

                # Second try: Look for carbs entered near the bolus activation time (not completion)
                if last_carbs is None and bolus_id is not None:
                    # Find the activation time for this bolus
                    activation_timestamp = None
                    for event in sorted_events:
                        if (
                            event.get("name")
                            in ["LID_BOLUS_ACTIVATED", "LID_BOLEX_ACTIVATED"]
                            and event.get("bolusid") == bolus_id
                        ):
                            activation_timestamp = event.get("timestamp")
                            break

                    # Look for carbs with the same timestamp as activation
                    if activation_timestamp:
                        for event in sorted_events:
                            if (
                                event.get("name") == "LID_CARBS_ENTERED"
                                and event.get("timestamp") == activation_timestamp
                            ):
                                last_carbs = event
                                break

                    # Third try: Look for carbs within a few minutes before activation
                    if last_carbs is None and activation_timestamp:
                        try:
                            activation_time = datetime.fromisoformat(
                                activation_timestamp.replace("Z", "+00:00")
                            )
                            for event in sorted_events:
                                if event.get("name") == "LID_CARBS_ENTERED":
                                    try:
                                        carb_time = datetime.fromisoformat(
                                            event["timestamp"].replace("Z", "+00:00")
                                        )
                                        time_diff = (
                                            activation_time - carb_time
                                        ).total_seconds()
                                        # Carbs entered up to 2 minutes before bolus activation
                                        if (
                                            0 <= time_diff <= 120
                                        ):  # 0 to 2 minutes before
                                            last_carbs = event
                                            break
                                    except Exception:
                                        continue
                        except Exception:
                            pass

            # Update the instance data
            if last_bolus:
                self.last_bolus_amount = last_bolus.get("insulindelivered", 0)
                self.last_bolus_type = bolus_type

                timestamp = last_bolus.get("timestamp", "")
                try:
                    dt = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                    self.last_bolus_time = dt.strftime("%I:%M %p")
                except Exception as e:
                    print(f"Error parsing bolus timestamp: {e}")
                    self.last_bolus_time = "Unknown"

                # Only set carbs for manual boluses
                if last_carbs and bolus_type == "manual":
                    self.last_bolus_carbs = last_carbs.get("carbs", 0)
                else:
                    self.last_bolus_carbs = None

                print(
                    f"Loaded bolus data: {self.last_bolus_amount}U at {self.last_bolus_time} ({bolus_type})"
                )
                if self.last_bolus_carbs:
                    print(f"Associated carbs: {self.last_bolus_carbs}g")
            else:
                print("No recent bolus found")
                self._reset_bolus_data()

        except Exception as e:
            print(f"Error loading bolus data: {e}")
            self._reset_bolus_data()

    def load_charge_data(self):
        # Load the most recent charging session data from parsed events
        try:
            if not os.path.exists(PARSED_PATH):
                print("No parsed events file found for charge data")
                self.last_charge_time = None
                return

            with open(PARSED_PATH, "r", encoding="utf-8") as f:
                events = json.load(f)

            if not isinstance(events, list):
                print("Invalid events data format for charge data")
                self.last_charge_time = None
                return

            # Sort events by timestamp (most recent first)
            sorted_events = sorted(
                events, key=lambda x: x.get("timestamp", ""), reverse=True
            )

            # Find the most recent USB disconnect (end of charging session)
            last_disconnect = None

            for event in sorted_events:
                event_name = event.get("name", "")

                if event_name == "LID_USB_DISCONNECTED":
                    last_disconnect = event
                    break

            # Update the charge time
            if last_disconnect:
                timestamp = last_disconnect.get("timestamp", "")
                try:
                    dt = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                    self.last_charge_time = dt
                    print(
                        f"Loaded charge data: Last charged {self.last_charge_time.strftime('%Y-%m-%d %I:%M %p')}"
                    )
                except Exception as e:
                    print(f"Error parsing charge timestamp: {e}")
                    self.last_charge_time = None
            else:
                print("No recent charging sessions found in data")
                self.last_charge_time = None

        except Exception as e:
            print(f"Error loading charge data: {e}")
            self.last_charge_time = None

    def _reset_bolus_data(self):
        # Reset bolus data to None values
        self.last_bolus_amount = None
        self.last_bolus_time = None
        self.last_bolus_carbs = None
        self.last_bolus_type = None

    def parsed_has_full_coverage(self, path, start_dt, end_dt):
        # Check if parsed data covers the specified date range
        try:
            if not os.path.isfile(path):
                return False

            with open(path, "r", encoding="utf-8") as f:
                events = json.load(f)
            if not isinstance(events, list) or not events:
                return False

            def to_local_date(ts_str):
                dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                return dt.date()

            dates = []
            for ev in events:
                ts = ev.get("timestamp")
                if not ts:
                    continue
                try:
                    dates.append(to_local_date(ts))
                except Exception:
                    continue

            if not dates:
                return False

            parsed_min = min(dates)
            parsed_max = max(dates)

            return parsed_min <= start_dt and parsed_max >= end_dt

        except Exception:
            return False

    def get_bolus_display_text(self):
        # Get formatted text for bolus display
        if self.last_bolus_amount is not None and self.last_bolus_time is not None:
            bolus_text = (
                f"Last Bolus: {self.last_bolus_amount:.2f}U @ {self.last_bolus_time}"
            )

            # Only show carbs for manual boluses that have carbs
            if self.last_bolus_carbs is not None and self.last_bolus_type == "manual":
                carb_text = f"Carbs: {self.last_bolus_carbs:.0f}g"
            else:
                # For automatic/correction boluses or manual without carbs
                if self.last_bolus_type == "extended":
                    carb_text = "Extended"
                elif self.last_bolus_type == "manual":
                    carb_text = "No carbs"
                else:
                    carb_text = "Auto/Correction"

            return bolus_text, carb_text
        else:
            return "Last Bolus: Loading...", "Carbs: --"

    def load_app_state(self):
        # Load app state from a JSON file
        state_path = "app_state.json"
        if os.path.exists(state_path):
            try:
                with open(state_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                print(f"Error loading app state: {e}")
        # Default state if file doesn't exist
        return {
            "upload_tracking": {"recent_uploads": []},
            "download_tracking": {"last_refresh_size": 0},
        }

    def save_app_state(self, state):
        # Save app state to a JSON file
        state_path = "app_state.json"
        try:
            with open(state_path, "w", encoding="utf-8") as f:
                json.dump(state, f, indent=2)
        except Exception as e:
            print(f"Error saving app state: {e}")

    def format_local_timestamp(self, ts):
        # Format timestamp for display
        try:
            dt = datetime.fromisoformat(ts)
            return dt.strftime("%m-%d-%Y %I:%M %p")
        except Exception:
            return ts or "Unavailable"
