"""keychain storage, against an in-memory keyring backend."""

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


def test_unreadable_keychain_reads_as_nothing_saved(ring, monkeypatch):
    def locked(*_):
        raise KeyringError("keychain locked")

    monkeypatch.setattr(ring, "get_password", locked)
    assert secure_creds.load_tandem_creds() is None


@pytest.mark.parametrize("stored", ['["u", "p"]', '{"username": "u"}', '{"username": "u", "password": 5}', "null"])
def test_malformed_entry_reads_as_nothing_saved(ring, stored):
    ring.set_password(secure_creds.SERVICE_NAME, secure_creds.DEXCOM_KEY, stored)
    assert secure_creds.load_dexcom_creds() is None
