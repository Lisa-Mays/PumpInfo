"""
credential storage via os keychain (keyring library).
never plaintext, replaces the old credentials.json.
"""

import json
import keyring
from typing import Optional

SERVICE_NAME = "PumpDash"
DEXCOM_KEY = "dexcom_credentials"
TANDEM_KEY = "tandem_credentials"


def save_dexcom_creds(username: str, password: str, region: str = "us"):
    payload = json.dumps({"username": username, "password": password, "region": region})
    keyring.set_password(SERVICE_NAME, DEXCOM_KEY, payload)


def load_dexcom_creds() -> Optional[dict]:
    try:
        raw = keyring.get_password(SERVICE_NAME, DEXCOM_KEY)
        if raw:
            return json.loads(raw)
    except Exception as e:
        print(f"[SecureCreds] Dexcom load error: {e}")
    return None


def delete_dexcom_creds():
    try:
        keyring.delete_password(SERVICE_NAME, DEXCOM_KEY)
    except keyring.errors.PasswordDeleteError:
        pass  # Already gone


def save_tandem_creds(email: str, password: str):
    payload = json.dumps({"email": email, "password": password})
    keyring.set_password(SERVICE_NAME, TANDEM_KEY, payload)


def load_tandem_creds() -> Optional[dict]:
    try:
        raw = keyring.get_password(SERVICE_NAME, TANDEM_KEY)
        if raw:
            return json.loads(raw)
    except Exception as e:
        print(f"[SecureCreds] Tandem load error: {e}")
    return None


def delete_tandem_creds():
    try:
        keyring.delete_password(SERVICE_NAME, TANDEM_KEY)
    except keyring.errors.PasswordDeleteError:
        pass


def has_saved_creds() -> dict:
    return {
        "dexcom": load_dexcom_creds() is not None,
        "tandem": load_tandem_creds() is not None,
    }


def clear_all():
    delete_dexcom_creds()
    delete_tandem_creds()