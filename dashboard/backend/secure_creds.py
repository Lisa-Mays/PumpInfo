"""account credentials in the os keychain (keyring), never in a file."""

import json
import logging
from typing import Optional

import keyring

log = logging.getLogger("pumpdash")

SERVICE_NAME = "PumpDash"
DEXCOM_KEY = "dexcom_credentials"
TANDEM_KEY = "tandem_credentials"


def _load(key: str, fields: tuple[str, ...]) -> Optional[dict]:
    """None when nothing usable is saved or the keychain can't be read."""
    try:
        raw = keyring.get_password(SERVICE_NAME, key)
        saved = json.loads(raw) if raw else None
    except Exception as e:
        log.warning(f"[SecureCreds] Could not load {key}: {e}")
        return None
    if saved is None:
        return None
    if not isinstance(saved, dict) or not all(isinstance(saved.get(f), str) and saved[f] for f in fields):
        log.warning(f"[SecureCreds] Ignoring malformed {key}")
        return None
    return saved


def _delete(key: str) -> None:
    try:
        keyring.delete_password(SERVICE_NAME, key)
    except keyring.errors.PasswordDeleteError:
        pass  # nothing saved


def save_dexcom_creds(username: str, password: str, region: str = "us"):
    payload = {"username": username, "password": password, "region": region}
    keyring.set_password(SERVICE_NAME, DEXCOM_KEY, json.dumps(payload))


def load_dexcom_creds() -> Optional[dict]:
    return _load(DEXCOM_KEY, ("username", "password"))


def save_tandem_creds(email: str, password: str):
    keyring.set_password(SERVICE_NAME, TANDEM_KEY, json.dumps({"email": email, "password": password}))


def load_tandem_creds() -> Optional[dict]:
    return _load(TANDEM_KEY, ("email", "password"))


def has_saved_creds() -> dict:
    return {"dexcom": load_dexcom_creds() is not None, "tandem": load_tandem_creds() is not None}


def clear_all():
    _delete(DEXCOM_KEY)
    _delete(TANDEM_KEY)
