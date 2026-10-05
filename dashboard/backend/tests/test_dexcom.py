from datetime import datetime, timezone, timedelta
from types import SimpleNamespace

import pytest
from pydexcom.errors import AccountError, AccountErrorEnum

import dexcom_client as dc
from errors import AuthError


def reading(dt, value=120):
    return SimpleNamespace(value=value, datetime=dt)


def test_reading_without_time_is_dropped_not_stamped_now():
    r = reading(None)
    assert dc.reading_to_dict(r) is None


def test_timestamps_normalized_to_utc():
    est = timezone(timedelta(hours=-5))
    d = dc.reading_to_dict(reading(datetime(2026, 11, 1, 1, 30, tzinfo=est)))
    assert d["timestamp"] == "2026-11-01T06:30:00+00:00"


def test_timeout_added_to_every_pydexcom_request(monkeypatch):
    calls = []

    class Session:
        def request(self, *a, **kw):
            calls.append(kw)

    # the base _get_session signs in; stand in a request on the same session
    monkeypatch.setattr(dc.Dexcom, "_get_session", lambda self: self._session.request("POST", "x"))
    obj = dc._TimeoutDexcom.__new__(dc._TimeoutDexcom)
    obj._session = Session()
    obj._get_session()
    obj._get_session()
    assert calls == [{"timeout": dc.REQUEST_TIMEOUT}] * 2


def test_rejected_password_is_auth_error(monkeypatch):
    poller = dc.DexcomPoller("u", "p")

    def boom():
        raise AccountError(AccountErrorEnum.FAILED_AUTHENTICATION)

    monkeypatch.setattr(poller, "_create_dexcom", boom)
    import asyncio
    with pytest.raises(AuthError, match="Incorrect Dexcom"):
        asyncio.run(poller.test_connection())


def test_rejected_password_is_retried_twice_then_polling_stops(monkeypatch):
    import asyncio

    poller = dc.DexcomPoller("u", "p")
    sign_ins = []

    def rejected():
        sign_ins.append(1)
        raise AccountError(AccountErrorEnum.FAILED_AUTHENTICATION)

    monkeypatch.setattr(poller, "_create_dexcom", rejected)
    slept = []

    async def fake_sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(dc.asyncio, "sleep", fake_sleep)
    poller._running = True
    asyncio.run(asyncio.wait_for(poller._poll_loop(), 1))
    assert len(sign_ins) == 1 + len(dc.AUTH_RETRY_DELAYS)
    assert poller.auth_rejected and not poller._running
    # each retry waits its delay (less the poll sleep that follows), then the poll sleep
    waits = [a + b for a, b in zip(slept[0::2], slept[1::2])]
    assert waits == list(dc.AUTH_RETRY_DELAYS)


def test_successful_sign_in_clears_the_rejection(monkeypatch):
    import asyncio

    poller = dc.DexcomPoller("u", "p")
    attempts = []

    class Share:
        def get_current_glucose_reading(self):
            poller._running = False
            return None

    def flaky():
        attempts.append(1)
        if len(attempts) == 1:
            raise AccountError(AccountErrorEnum.MAX_ATTEMPTS)
        return Share()

    async def fake_sleep(seconds):
        pass

    monkeypatch.setattr(poller, "_create_dexcom", flaky)
    monkeypatch.setattr(dc.asyncio, "sleep", fake_sleep)
    poller._running = True
    asyncio.run(asyncio.wait_for(poller._poll_loop(), 1))
    assert len(attempts) == 2 and not poller.auth_rejected
