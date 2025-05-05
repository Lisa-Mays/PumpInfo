import json
import requests
import os
import base64
import hashlib
import time
import urllib.parse
from pathlib import Path
from getpass import getpass
from datetime import datetime
from zoneinfo import ZoneInfo
import jwt
from jwt.algorithms import RSAAlgorithm
from requests.adapters import HTTPAdapter, Retry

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


def load_creds():
    if not Path(CREDS_FILE).exists():
        print(f"Credentials file '{CREDS_FILE}' not found.")
        return {}
    with open(CREDS_FILE, "r") as f:
        return json.load(f)


def save_creds(creds):
    with open(CREDS_FILE, "w") as f:
        json.dump(creds, f, indent=2)


def prompt_credentials():
    print("Please enter your Tandem login credentials.")
    email = input("Email: ").strip()
    password = getpass("Password: ")
    return {"email": email, "password": password}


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
        save_creds(creds)
        return creds
    except Exception as e:
        print("Login failed:", str(e))
        return None


def format_timestamp(ts):
    dt = datetime.fromisoformat(ts)
    return dt.strftime("%m-%d-%Y %I:%M %p")


def fetch_last_upload(sess, creds):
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
            return None

        last_uploaded_at = data[0]["lastUpload"].get("lastUploadedAt")
        max_date = data[0].get("maxDateWithEvents")

        if last_uploaded_at:
            print("Last uploaded at:", format_timestamp(last_uploaded_at))
        if max_date:
            print("Max event timestamp:", format_timestamp(max_date))

        return last_uploaded_at
    except Exception as e:
        print("Failed to retrieve upload metadata:", str(e))
        return None


def main():
    creds = load_creds()
    if not creds:
        return

    sess = requests.Session()
    sess.mount("https://", HTTPAdapter(max_retries=Retry(total=3, backoff_factor=0.5)))

    creds = ensure_login(sess, creds)
    if not creds:
        return

    fetch_last_upload(sess, creds)


if __name__ == "__main__":
    main()
