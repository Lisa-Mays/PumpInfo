"""the microsoft store build's encrypted credentials file. dpapi is windows
only, so off windows the encryption is swapped for a reversible stand-in;
the real round trip runs on windows."""

import sys

import keyring
import pytest
from keyring.backend import KeyringBackend

import secure_creds

MARK = b"PROTECTED:"


def fake_protect(data: bytes) -> bytes:
    return MARK + bytes(b ^ 0x5A for b in data)


def fake_unprotect(data: bytes) -> bytes:
    if not data.startswith(MARK):
        raise OSError("not ours")
    return bytes(b ^ 0x5A for b in data[len(MARK):])


class UntouchableKeyring(KeyringBackend):
    """fails the test if the file store ever reaches the keychain."""
    priority = 1

    def get_password(self, service, username):
        raise AssertionError("keychain read")

    def set_password(self, service, username, password):
        raise AssertionError("keychain write")

    def delete_password(self, service, username):
        raise AssertionError("keychain delete")


@pytest.fixture
def vault(tmp_path, monkeypatch):
    monkeypatch.setenv(secure_creds.STORE_ENV, "file")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    if sys.platform != "win32":
        monkeypatch.setattr(secure_creds, "_protect", fake_protect)
        monkeypatch.setattr(secure_creds, "_unprotect", fake_unprotect)
    previous = keyring.get_keyring()
    keyring.set_keyring(UntouchableKeyring())
    secure_creds._reset_store()
    yield secure_creds.vault_path()
    keyring.set_keyring(previous)
    secure_creds._reset_store()


def test_package_check_picks_the_file(vault):
    assert secure_creds.store_name() == "file"
    assert vault.parent.name == "PumpDash" and vault.name == "credentials.bin"


def test_keychain_unless_packaged(monkeypatch):
    monkeypatch.delenv(secure_creds.STORE_ENV, raising=False)
    monkeypatch.setattr(secure_creds, "_packaged", lambda: False)
    secure_creds._reset_store()
    try:
        assert secure_creds.store_name() == "keychain"
        monkeypatch.setattr(secure_creds, "_packaged", lambda: True)
        secure_creds._reset_store()
        assert secure_creds.store_name() == "file"
        monkeypatch.setenv(secure_creds.STORE_ENV, "keychain")
        secure_creds._reset_store()
        assert secure_creds.store_name() == "keychain"
    finally:
        secure_creds._reset_store()


def test_nothing_saved_on_a_new_install(vault):
    assert not vault.exists()
    assert secure_creds.has_saved_creds() == {"dexcom": False, "tandem": False}
    assert secure_creds.forget_all() is True


def test_round_trip_and_clear(vault):
    secure_creds.save_dexcom_creds("u", "secret-pw", "ous")
    assert secure_creds.load_dexcom_creds() == {"username": "u", "password": "secret-pw", "region": "ous"}
    assert vault.exists()
    secure_creds.clear_all()
    assert secure_creds.has_saved_creds() == {"dexcom": False, "tandem": False}
    # the last entry gone takes the file with it
    assert not vault.exists()


def test_file_is_encrypted(vault):
    secure_creds.save_dexcom_creds("someone@example.com", "secret-pw")
    raw = vault.read_bytes()
    assert b"secret-pw" not in raw and b"someone@example.com" not in raw


def test_long_session_is_kept_whole(vault):
    cookies = {"tdcservices.tandemdiabetes.com": {"idsrv": "x" * 5000, "idsrv.session": "s"},
               "sso.tandemdiabetes.com": {"td_origin_country": "US"}}
    secure_creds.save_tandem_session("US", cookies, "e@x")
    got = secure_creds.load_tandem_session()
    assert got["cookies"] == cookies and got["email"] == "e@x" and got["region"] == "US"
    items = secure_creds._store()._read()
    assert set(items) == {secure_creds.TANDEM_SESSION_KEY, secure_creds.TANDEM_SESSION_KEY + ".0"}


def test_signing_out_of_tandem_keeps_dexcom(vault):
    secure_creds.save_tandem_session("US", {"h.tandemdiabetes.com": {"a": "b"}})
    secure_creds.save_dexcom_creds("u", "p")
    secure_creds.clear_tandem()
    assert secure_creds.has_saved_creds() == {"dexcom": True, "tandem": False}


def test_forget_all_removes_the_file(vault):
    secure_creds.save_tandem_session("US", {"h.tandemdiabetes.com": {"a": "x" * 3000}})
    secure_creds.save_dexcom_creds("u", "p")
    assert secure_creds.forget_all() is True
    assert not vault.exists()
    assert secure_creds.has_saved_creds() == {"dexcom": False, "tandem": False}


def test_undecryptable_file_reads_as_signed_out_and_is_replaced(vault):
    vault.parent.mkdir(parents=True, exist_ok=True)
    vault.write_bytes(b"garbage from another windows user")
    assert secure_creds.load_dexcom_creds() is None
    secure_creds.save_dexcom_creds("u", "p")
    assert secure_creds.load_dexcom_creds()["username"] == "u"


def test_unreadable_file_is_never_overwritten(vault, monkeypatch):
    secure_creds.save_dexcom_creds("u", "p")
    before = vault.read_bytes()

    def locked(self):
        raise PermissionError("in use")

    with monkeypatch.context() as m:
        m.setattr(type(vault), "read_bytes", locked)
        assert secure_creds.load_dexcom_creds() is None
        with pytest.raises(PermissionError):
            secure_creds.save_tandem_session("US", {"h.tandemdiabetes.com": {"a": "b"}})
    assert vault.read_bytes() == before


def test_no_temp_file_left_behind(vault):
    secure_creds.save_dexcom_creds("u", "p")
    assert [p.name for p in vault.parent.iterdir()] == ["credentials.bin"]


@pytest.mark.skipif(sys.platform != "win32", reason="dpapi is windows only")
def test_dpapi_round_trip():
    data = b"\x00pumpdash\xff" * 50
    protected = secure_creds._protect(data)
    assert protected != data
    assert secure_creds._unprotect(protected) == data


def test_removal_hint_names_the_right_place(vault, monkeypatch):
    assert "uninstall" in secure_creds.removal_hint()
    monkeypatch.setenv(secure_creds.STORE_ENV, "keychain")
    secure_creds._reset_store()
    assert "Credential Manager" in secure_creds.removal_hint()
