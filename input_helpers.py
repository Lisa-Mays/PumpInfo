import os
import json
from datetime import datetime, time, timezone
from getpass import getpass
from zoneinfo import ZoneInfo
from tzlocal import get_localzone_name

CREDS_FILE = "tandem_creds.json"

def prompt_credentials():
    print("Please enter your Tandem login credentials.")
    email = input("Email: ").strip()
    password = getpass("Password: ")
    return {"email": email, "password": password}

def parse_date(input_str):
    for fmt in ("%m/%d/%y", "%m/%d/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(input_str, fmt).date()
        except ValueError:
            continue
    raise ValueError("Invalid date format.")

def parse_time(input_str):
    for fmt in ("%I:%M%p", "%I%p", "%H:%M", "%H"):
        try:
            return datetime.strptime(input_str.lower(), fmt).time()
        except ValueError:
            continue
    raise ValueError("Invalid time format.")

def prompt_date_range():
    local_zone = ZoneInfo(get_localzone_name())

    start_str = input("Enter START date (e.g. 5/4/25 or 2025-05-04): ").strip()
    try:
        start_date = parse_date(start_str)
    except ValueError:
        print("Invalid date format.")
        return prompt_date_range()

    use_time = input("Do you want to enter a specific time range? (y/N): ").strip().lower() == "y"
    if use_time:
        try:
            start_time = parse_time(input("Start time (e.g. 8am or 08:00): ").strip())
            end_time = parse_time(input("End time (e.g. 4:30pm or 16:30): ").strip())
        except ValueError:
            print("Invalid time format.")
            return prompt_date_range()

        start_dt = datetime.combine(start_date, start_time).replace(tzinfo=local_zone).astimezone(timezone.utc)
        end_dt = datetime.combine(start_date, end_time).replace(tzinfo=local_zone).astimezone(timezone.utc)

    else:
        end_str = input("Enter END date (e.g. 5/4/25 or 2025-05-04): ").strip()
        try:
            end_date = parse_date(end_str)
        except ValueError:
            print("Invalid date format.")
            return prompt_date_range()

        start_dt = datetime.combine(start_date, time(0, 0)).replace(tzinfo=local_zone).astimezone(timezone.utc)
        end_dt = datetime.combine(end_date, time(23, 59, 59)).replace(tzinfo=local_zone).astimezone(timezone.utc)

    min_date_str = start_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    max_date_str = end_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    return min_date_str, max_date_str

def load_creds():
    if not os.path.exists(CREDS_FILE):
        return {}
    try:
        return json.load(open(CREDS_FILE))
    except Exception:
        print("Could not read credentials file.")
        return {}

def save_creds(data):
    with open(CREDS_FILE, "w") as f:
        json.dump(data, f, indent=2)
