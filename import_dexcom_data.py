import json
import datetime
import webbrowser
import http.server
import socketserver
import requests
import os
from urllib.parse import urlparse, parse_qs
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

CREDS_FILE = 'dexcom_creds.json'

with open(CREDS_FILE) as f:
    creds = json.load(f)

CLIENT_ID = creds["client_id"]
CLIENT_SECRET = creds["client_secret"]
REDIRECT_URI = creds["redirect_uri"]
ACCESS_TOKEN = creds.get("access_token")
REFRESH_TOKEN = creds.get("refresh_token")
TOKEN_EXPIRES_AT = creds.get("expires_at")  # UTC timestamp

class OAuthHandler(http.server.BaseHTTPRequestHandler):
    auth_code = None
    def do_GET(self):
        query = parse_qs(urlparse(self.path).query)
        if "code" in query:
            OAuthHandler.auth_code = query["code"][0]
            self.send_response(200)
            self.send_header("Content-type", "text/html")
            self.end_headers()
            self.wfile.write(b"<h2>Authorization successful. You can close this window.</h2>")
        else:
            self.send_response(400)
            self.end_headers()

def save_tokens(token_data):
    creds["access_token"] = token_data["access_token"]
    creds["refresh_token"] = token_data.get("refresh_token", creds.get("refresh_token"))
    creds["expires_at"] = (datetime.datetime.utcnow() + datetime.timedelta(seconds=token_data["expires_in"])).isoformat()
    with open(CREDS_FILE, 'w') as f:
        json.dump(creds, f, indent=2)

def get_auth_code():
    auth_url = (
        f"https://sandbox-api.dexcom.com/v2/oauth2/login?"
        f"client_id={CLIENT_ID}&"
        f"redirect_uri={REDIRECT_URI}&"
        f"response_type=code&"
        f"scope=offline_access"
    )
    webbrowser.open(auth_url)
    with socketserver.TCPServer(("localhost", 8080), OAuthHandler) as httpd:
        print("Waiting for authorization...")
        while OAuthHandler.auth_code is None:
            httpd.handle_request()
    return OAuthHandler.auth_code

def fetch_access_token(auth_code):
    url = "https://sandbox-api.dexcom.com/v2/oauth2/token"
    data = {
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "code": auth_code,
        "grant_type": "authorization_code",
        "redirect_uri": REDIRECT_URI
    }
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    r = requests.post(url, data=data, headers=headers)
    r.raise_for_status()
    return r.json()

def refresh_access_token(refresh_token):
    url = "https://sandbox-api.dexcom.com/v2/oauth2/token"
    data = {
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
        "redirect_uri": REDIRECT_URI
    }
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    r = requests.post(url, data=data, headers=headers)
    r.raise_for_status()
    return r.json()

def get_valid_access_token():
    global ACCESS_TOKEN, REFRESH_TOKEN, TOKEN_EXPIRES_AT

    if ACCESS_TOKEN and TOKEN_EXPIRES_AT:
        expires = datetime.datetime.fromisoformat(TOKEN_EXPIRES_AT)
        if datetime.datetime.utcnow() < expires:
            return ACCESS_TOKEN

    if REFRESH_TOKEN:
        print("Refreshing access token...")
        token_data = refresh_access_token(REFRESH_TOKEN)
        save_tokens(token_data)
        return token_data["access_token"]

    print("Launching full auth flow...")
    auth_code = get_auth_code()
    token_data = fetch_access_token(auth_code)
    save_tokens(token_data)
    return token_data["access_token"]

def fetch_egvs(token):
    url = "https://sandbox-api.dexcom.com/v3/users/self/egvs"
    headers = {"Authorization": f"Bearer {token}"}
    params = {
        "startDate": "2023-09-25T00:00:00",
        "endDate": "2023-09-25T23:59:59"
    }
    r = requests.get(url, headers=headers, params=params)
    r.raise_for_status()
    return r.json().get("records", [])

def plot_egvs(egvs):
    times = []
    values = []
    colors = []

    for egv in egvs:
        if "value" in egv:
            t = datetime.datetime.fromisoformat(egv["systemTime"].replace("Z", "+00:00"))
            v = egv["value"]
            times.append(t)
            values.append(v)
            if v < 80:
                colors.append("red")
            elif v > 180:
                colors.append("orange")
            else:
                colors.append("green")

    fig, ax = plt.subplots(figsize=(14, 6))
    ax.plot(times, values, color='gray', alpha=0.3)
    ax.scatter(times, values, c=colors, s=25)
    ax.axhspan(80, 180, facecolor='lightgray', alpha=0.2, label="Target Range (80–180)")
    ax.axhline(80, linestyle='--', color='red', label="Low Threshold (80 mg/dL)")
    ax.axhline(180, linestyle='--', color='orange', label="High Threshold (180 mg/dL)")
    ax.set_ylim(40, 400)
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%m-%d %H:%M'))
    ax.set_title("Dexcom (Sandbox) Glucose - 2023-09-25")
    ax.set_xlabel("Time (UTC)")
    ax.set_ylabel("BG (mg/dL)")
    ax.grid(True)
    ax.legend()
    plt.tight_layout()
    plt.show()

if __name__ == "__main__":
    try:
        token = get_valid_access_token()
        print("Access token ready.")
        egvs = fetch_egvs(token)
        print(f"Fetched {len(egvs)} readings.")
        plot_egvs(egvs)
    except Exception as e:
        print("Error:", e)
