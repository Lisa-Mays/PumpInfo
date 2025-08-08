# Data manager for parsing and handling pump/CGM data

import os
import json
import subprocess
import sys
import threading
from datetime import datetime, timedelta, timezone
from PySide6.QtCore import QTimer

from get_mobi_events import fetch_pump_events, fetch_last_upload

PARSED_PATH = "parsed_events.json"
RAW_BIN_PATH = "pump_data.bin"

class DiabetesDataManager:
    def __init__(self):
        self.max_event_timestamp = None
        self.last_bolus_amount = None
        self.last_bolus_time = None
        self.last_bolus_carbs = None
        self.last_bolus_type = None  # Track if it's automatic/override
        self.data_callbacks = []  # List of functions to call when data updates
        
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
        # Refresh pump data in background thread
        def worker():
            try:
                print("Refreshing pump data...")
                end_dt = datetime.now(timezone.utc).date()
                start_dt = end_dt - timedelta(days=7)
                min_date = start_dt.strftime("%Y-%m-%d")
                max_date = end_dt.strftime("%Y-%m-%d")

                # Fetch and parse new data
                ok = fetch_pump_events(min_date, max_date, RAW_BIN_PATH)
                if ok:
                    subprocess.run(
                        [sys.executable, "decode_mobi_events.py", RAW_BIN_PATH, PARSED_PATH],
                        check=False
                    )
                    
                    # Update metadata
                    data = fetch_last_upload()
                    if isinstance(data, dict):
                        self.max_event_timestamp = data.get("maxDateWithEvents")
                    
                    # Load updated bolus data
                    self.load_bolus_data()
                    self.notify_data_updated()
                    print("Data refresh complete")
                
            except Exception as e:
                print(f"Data refresh error: {e}")

        threading.Thread(target=worker, daemon=True).start()

    def auto_sync_last_days(self, days=7):
        # Auto-sync data on startup
        def worker():
            try:
                end_dt = datetime.now(timezone.utc).date()
                start_dt = end_dt - timedelta(days=days)
                min_date = start_dt.strftime("%Y-%m-%d")
                max_date = end_dt.strftime("%Y-%m-%d")

                # Check if we already have coverage
                if self.parsed_has_full_coverage(PARSED_PATH, start_dt, end_dt):
                    print(f"Parsed data already covers {min_date} .. {max_date}; skipping auto-fetch/parse.")
                    self.load_bolus_data()
                    self.notify_data_updated()
                    return

                print(f"Auto-fetching last {days} days: {min_date} .. {max_date}")
                ok = fetch_pump_events(min_date, max_date, RAW_BIN_PATH)
                if not ok:
                    print("Auto-fetch failed; leaving existing parsed data untouched.")
                    return

                print("Auto-parsing freshly downloaded binary events...")
                subprocess.run(
                    [sys.executable, "decode_mobi_events.py", RAW_BIN_PATH, PARSED_PATH],
                    check=False
                )

                # Update metadata and bolus data
                data = fetch_last_upload()
                if isinstance(data, dict):
                    self.max_event_timestamp = data.get("maxDateWithEvents")

                self.load_bolus_data()
                self.notify_data_updated()

            except Exception as e:
                print(f"Auto-sync error: {e}")

        threading.Thread(target=worker, daemon=True).start()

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
            sorted_events = sorted(events, key=lambda x: x.get("timestamp", ""), reverse=True)
            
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
                        # Accept both 0 (successful) and 3 (which appears to be another success status)
                        if completion_status in [0, 3]:
                            last_bolus = event
                            
                            # Determine bolus type based on event name and completion status
                            if event_name == "LID_BOLEX_COMPLETED":
                                # Check if this is a completed extended bolus vs canceled
                                if event.get("insulindelivered", 0) > 0:
                                    bolus_type = "extended"
                                else:
                                    # This was a canceled extended bolus, look for the regular bolus
                                    continue
                            
                            # Look for corresponding activation event and BG reading to determine context
                            bolus_id = event.get("bolusid")
                            if bolus_id is not None:
                                bg_reading_before = None
                                activation_event = None
                                
                                # Find the BG reading and activation for this bolus
                                for check_event in sorted_events:
                                    # Look for BG reading just before this bolus
                                    if (check_event.get("name") == "LID_BG_READING_TAKEN" and 
                                        check_event.get("timestamp", "") <= event.get("timestamp", "")):
                                        # Check if this BG reading is recent (within 5 minutes)
                                        try:
                                            bg_time = datetime.fromisoformat(check_event["timestamp"].replace("Z", "+00:00"))
                                            bolus_time = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))
                                            if (bolus_time - bg_time).total_seconds() <= 300:  # 5 minutes
                                                bg_reading_before = check_event
                                        except:
                                            pass
                                    
                                    # Find activation event
                                    if (check_event.get("name") in ["LID_BOLUS_ACTIVATED", "LID_BOLEX_ACTIVATED"] and 
                                        check_event.get("bolusid") == bolus_id):
                                        activation_event = check_event
                                
                                # Determine if this might be an automatic correction
                                if bg_reading_before and activation_event:
                                    bg_value = bg_reading_before.get("BG", 0)
                                    target_bg = bg_reading_before.get("targetbg", 120)
                                    
                                    # If BG is significantly above target and there are no carbs, 
                                    # this might be a correction bolus
                                    if bg_value > target_bg + 50:  # Significantly high BG
                                        # Check if there are carbs at the same timestamp
                                        has_carbs = any(
                                            e.get("name") == "LID_CARBS_ENTERED" and 
                                            e.get("timestamp") == event.get("timestamp")
                                            for e in sorted_events
                                        )
                                        if not has_carbs:
                                            bolus_type = "correction"

            # Look for carb entries with the same timestamp as the bolus (only for manual boluses)
            if last_bolus is not None and bolus_type == "manual":
                bolus_timestamp = last_bolus.get("timestamp", "")
                
                # Look for carbs with the exact same timestamp
                for event in sorted_events:
                    if (event.get("name") == "LID_CARBS_ENTERED" and 
                        event.get("timestamp") == bolus_timestamp):
                        last_carbs = event
                        break

            # Update the instance data
            if last_bolus:
                self.last_bolus_amount = last_bolus.get("insulindelivered", 0)
                self.last_bolus_type = bolus_type
                
                timestamp = last_bolus.get("timestamp", "")
                try:
                    dt = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                    local_dt = dt.astimezone()
                    self.last_bolus_time = local_dt.strftime("%I:%M %p")
                except Exception as e:
                    print(f"Error parsing bolus timestamp: {e}")
                    self.last_bolus_time = "Unknown"
                
                # Only set carbs for manual boluses
                if last_carbs and bolus_type == "manual":
                    self.last_bolus_carbs = last_carbs.get("carbs", 0)
                else:
                    self.last_bolus_carbs = None
                    
                print(f"Loaded bolus data: {self.last_bolus_amount}U at {self.last_bolus_time} ({bolus_type})")
                if self.last_bolus_carbs:
                    print(f"Associated carbs: {self.last_bolus_carbs}g")
            else:
                print("No recent bolus found")
                self._reset_bolus_data()

        except Exception as e:
            print(f"Error loading bolus data: {e}")
            self._reset_bolus_data()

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
                return dt.astimezone().date()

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
            bolus_text = f"Last Bolus: {self.last_bolus_amount:.2f}U @ {self.last_bolus_time}"
            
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

    def format_local_timestamp(self, ts):
        # Format timestamp for display
        try:
            dt = datetime.fromisoformat(ts)
            return dt.strftime("%m-%d-%Y %I:%M %p")
        except Exception:
            return ts or "Unavailable"