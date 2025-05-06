import os
import json
import base64
import urllib.parse
import time
import jwt
import requests
import hashlib
from jwt.algorithms import RSAAlgorithm
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from input_helpers import load_creds, save_creds, prompt_credentials

CREDS_FILE = "tandem_creds.json"
LOGIN = "https://tdcservices.tandemdiabetes.com/accounts/api/login"
AUTH = "https://tdcservices.tandemdiabetes.com/accounts/api/connect/authorize"
TOKEN = "https://tdcservices.tandemdiabetes.com/accounts/api/connect/token"
JWKS = "https://tdcservices.tandemdiabetes.com/accounts/api/.well-known/openid-configuration/jwks"
SRC = "https://source.tandemdiabetes.com"
CID = "0oa27ho9tpZE9Arjy4h7"
REDIR = "https://sso.tandemdiabetes.com/auth/callback"
HDR = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/json"
}

def token_expired(tok: str) -> bool:
    try:
        return jwt.decode(tok, options={"verify_signature": False})["exp"] < time.time() + 60
    except Exception:
        return True

def ensure_login(sess, creds):
    try:
        if creds.get("access_token") and not token_expired(creds["access_token"]):
            return creds

        if "email" not in creds or "password" not in creds:
            creds.update(prompt_credentials())

        sess.post(LOGIN, json={"username": creds["email"], "password": creds["password"]},
                  headers={**HDR, "Referer": AUTH}).raise_for_status()

        verifier = base64.urlsafe_b64encode(os.urandom(64)).decode().rstrip("=")
        challenge = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")

        auth_url = (
            f"{AUTH}?client_id={CID}&response_type=code&scope=openid%20profile%20email"
            f"&redirect_uri={urllib.parse.quote_plus(REDIR)}"
            f"&code_challenge={challenge}&code_challenge_method=S256"
        )

        code = urllib.parse.parse_qs(
            urllib.parse.urlparse(sess.get(auth_url, headers=HDR, allow_redirects=True).url).query)["code"][0]

        tok = sess.post(TOKEN, data={
            "grant_type": "authorization_code",
            "client_id": CID,
            "code": code,
            "redirect_uri": REDIR,
            "code_verifier": verifier
        }, headers={"Content-Type": "application/x-www-form-urlencoded"}).json()

        creds.update(access_token=tok["access_token"], id_token=tok["id_token"])
        kid = jwt.get_unverified_header(creds["id_token"])["kid"]
        key = next(RSAAlgorithm.from_jwk(json.dumps(k))
                   for k in sess.get(JWKS).json()["keys"] if k["kid"] == kid)
        creds["pumperId"] = jwt.decode(creds["id_token"], key=key,
                                       algorithms=["RS256"], audience=CID)["pumperId"]
        return creds
    except Exception as e:
        print("Login failed:", str(e))
        return None

def fetch_last_upload():
    creds = load_creds()
    if not creds:
        return None, None

    sess = requests.Session()
    sess.mount("https://", HTTPAdapter(max_retries=Retry(total=3, backoff_factor=0.5)))
    creds = ensure_login(sess, creds)
    if not creds:
        return None, None

    try:
        headers = {
            **HDR,
            "Authorization": f"Bearer {creds['access_token']}"
        }

        refresh_url = f"{SRC}/api/reports/reportsfacade/eventtypes/{creds['pumperId']}"
        sess.get(refresh_url, headers=headers)
        time.sleep(1)

        url = f"{SRC}/api/reports/reportsfacade/{creds['pumperId']}/pumpeventmetadata"
        response = sess.get(url, headers=headers)
        response.raise_for_status()
        data = response.json()

        if not data or "lastUpload" not in data[0]:
            print("No lastUpload timestamp found in response.")
            return None, None

        last_uploaded_at = data[0]["lastUpload"].get("lastUploadedAt")
        max_date = data[0].get("maxDateWithEvents")

        print("Last uploaded at:", last_uploaded_at)
        print("Max event timestamp:", max_date)

        return last_uploaded_at, max_date
    except Exception as e:
        print("Failed to retrieve upload metadata:", str(e))
        return None, None

def fetch_pump_events(min_date, max_date, output_path="pump_data.bin"):
    sess = requests.Session()
    sess.mount("https://", HTTPAdapter(max_retries=Retry(total=3, backoff_factor=0.5)))
    creds = load_creds()
    creds = ensure_login(sess, creds)
    if not creds:
        return False

    if "deviceId" not in creds:
        try:
            meta = sess.get(f"{SRC}/api/reports/reportsfacade/{creds['pumperId']}/pumpeventmetadata",
                            headers={**HDR, "Authorization": f"Bearer {creds['access_token']}"}).json()
            creds["deviceId"] = meta[0]["tconnectDeviceId"]
        except Exception as e:
            print("Failed to retrieve deviceId:", str(e))
            return False

    save_creds(creds)

    event_ids = ",".join([
        "3", "4", "5", "6", "11", "12", "13", "14", "16", "20", "21", "26", "28", "33", "36", "37",
        "48", "53", "55", "59", "60", "61", "81", "64", "65", "66", "90", "99", "140", "171", "172",
        "191", "203", "212", "213", "214", "230", "256", "279", "280", "307", "313", "369", "370",
        "371", "372", "394", "399", "404", "405", "406", "447", "460", "461"
    ])

    url = (f"{SRC}/api/reports/reportsfacade/pumpevents/{creds['pumperId']}/{creds['deviceId']}"
           f"?minDate={min_date}&maxDate={max_date}&eventIds={event_ids}")

    try:
        print(f"Requesting Mobi pump events for {min_date} to {max_date}...")
        r = sess.get(url, headers={**HDR, "Authorization": f"Bearer {creds['access_token']}"}).text
        raw_bin = base64.b64decode(r)

        with open(output_path, "wb") as f:
            f.write(raw_bin)

        print(f"Saved raw binary data to {output_path}")
        return True
    except Exception as e:
        print("Failed to fetch pump events:", str(e))
        return False
