"""
Secure credential storage for PumpDash.

Uses the OS keychain via the `keyring` library:
  - macOS: Keychain Access
  - Windows: Windows Credential Manager
  - Linux: Secret Service (GNOME Keyring / KDE Wallet)

Credentials are NEVER written to disk as plaintext.
The old data/credentials.json is replaced entirely by this module.
"""

import json
import keyring
from typing import Optional

SERVICE_NAME = "PumpDash"
DEXCOM_KEY = "dexcom_credentials"
TANDEM_KEY = "tandem_credentials"


def save_dexcom_creds(username: str, password: str, region: str = "us"):
    """Store Dexcom credentials in OS keychain."""
    payload = json.dumps({"username": username, "password": password, "region": region})
    keyring.set_password(SERVICE_NAME, DEXCOM_KEY, payload)


def load_dexcom_creds() -> Optional[dict]:
    """Load Dexcom credentials from OS keychain. Returns None if not stored."""
    try:
        raw = keyring.get_password(SERVICE_NAME, DEXCOM_KEY)
        if raw:
            return json.loads(raw)
    except Exception as e:
        print(f"[SecureCreds] Dexcom load error: {e}")
    return None


def delete_dexcom_creds():
    """Remove Dexcom credentials from OS keychain."""
    try:
        keyring.delete_password(SERVICE_NAME, DEXCOM_KEY)
    except keyring.errors.PasswordDeleteError:
        pass  # Already gone


def save_tandem_creds(email: str, password: str):
    """Store Tandem credentials in OS keychain."""
    payload = json.dumps({"email": email, "password": password})
    keyring.set_password(SERVICE_NAME, TANDEM_KEY, payload)


def load_tandem_creds() -> Optional[dict]:
    """Load Tandem credentials from OS keychain. Returns None if not stored."""
    try:
        raw = keyring.get_password(SERVICE_NAME, TANDEM_KEY)
        if raw:
            return json.loads(raw)
    except Exception as e:
        print(f"[SecureCreds] Tandem load error: {e}")
    return None


def delete_tandem_creds():
    """Remove Tandem credentials from OS keychain."""
    try:
        keyring.delete_password(SERVICE_NAME, TANDEM_KEY)
    except keyring.errors.PasswordDeleteError:
        pass


def has_saved_creds() -> dict:
    """Check which credentials are stored without loading them."""
    return {
        "dexcom": load_dexcom_creds() is not None,
        "tandem": load_tandem_creds() is not None,
    }


def clear_all():
    """Remove all PumpDash credentials from OS keychain."""
    delete_dexcom_creds()
    delete_tandem_creds()