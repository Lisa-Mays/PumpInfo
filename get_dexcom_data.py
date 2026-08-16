import json
import sys
import requests
from datetime import datetime

USERNAME = None
PASSWORD = None
BASE_URL = "https://share2.dexcom.com/ShareWebServices/Services"

# Mobile app Application ID
APPLICATION_ID = "d89443d2-327c-4a6f-89e5-496bbb0317db"

def load_credentials():
    # Load credentials from dexcom_creds.json
    global USERNAME, PASSWORD
    try:
        with open("dexcom_creds.json", "r", encoding="utf-8") as f:
            creds = json.load(f)
    except FileNotFoundError:
        print('Create dexcom_creds.json: {"username": "...", "password": "..."}')
        sys.exit(1)
    USERNAME = creds["username"]
    PASSWORD = creds["password"]

def create_session():
    login_url = f"{BASE_URL}/General/LoginPublisherAccountByName"
    headers = {
        "User-Agent": "Dexcom Share/3.0.2.11 CFNetwork/711.2.23 Darwin/14.0.0",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    payload = {
        "accountName": USERNAME,
        "password": PASSWORD,
        "applicationId": APPLICATION_ID,
    }
    response = requests.post(login_url, json=payload, headers=headers, timeout=30)
    response.raise_for_status()
    return response.text.strip('"')

def get_latest_glucose(session_id):
    fetch_url = f"{BASE_URL}/Publisher/ReadPublisherLatestGlucoseValues"
    headers = {
        "User-Agent": "Dexcom Share/3.0.2.11 CFNetwork/711.2.23 Darwin/14.0.0",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    payload = {
        "sessionId": session_id,
        "minutes": 10,
        "maxCount": 1
    }
    response = requests.post(fetch_url, json=payload, headers=headers, timeout=30)
    response.raise_for_status()
    data = response.json()

    if not data:
        return None

    g = data[0]
    value = g["Value"]
    trend = g["Trend"]
    dt_raw = g["WT"]
    try:
        timestamp = int(dt_raw.split("(")[1].split(")")[0].split("+")[0])
    except (IndexError, ValueError):
        return None  # Unparseable timestamp, skip this reading
    time = datetime.fromtimestamp(timestamp / 1000)

    trend_map = {
        "DoubleUp": "rising quickly",
        "SingleUp": "rising",
        "FortyFiveUp": "rising slightly",
        "Flat": "steady",
        "FortyFiveDown": "falling slightly",
        "SingleDown": "falling",
        "DoubleDown": "falling quickly",
        "NotComputable": "unable to determine trend",
        "RateOutOfRange": "trend unavailable",
        "None": "none",
    }

    trend_description = trend_map.get(trend, "unknown")

    return {
        "value": value,
        "trend": trend_description,
        "time": time,
    }

def main():
    load_credentials()
    try:
        session_id = create_session()
        reading = get_latest_glucose(session_id)

        if reading:
            print(f"Glucose: {reading['value']} mg/dL")
            print(f"Trend: {reading['trend']}")
            print(f"Time: {reading['time']}")
        else:
            print("No recent glucose reading found.")

    except requests.HTTPError as e:
        print(f"HTTP error: {e.response.status_code} - {e.response.text}")
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    main()