"""account credentials, kept encrypted by windows, never in a plain file.

dexcom: username, password and region (dexcom share has no sign-in page of
its own, so the password is kept). tandem: the identity provider's session
cookies from tandem's own sign-in page, never a password. a tandem password
saved by an older version (tandem_credentials) is still read once, signs in
one last time to get a session, and is then deleted.

where they live depends on how pumpdash was installed (see _choose_store):
- installer (nsis) and development: the os keychain via keyring (windows
  credential manager). the uninstaller removes them (--forget-credentials).
- microsoft store (msix): one file, credentials.bin in %LOCALAPPDATA%\\PumpDash,
  encrypted with dpapi for the signed-in windows user. windows keeps a packaged
  app's appdata writes inside the package and deletes them on uninstall, which
  credential manager entries would outlive (msix runs nothing at uninstall).

windows credential manager holds at most 2560 bytes per entry (1280
characters, stored as utf-16), and a tandem session can be longer, so large
values are split over numbered entries (see _save_large). the file has no
such limit and keeps them whole.
"""

import json
import logging
import os
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import keyring

log = logging.getLogger("pumpdash")

SERVICE_NAME = "PumpDash"
DEXCOM_KEY = "dexcom_credentials"
TANDEM_KEY = "tandem_credentials"          # legacy: email + password
TANDEM_SESSION_KEY = "tandem_session"      # sign-in session cookies
# characters per keychain entry: under the windows limit of 1280 with room to spare
CHUNK_CHARS = 1000
# a session never needs this many entries; past it the value is refused
MAX_CHUNKS = 32
# PUMPDASH_CREDENTIAL_STORE=file or keychain overrides the package check (tests, development)
STORE_ENV = "PUMPDASH_CREDENTIAL_STORE"
VAULT_FILE = "credentials.bin"


# --- dpapi (windows) ---

def _blob_type():
    import ctypes
    from ctypes import wintypes

    class DataBlob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]
    return DataBlob


_ENTROPY = b"PumpDash credentials"
_UI_FORBIDDEN = 0x1


def _dpapi(data: bytes, protect: bool) -> bytes:
    import ctypes
    DataBlob = _blob_type()
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32

    def blob(b: bytes):
        buf = ctypes.create_string_buffer(b, len(b))
        return DataBlob(len(b), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    source, _keep = blob(data)
    entropy, _keep_entropy = blob(_ENTROPY)
    out = DataBlob()
    call = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    if not call(ctypes.byref(source), None, ctypes.byref(entropy), None, None, _UI_FORBIDDEN, ctypes.byref(out)):
        raise OSError(ctypes.GetLastError(), "CryptProtectData failed" if protect else "CryptUnprotectData failed")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


def _protect(data: bytes) -> bytes:
    """encrypted for the current windows user (dpapi)."""
    if sys.platform != "win32":
        raise OSError("credential encryption needs windows")
    return _dpapi(data, True)


def _unprotect(data: bytes) -> bytes:
    if sys.platform != "win32":
        raise OSError("credential encryption needs windows")
    return _dpapi(data, False)


def _packaged() -> bool:
    """True when running from an msix package (the microsoft store build).
    the backend is started by the packaged app, so it shares the package."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        length = wintypes.UINT(0)
        # no package: APPMODEL_ERROR_NO_PACKAGE (15700); packaged: the buffer is too small (122)
        result = ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(length), None)
        return result != 15700
    except (AttributeError, OSError):
        return False  # older than windows 8: never packaged


# --- stores ---

class _Keychain:
    """the os keychain through keyring."""
    name = "keychain"
    chunk_chars = CHUNK_CHARS

    def get(self, key: str) -> Optional[str]:
        return keyring.get_password(SERVICE_NAME, key)

    def set(self, key: str, value: str) -> None:
        keyring.set_password(SERVICE_NAME, key, value)

    def delete(self, key: str) -> None:
        try:
            keyring.delete_password(SERVICE_NAME, key)
        except keyring.errors.PasswordDeleteError:
            pass  # nothing saved

    def forget(self) -> bool:
        # each one is tried on its own, so a failure on one still removes the others
        ok = True
        for name, remove in (
            (DEXCOM_KEY, lambda: self.delete(DEXCOM_KEY)),
            (TANDEM_KEY, lambda: self.delete(TANDEM_KEY)),
            (TANDEM_SESSION_KEY, lambda: _delete_large(TANDEM_SESSION_KEY)),
        ):
            try:
                remove()
            except Exception as e:
                log.warning(f"[SecureCreds] Could not remove {name}: {e}")
                ok = False
        return ok


class _FileVault:
    """every entry in one dpapi-encrypted json file. a file that can't be
    decrypted or parsed reads as empty and is replaced on the next save; one
    that can't be read at all (in use, no access) is an error, so a save never
    overwrites sign-ins it could not see."""
    name = "file"
    chunk_chars = None  # no size limit: values are kept whole

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()

    def _read(self) -> dict:
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return {}
        try:
            items = json.loads(_unprotect(raw).decode("utf-8"))
        except (OSError, ValueError) as e:
            log.warning(f"[SecureCreds] Ignoring unreadable {self.path.name}: {e}")
            return {}
        if not isinstance(items, dict):
            log.warning(f"[SecureCreds] Ignoring malformed {self.path.name}")
            return {}
        return {k: v for k, v in items.items() if isinstance(k, str) and isinstance(v, str)}

    def _write(self, items: dict) -> None:
        if not items:
            self.path.unlink(missing_ok=True)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = _protect(json.dumps(items, separators=(",", ":")).encode("utf-8"))
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, self.path)

    def get(self, key: str) -> Optional[str]:
        with self._lock:
            return self._read().get(key)

    def set(self, key: str, value: str) -> None:
        with self._lock:
            items = self._read()
            items[key] = value
            self._write(items)

    def delete(self, key: str) -> None:
        with self._lock:
            items = self._read()
            if key in items:
                del items[key]
                self._write(items)

    def forget(self) -> bool:
        with self._lock:
            ok = True
            for path in (self.path, self.path.with_name(self.path.name + ".tmp")):
                try:
                    path.unlink(missing_ok=True)
                except OSError as e:
                    log.warning(f"[SecureCreds] Could not remove {path.name}: {e}")
                    ok = False
            return ok


def vault_path() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "PumpDash" / VAULT_FILE


def _choose_store():
    mode = os.environ.get(STORE_ENV, "").strip().lower()
    if mode == "file" or (mode != "keychain" and _packaged()):
        return _FileVault(vault_path())
    return _Keychain()


_store_instance = None
_store_lock = threading.Lock()


def _store():
    global _store_instance
    with _store_lock:
        if _store_instance is None:
            _store_instance = _choose_store()
            log.info(f"[SecureCreds] Sign-ins kept in the {_store_instance.name}")
        return _store_instance


def _reset_store() -> None:
    """choose again on next use (tests)."""
    global _store_instance
    with _store_lock:
        _store_instance = None


def store_name() -> str:
    """"keychain" or "file"."""
    return _store().name


def is_packaged() -> bool:
    """running as the microsoft store build."""
    return _packaged()


def removal_hint() -> str:
    """what to do when a saved sign-in could not be removed."""
    if store_name() == "file":
        return "Try again, or uninstall PumpDash, which removes it."
    return "Remove the \"PumpDash\" entries in Credential Manager."


# --- entries ---

def _load(key: str, fields: tuple[str, ...]) -> Optional[dict]:
    """None when nothing usable is saved or the store can't be read."""
    try:
        raw = _store().get(key)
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
    _store().delete(key)


def _chunk_key(key: str, i: int) -> str:
    return f"{key}.{i}"


def _save_large(key: str, text: str) -> None:
    """text over several entries: key holds {"chunks": n}, key.0..key.n-1 the
    parts. entries left over from a longer earlier value are removed."""
    store = _store()
    size = store.chunk_chars or max(len(text), 1)
    parts = [text[i:i + size] for i in range(0, len(text), size)] or [""]
    if len(parts) > MAX_CHUNKS:
        raise ValueError(f"{key} is too large to keep in the keychain")
    previous = _chunk_count(key)
    for i, part in enumerate(parts):
        store.set(_chunk_key(key, i), part)
    store.set(key, json.dumps({"chunks": len(parts)}))
    for i in range(len(parts), previous):
        _delete(_chunk_key(key, i))


def _chunk_count(key: str) -> int:
    try:
        raw = _store().get(key)
        head = json.loads(raw) if raw else None
    except Exception:
        return 0
    n = head.get("chunks") if isinstance(head, dict) else None
    return n if isinstance(n, int) and 0 < n <= MAX_CHUNKS else 0


def _load_large(key: str) -> Optional[str]:
    """the text _save_large kept, or None (nothing saved, unreadable, or a part missing)."""
    store = _store()
    try:
        raw = store.get(key)
        head = json.loads(raw) if raw else None
    except Exception as e:
        log.warning(f"[SecureCreds] Could not load {key}: {e}")
        return None
    n = head.get("chunks") if isinstance(head, dict) else None
    if not isinstance(n, int) or not 0 < n <= MAX_CHUNKS:
        return None
    parts = []
    try:
        for i in range(n):
            part = store.get(_chunk_key(key, i))
            if part is None:
                log.warning(f"[SecureCreds] {key} is missing part {i}")
                return None
            parts.append(part)
    except Exception as e:
        log.warning(f"[SecureCreds] Could not load {key}: {e}")
        return None
    return "".join(parts)


def _delete_large(key: str) -> None:
    n = _chunk_count(key)
    for i in range(max(n, 1)):
        _delete(_chunk_key(key, i))
    _delete(key)


# --- dexcom ---

def save_dexcom_creds(username: str, password: str, region: str = "us"):
    payload = {"username": username, "password": password, "region": region}
    _store().set(DEXCOM_KEY, json.dumps(payload))


def load_dexcom_creds() -> Optional[dict]:
    return _load(DEXCOM_KEY, ("username", "password"))


def clear_dexcom_creds() -> None:
    _delete(DEXCOM_KEY)


# --- tandem, legacy password ---

def save_tandem_creds(email: str, password: str):
    """kept for the tests and the migration path; new sign-ins save a session."""
    _store().set(TANDEM_KEY, json.dumps({"email": email, "password": password}))


def load_tandem_creds() -> Optional[dict]:
    return _load(TANDEM_KEY, ("email", "password"))


def clear_tandem_creds() -> None:
    _delete(TANDEM_KEY)


# --- tandem, sign-in session ---

def save_tandem_session(region: str, cookies: dict, email: Optional[str] = None) -> None:
    """cookies: host -> {name: value}, from tandem's sign-in page or a renewal."""
    payload = {
        "region": region,
        "cookies": cookies,
        "email": email,
        "savedAt": datetime.now(timezone.utc).isoformat(),
    }
    _save_large(TANDEM_SESSION_KEY, json.dumps(payload, separators=(",", ":")))


def load_tandem_session() -> Optional[dict]:
    """{"region", "cookies", "email", "savedAt"}, or None when nothing usable is saved."""
    raw = _load_large(TANDEM_SESSION_KEY)
    if not raw:
        return None
    try:
        saved = json.loads(raw)
    except json.JSONDecodeError:
        log.warning("[SecureCreds] Ignoring malformed tandem session")
        return None
    cookies = saved.get("cookies") if isinstance(saved, dict) else None
    if not isinstance(cookies, dict) or not any(isinstance(v, dict) and v for v in cookies.values()):
        log.warning("[SecureCreds] Ignoring malformed tandem session")
        return None
    clean = {
        str(host).lower(): {str(k): str(v) for k, v in jar.items() if k and v}
        for host, jar in cookies.items() if isinstance(jar, dict)
    }
    region = saved.get("region") if saved.get("region") in ("US", "EU") else "US"
    email = saved.get("email") if isinstance(saved.get("email"), str) else None
    return {"region": region, "cookies": {h: j for h, j in clean.items() if j}, "email": email,
            "savedAt": saved.get("savedAt")}


def clear_tandem_session() -> None:
    _delete_large(TANDEM_SESSION_KEY)


# --- all ---

def has_saved_creds() -> dict:
    return {
        "dexcom": load_dexcom_creds() is not None,
        "tandem": load_tandem_session() is not None or load_tandem_creds() is not None,
    }


def clear_tandem() -> None:
    clear_tandem_session()
    clear_tandem_creds()


def clear_all():
    _delete(DEXCOM_KEY)
    clear_tandem()


def forget_all() -> bool:
    """removes every saved login, for the uninstaller and Delete all data.
    False if anything could not be removed."""
    return _store().forget()
