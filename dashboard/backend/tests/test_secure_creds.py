"""keychain storage, against an in-memory keyring backend."""

import os
import subprocess
import sys
from pathlib import Path

import keyring
import pytest
from keyring.backend import KeyringBackend
from keyring.errors import KeyringError, PasswordDeleteError

import secure_creds


class MemoryKeyring(KeyringBackend):
    priority = 1

    def __init__(self):
        super().__init__()
        self.items = {}

    def get_password(self, service, username):
        return self.items.get((service, username))

    def set_password(self, service, username, password):
        self.items[(service, username)] = password

    def delete_password(self, service, username):
        if (service, username) not in self.items:
            raise PasswordDeleteError("not found")
        del self.items[(service, username)]


@pytest.fixture
def ring():
    previous = keyring.get_keyring()
    backend = MemoryKeyring()
    keyring.set_keyring(backend)
    yield backend
    keyring.set_keyring(previous)


def test_round_trip_and_clear(ring):
    secure_creds.save_dexcom_creds("u", "p", "ous")
    secure_creds.save_tandem_creds("e@x", "pw")
    assert secure_creds.load_dexcom_creds() == {"username": "u", "password": "p", "region": "ous"}
    assert secure_creds.has_saved_creds() == {"dexcom": True, "tandem": True}
    secure_creds.clear_all()
    assert secure_creds.has_saved_creds() == {"dexcom": False, "tandem": False}


def test_clearing_when_nothing_is_saved_is_fine(ring):
    secure_creds.clear_all()


def test_forget_all_removes_every_login(ring):
    secure_creds.save_dexcom_creds("u", "p")
    secure_creds.save_tandem_creds("e@x", "pw")
    assert secure_creds.forget_all() is True
    assert ring.items == {}
    # nothing left to remove is still a success
    assert secure_creds.forget_all() is True


def test_forget_all_still_removes_the_rest_when_one_fails(ring, monkeypatch):
    secure_creds.save_dexcom_creds("u", "p")
    secure_creds.save_tandem_creds("e@x", "pw")
    real_delete = ring.delete_password

    def denied_for_dexcom(service, username):
        if username == secure_creds.DEXCOM_KEY:
            raise KeyringError("access denied")
        real_delete(service, username)

    monkeypatch.setattr(ring, "delete_password", denied_for_dexcom)
    assert secure_creds.forget_all() is False
    assert (secure_creds.SERVICE_NAME, secure_creds.TANDEM_KEY) not in ring.items


def test_forget_credentials_flag_exits_without_serving():
    # what the uninstaller runs. a server that started instead would hit the timeout
    backend_dir = Path(__file__).resolve().parent.parent
    env = {**os.environ, "PYTHON_KEYRING_BACKEND": "keyring.backends.null.Keyring"}
    env.pop("PUMPDASH_TOKEN", None)
    result = subprocess.run(
        [sys.executable, "server.py", "--forget-credentials"],
        cwd=backend_dir, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr.decode(errors="replace")


def test_unreadable_keychain_reads_as_nothing_saved(ring, monkeypatch):
    def locked(*_):
        raise KeyringError("keychain locked")

    monkeypatch.setattr(ring, "get_password", locked)
    assert secure_creds.load_tandem_creds() is None


@pytest.mark.parametrize("stored", ['["u", "p"]', '{"username": "u"}', '{"username": "u", "password": 5}', "null"])
def test_malformed_entry_reads_as_nothing_saved(ring, stored):
    ring.set_password(secure_creds.SERVICE_NAME, secure_creds.DEXCOM_KEY, stored)
    assert secure_creds.load_dexcom_creds() is None


def test_tandem_session_longer_than_one_keychain_entry_round_trips(ring):
    cookies = {"tdcservices.tandemdiabetes.com": {"idsrv": "x" * 2500, "idsrv.session": "s"},
               "sso.tandemdiabetes.com": {"td_origin_country": "US"}}
    secure_creds.save_tandem_session("US", cookies, "e@x")
    assert all(len(v) <= secure_creds.CHUNK_CHARS for v in ring.items.values())
    got = secure_creds.load_tandem_session()
    assert got["cookies"] == cookies and got["email"] == "e@x" and got["region"] == "US"
    assert secure_creds.has_saved_creds() == {"dexcom": False, "tandem": True}


def test_shorter_session_leaves_no_old_parts_behind(ring):
    secure_creds.save_tandem_session("US", {"h.tandemdiabetes.com": {"a": "x" * 5000}})
    secure_creds.save_tandem_session("EU", {"h.tandemdiabetes.com": {"a": "y"}})
    assert secure_creds.load_tandem_session()["region"] == "EU"
    assert len([k for k in ring.items if k[1].startswith(secure_creds.TANDEM_SESSION_KEY)]) == 2


def test_session_with_a_missing_part_reads_as_signed_out(ring):
    secure_creds.save_tandem_session("US", {"h.tandemdiabetes.com": {"a": "x" * 3000}})
    del ring.items[(secure_creds.SERVICE_NAME, secure_creds.TANDEM_SESSION_KEY + ".1")]
    assert secure_creds.load_tandem_session() is None


def test_forget_all_removes_the_session_too(ring):
    secure_creds.save_tandem_session("US", {"h.tandemdiabetes.com": {"a": "x" * 3000}})
    secure_creds.save_dexcom_creds("u", "p")
    assert secure_creds.forget_all() is True
    assert ring.items == {}


def test_signing_out_of_tandem_keeps_dexcom(ring):
    secure_creds.save_tandem_session("US", {"h.tandemdiabetes.com": {"a": "b"}})
    secure_creds.save_tandem_creds("e@x", "pw")
    secure_creds.save_dexcom_creds("u", "p")
    secure_creds.clear_tandem()
    assert secure_creds.has_saved_creds() == {"dexcom": True, "tandem": False}
