import os
import json
from getpass import getpass
from datetime import datetime, timedelta

CREDS_FILE = "tandem_creds.json"

def prompt_credentials():
    print("Please enter your Tandem login credentials.")
    email = input("Email: ").strip()
    password = getpass("Password: ")
    return {"email": email, "password": password}

def load_creds():
    if os.path.exists(CREDS_FILE):
        try:
            with open(CREDS_FILE, "r") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            return None
    return {}

def save_creds(creds):
    # Never write the password to disk; only tokens are persisted
    to_save = {k: v for k, v in creds.items() if k != "password"}
    with open(CREDS_FILE, "w") as f:
        json.dump(to_save, f, indent=2)
    try:
        os.chmod(CREDS_FILE, 0o600)
    except OSError:
        pass

def parse_date(input_str):
    for fmt in ("%m/%d/%y", "%m/%d/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(input_str, fmt).date()
        except ValueError:
            continue
    raise ValueError("Invalid date format. Please use MM/DD/YY or YYYY-MM-DD.")

def prompt_date_range():
    print("Enter a start and end date (MM/DD/YY or YYYY-MM-DD).")
    start_input = input("Start Date: ")
    start_dt = parse_date(start_input)

    end_input = input("End Date (or press Enter to use same as start): ").strip()
    if end_input:
        end_dt = parse_date(end_input)
    else:
        end_dt = start_dt

    if start_dt > end_dt:
        raise ValueError("Start date must be before end date.")

    padded_start = start_dt - timedelta(days=1)
    padded_end = end_dt + timedelta(days=1)

    min_date_str = padded_start.strftime("%Y-%m-%d")
    max_date_str = padded_end.strftime("%Y-%m-%d")

    print("\nAdjusted fetch range:")
    print(f"  From: {min_date_str}")
    print(f"  To  : {max_date_str}\n")

    return min_date_str, max_date_str
