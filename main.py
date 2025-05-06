import os
from input_helpers import prompt_date_range
from testfiles.mobi_events_fetcher import fetch_pump_events
import decode_mobi_events

RAW_BIN_PATH = "pump_data.bin"
DECODED_JSON_PATH = "parsed_events.json"

def main():
    print("Fetching Tandem Mobi pump data...")
    min_date, max_date = prompt_date_range()

    if not fetch_pump_events(min_date, max_date, RAW_BIN_PATH):
        print("Could not fetch pump events.")
        return

    try:
        with open(RAW_BIN_PATH, "rb") as f:
            raw_data = f.read()
    except Exception as e:
        print(f"Error reading binary file: {e}")
        return

    decoded = decode_mobi_events.decode_events(raw_data)

    try:
        with open(DECODED_JSON_PATH, "w") as f:
            import json
            json.dump(decoded, f, indent=2)
        print(f"Decoded data saved to {DECODED_JSON_PATH}")
    except Exception as e:
        print(f"Error writing JSON output: {e}")

if __name__ == "__main__":
    main()
