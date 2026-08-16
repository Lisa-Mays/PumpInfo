import os
import json
import base64
import urllib.parse
import time
import jwt
import requests
import hashlib
from jwt.algorithms import RSAAlgorithm
from jwt import exceptions as jwt_exceptions
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from input_helpers import load_creds, save_creds, prompt_credentials, prompt_date_range

LOGIN = "https://tdcservices.tandemdiabetes.com/accounts/api/login"
AUTH = "https://tdcservices.tandemdiabetes.com/accounts/api/connect/authorize"
TOKEN = "https://tdcservices.tandemdiabetes.com/accounts/api/connect/token"
JWKS = "https://tdcservices.tandemdiabetes.com/accounts/api/.well-known/openid-configuration/jwks"
SRC = "https://source.tandemdiabetes.com"
CID = "0oa27ho9tpZE9Arjy4h7"
REDIR = "https://sso.tandemdiabetes.com/auth/callback"
HDR = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}

# tolerate small clock skew to avoid "token is not yet valid (iat)" 
JWT_LEEWAY_SECONDS = 300  # 5 minutes

def _new_session() -> requests.Session:
    s = requests.Session()
    s.mount("https://", HTTPAdapter(max_retries=Retry(total=3, backoff_factor=0.5)))
    return s

def token_expired(tok: str) -> bool:
    try:
        payload = jwt.decode(tok, options={"verify_signature": False})
        return payload.get("exp", 0) < time.time() + 60
    except Exception:
        return True

def token_not_yet_valid(tok: str) -> bool:
    try:
        payload = jwt.decode(tok, options={"verify_signature": False})
        now = time.time()
        iat = payload.get("iat")
        nbf = payload.get("nbf")
        if iat is not None and (iat - now) > JWT_LEEWAY_SECONDS:
            return True
        if nbf is not None and (nbf - now) > JWT_LEEWAY_SECONDS:
            return True
        return False
    except Exception:
        return True

def _authorized_request(sess: requests.Session, creds: dict, method: str, url: str, **kwargs) -> requests.Response:
    """Make an authorized request; on 401, force re-login once and retry."""
    req_headers = kwargs.pop("headers", {})
    headers = {**HDR, **req_headers, "Authorization": f"Bearer {creds['access_token']}"}
    resp = sess.request(method, url, headers=headers, timeout=30, **kwargs)
    if resp.status_code == 401:
        refreshed = ensure_login(sess, creds, force=True)
        if not refreshed:
            resp.raise_for_status()
        headers = {**HDR, **req_headers, "Authorization": f"Bearer {refreshed['access_token']}"}
        resp = sess.request(method, url, headers=headers, timeout=30, **kwargs)
    resp.raise_for_status()
    return resp

def ensure_login(sess: requests.Session, creds: dict | None, force: bool = False) -> dict | None:
    if not creds:
        creds = {}
    try:
        if not force and creds.get("access_token") and not token_expired(creds["access_token"]) and not token_not_yet_valid(creds["access_token"]):
            return creds

        if "email" not in creds or "password" not in creds:
            creds.update(prompt_credentials())

        # pre-login
        sess.post(
            LOGIN,
            json={"username": creds["email"], "password": creds["password"]},
            headers={**HDR, "Referer": AUTH},
            timeout=30,
        ).raise_for_status()

        # PKCE
        verifier = base64.urlsafe_b64encode(os.urandom(64)).decode().rstrip("=")
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")

        auth_url = (
            f"{AUTH}?client_id={CID}&response_type=code&scope=openid%20profile%20email"
            f"&redirect_uri={urllib.parse.quote_plus(REDIR)}"
            f"&code_challenge={challenge}&code_challenge_method=S256"
        )
        final_url = sess.get(auth_url, headers=HDR, allow_redirects=True, timeout=30).url
        query = urllib.parse.parse_qs(urllib.parse.urlparse(final_url).query)
        if "code" not in query or not query["code"]:
            print("Login failed: no authorization code returned (check email/password)")
            return None
        code = query["code"][0]

        tok = sess.post(
            TOKEN,
            data={
                "grant_type": "authorization_code",
                "client_id": CID,
                "code": code,
                "redirect_uri": REDIR,
                "code_verifier": verifier,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=30,
        ).json()

        if "access_token" not in tok:
            print("Login failed: no access token returned")
            return None

        creds.update(access_token=tok["access_token"], id_token=tok["id_token"])

        # verify id_token with leeway; extract pumperId
        kid = jwt.get_unverified_header(creds["id_token"])["kid"]
        jwk_set = sess.get(JWKS, timeout=30).json()["keys"]
        key = next(RSAAlgorithm.from_jwk(json.dumps(k)) for k in jwk_set if k["kid"] == kid)
        try:
            claims = jwt.decode(
                creds["id_token"],
                key=key,
                algorithms=["RS256"],
                audience=CID,
                leeway=JWT_LEEWAY_SECONDS,
                options={"require": ["exp", "iat", "aud"], "verify_exp": True, "verify_iat": True, "verify_nbf": True},
            )
        except jwt_exceptions.ImmatureSignatureError:
            time.sleep(2)
            claims = jwt.decode(
                creds["id_token"], key=key, algorithms=["RS256"], audience=CID, leeway=JWT_LEEWAY_SECONDS
            )
        creds["pumperId"] = claims["pumperId"]

        save_creds(creds)
        return creds
    except Exception as e:
        print("Login failed:", str(e))
        return None

def fetch_last_upload():
    """Returns {'lastUploadedAt': ..., 'maxDateWithEvents': ...} or None."""
    creds = load_creds() or {}
    sess = _new_session()
    creds = ensure_login(sess, creds)
    if not creds:
        return None

    try:
        # This 'refresh poke' sometimes 404s; that's fine—ignore and continue.
        try:
            refresh_url = f"{SRC}/api/reports/reportsfacade/eventtypes/{creds['pumperId']}"
            _authorized_request(sess, creds, "GET", refresh_url)
            time.sleep(1)
        except requests.HTTPError as e:
            if e.response is not None and e.response.status_code == 404:
                print("Refresh probe returned 404 (ignoring).")
            else:
                raise

        meta_url = f"{SRC}/api/reports/reportsfacade/{creds['pumperId']}/pumpeventmetadata"
        resp = _authorized_request(sess, creds, "GET", meta_url)
        data = resp.json()

        if not data or "lastUpload" not in data[0]:
            print("No lastUpload timestamp found in response.")
            return None

        # Cache deviceId if present so event fetches work without a second hit
        if "tconnectDeviceId" in data[0]:
            creds["deviceId"] = data[0]["tconnectDeviceId"]
            save_creds(creds)

        return {
            "lastUploadedAt": data[0]["lastUpload"]["lastUploadedAt"],
            "maxDateWithEvents": data[0]["maxDateWithEvents"],
        }
    except Exception as e:
        print("Failed to retrieve upload metadata:", str(e))
        return None

def fetch_pump_events(min_date, max_date, output_path="pump_data.bin"):
    sess = _new_session()
    creds = ensure_login(sess, load_creds() or {})
    if not creds:
        return False

    # Ensure we have a deviceId (learn it from metadata if needed)
    if "deviceId" not in creds:
        try:
            meta_url = f"{SRC}/api/reports/reportsfacade/{creds['pumperId']}/pumpeventmetadata"
            meta = _authorized_request(sess, creds, "GET", meta_url).json()
            creds["deviceId"] = meta[0]["tconnectDeviceId"]
            save_creds(creds)
        except Exception as e:
            print("Failed to retrieve deviceId:", str(e))
            return False

    event_ids = ",".join([
        "3","4","5","6","11","12","13","14","16","20","21","26","28","33","36","37",
        "48","53","55","59","60","61","81","64","65","66","90","99","140","171","172",
        "191","203","212","213","214","230","256","279","280","307","313","369","370",
        "371","372","394","399","404","405","406","447","460","461"
    ])

    url = (
        f"{SRC}/api/reports/reportsfacade/pumpevents/{creds['pumperId']}/{creds['deviceId']}"
        f"?minDate={min_date}&maxDate={max_date}&eventIds={event_ids}"
    )

    try:
        print(f"Requesting Mobi pump events for {min_date} to {max_date}...")
        r = _authorized_request(sess, creds, "GET", url).text
        raw_bin = base64.b64decode(r)
        with open(output_path, "wb") as f:
            f.write(raw_bin)
        print(f"Saved raw binary data to {output_path}")
        return True
    except Exception as e:
        print("Failed to fetch pump events:", str(e))
        return False

if __name__ == "__main__":
    creds = ensure_login(_new_session(), load_creds() or {})
    if creds:
        min_date, max_date = prompt_date_range()
        fetch_pump_events(min_date, max_date)
