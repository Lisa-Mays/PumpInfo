import tkinter as tk
import json
from datetime import datetime

EVENT_FILE = "parsed_events.json"

def format_12_hour(ts_str):
    # Convert timestamp string to MM-DD-YYYY 12-hour format
    try:
        dt = datetime.fromisoformat(ts_str)
        return dt.strftime("%m-%d-%Y %I:%M%p").lstrip("0").lower()
    except Exception:
        return "Invalid timestamp"

def find_latest_cartridge_fill(events):
    latest = None
    for event in events:
        if event.get("name") == "LID_CARTRIDGE_FILLED":
            if not latest or event.get("timestamp") > latest.get("timestamp"):
                latest = event
    return latest

def load_event_data():
    try:
        with open(EVENT_FILE, "r") as f:
            return json.load(f)
    except Exception as e:
        print(f"Error loading {EVENT_FILE}: {e}")
        return []

def main():
    # Setup window
    root = tk.Tk()
    root.title("Pump Info")

    # Load events
    events = load_event_data()
    latest = find_latest_cartridge_fill(events)

    if latest:
        timestamp = latest.get("timestamp", "")
        friendly_time = format_12_hour(timestamp)
        volume = latest.get("insulinVolume", "Unknown")
        label_text = f"Last Cartridge Change:\n{friendly_time}\nFill Volume: {volume} units"
    else:
        label_text = "No 'LID_CARTRIDGE_FILLED' event found."

    # Display label
    label = tk.Label(root, text=label_text, font=("Arial", 14), padx=20, pady=20)
    label.pack()

    # Start GUI loop
    root.mainloop()

if __name__ == "__main__":
    main()
