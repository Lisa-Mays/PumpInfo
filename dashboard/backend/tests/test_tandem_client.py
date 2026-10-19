"""auth renewal and the incremental event cache, against a fake tandem."""

import email.utils
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest
import requests

import tandem_client as tc
from errors import AuthError
from fake_tandem import FakeTandem, Resp, expire_token, manager

PUMPER = f"{tc.SRC}/api/reports/bff/pumper/P1"


def window():
    now = datetime.now(timezone.utc)
    return (now - timedelta(days=7)).strftime("%Y-%m-%d"), (now + timedelta(days=1)).strftime("%Y-%m-%d")


def lookback_date():
    return (datetime.now(timezone.utc) - timedelta(days=tc.CGM_SESSION_LOOKBACK_DAYS)).strftime("%Y-%m-%d")


# --- auth ---

def test_login_then_valid_token_reused_without_traffic():
    f = FakeTandem()
    m = manager(f)
    m.authenticate()
    assert f.counts == {"login": 1, "authorize": 1, "token": 1, "jwks": 1}
    assert m.pumper_id == "P1"
    f.counts.clear()
    m._authorized_get(PUMPER)
    assert f.counts == {"pumper": 1}


def test_expired_token_renewed_from_sso_session_without_password():
    f = FakeTandem()
    m = manager(f)
    m.authenticate()
    expire_token(m)
    f.counts.clear()
    m._authorized_get(PUMPER)
    assert f.counts == {"authorize": 1, "token": 1, "pumper": 1}  # no login, no 401, jwks cached


def test_expired_sso_session_falls_back_to_password_login():
    f = FakeTandem()
    m = manager(f)
    m.authenticate()
    f.session_valid = False
    expire_token(m)
    f.counts.clear()
    m._authorized_get(PUMPER)
    assert f.counts == {"authorize": 2, "login_page": 1, "login": 1, "token": 1, "pumper": 1}


def test_revoked_token_gets_one_forced_renewal():
    f = FakeTandem()
    m = manager(f)
    m.authenticate()
    f.valid_access.clear()
    f.counts.clear()
    m._authorized_get(PUMPER)
    assert f.counts == {"api_401": 1, "authorize": 1, "token": 1, "pumper": 1}


def test_wrong_password_is_an_auth_error():
    with pytest.raises(AuthError):
        manager(FakeTandem(), password="nope").authenticate()


def test_rejected_password_is_resent_only_on_the_retry_schedule(monkeypatch):
    f = FakeTandem()
    m = manager(f, password="changed-elsewhere")
    clock = [1000.0]
    monkeypatch.setattr(tc.time, "monotonic", lambda: clock[0])
    for _ in range(5):
        with pytest.raises(AuthError):
            m.authenticate()
    assert f.counts["login"] == 1 and m.auth_rejected
    for delay in tc.AUTH_RETRY_DELAYS:
        clock[0] += delay + 1
        for _ in range(3):
            with pytest.raises(AuthError):
                m.authenticate()
    assert f.counts["login"] == 1 + len(tc.AUTH_RETRY_DELAYS)
    assert m.auth_retry_at is None  # given up
    clock[0] += 10 * 24 * 3600
    with pytest.raises(AuthError):
        m.authenticate()
    assert f.counts["login"] == 1 + len(tc.AUTH_RETRY_DELAYS)


def test_sign_in_that_works_on_retry_clears_the_rejection(monkeypatch):
    f = FakeTandem()
    m = manager(f, password="changed-elsewhere")
    clock = [1000.0]
    monkeypatch.setattr(tc.time, "monotonic", lambda: clock[0])
    with pytest.raises(AuthError):
        m.authenticate()
    m.password = "pw"  # changed back, say
    clock[0] += tc.AUTH_RETRY_DELAYS[0] + 1
    m.authenticate()
    assert not m.auth_rejected


def test_sign_in_outage_is_not_reported_as_a_bad_password():
    f = FakeTandem()
    real_get = f.get

    def outage(url, **kw):
        if url.startswith(tc.AUTH):
            return Resp(302, headers={"Location": tc.REDIR + "?error=temporarily_unavailable"})
        return real_get(url, **kw)

    f.get = outage
    with pytest.raises(ConnectionError) as e:
        manager(f).authenticate()
    assert not isinstance(e.value, AuthError)


# --- event cache ---

@pytest.fixture
def stocked():
    f = FakeTandem()
    now = datetime.now().replace(microsecond=0)
    f.add_stream(now - timedelta(days=13), now - timedelta(minutes=30))
    f.add(394, now - timedelta(days=9), cgmTimestamp=1)
    f.add(33, now - timedelta(days=2), insulinVolume=180)
    f.renumber()
    m = manager(f)
    m.authenticate()
    return f, m, now


def manager_full(f, mn, mx):
    fresh = manager(f)
    fresh.authenticate()
    return fresh.fetch_pump_events(mn, mx)


def upload(f, start, end, extra=()):
    mark = len(f.events)
    f.add_stream(start, end)
    for code, t, props in extra:
        f.add(code, t, **props)
    f.renumber(mark)


def test_first_pull_is_full_and_reaches_back_for_sensor_sessions(stocked):
    f, m, _ = stocked
    events = m.fetch_pump_events(*window())
    assert f.counts["pump_logs"] == 1
    assert f.ranges[0][0][:10] == lookback_date()
    assert any(e["name"] == "LID_CGM_SESSION_STARTED" for e in events)
    assert all(e["name"] != "LID_CARTRIDGE_FILLED" or e["timestamp"] >= window()[0] for e in events)


def test_incremental_pull_matches_a_full_pull(stocked):
    f, m, now = stocked
    mn, mx = window()
    m.fetch_pump_events(mn, mx)
    newest_cached = datetime.fromisoformat(f.events[-1]["pumpDateTime"])
    upload(f, now - timedelta(minutes=30), now + timedelta(minutes=30),
           [(20, now + timedelta(minutes=10), {"bolusId": 7, "insulinDelivered": 1.5, "completionStatus": 3})])
    f.ranges.clear()
    incremental = m.fetch_pump_events(mn, mx)
    assert datetime.fromisoformat(f.ranges[0][0]) == newest_cached - tc.INCREMENTAL_OVERLAP
    served = sum(1 for e in f.events if f.ranges[0][0] <= e["pumpDateTime"] <= f.ranges[0][1])
    assert served < len(f.events) / 20

    fresh = manager(f)
    fresh.authenticate()
    full = fresh.fetch_pump_events(mn, mx)
    def key(evs):
        return sorted((e["seqNum"], e["name"]) for e in evs)

    assert key(incremental) == key(full)


def test_nothing_new_right_after_a_full_pull_does_not_repeat_it(stocked):
    f, m, _ = stocked
    mn, mx = window()
    m.fetch_pump_events(mn, mx)
    f.counts.clear()
    m.fetch_pump_events(mn, mx)
    assert f.counts["pump_logs"] == 1  # incremental only


def test_nothing_new_with_a_stale_cache_resyncs(stocked):
    f, m, _ = stocked
    mn, mx = window()
    m.fetch_pump_events(mn, mx)
    m._last_full_fetch = time.time() - tc.MIN_FULL_PULL_GAP_SECONDS - 1
    f.ranges.clear()
    m.fetch_pump_events(mn, mx)
    assert len(f.ranges) == 2 and f.ranges[1][0][:10] == lookback_date()


def test_pump_clock_change_event_resyncs_at_once(stocked):
    f, m, now = stocked
    mn, mx = window()
    m.fetch_pump_events(mn, mx)
    upload(f, now - timedelta(minutes=30), now + timedelta(minutes=30),
           [(13, now, {"timePrior": 1, "timeAfter": 2})])
    f.ranges.clear()
    m.fetch_pump_events(mn, mx)
    assert len(f.ranges) == 2 and f.ranges[1][0][:10] == lookback_date()


def test_pump_clock_set_back_keeps_events_logged_before_the_window():
    # travel west: the pump is set back 3 h. the first events on the new clock
    # fall before the incremental window, which is anchored on the old clock
    f = FakeTandem()
    t = datetime.now().replace(microsecond=0) - timedelta(hours=1)
    f.add_stream(t - timedelta(days=3), t)
    f.add(33, t - timedelta(days=1), insulinVolume=200)
    f.renumber()
    m = manager(f)
    m.authenticate()
    mn, mx = window()
    m.fetch_pump_events(mn, mx)

    f.clock_offset = timedelta(hours=-3)
    new_clock = t - timedelta(hours=3) + timedelta(minutes=10)
    f.add(13, new_clock, timePrior=1, timeAfter=2)
    f.add(64, new_clock + timedelta(minutes=19), bolusId=77, carbAmount=60)
    f.add(20, new_clock + timedelta(minutes=20), bolusId=77, insulinDelivered=5.0, completionStatus=3)
    f.add_stream(new_clock + timedelta(minutes=25), new_clock + timedelta(minutes=80))

    events = m.fetch_pump_events(mn, mx)
    assert any(e["name"] == "LID_BOLUS_COMPLETED" and e.get("bolusid") == 77 for e in events)
    state = m.extract_pump_state(events, meta={})
    assert state["insulinRemaining"] == m.extract_pump_state(manager_full(f, mn, mx), meta={})["insulinRemaining"]


def test_pump_change_forces_full_pull(stocked):
    f, m, now = stocked
    mn, mx = window()
    m.fetch_pump_events(mn, mx)
    upload(f, now - timedelta(minutes=30), now + timedelta(minutes=30))
    m.device_id = f.device = "dev-2"
    f.ranges.clear()
    m.fetch_pump_events(mn, mx)
    assert f.ranges[0][0][:10] == lookback_date()


def test_concurrent_cold_fetches_share_one_pull(stocked):
    f, m, _ = stocked
    f.counts.clear()
    results = []
    threads = [threading.Thread(target=lambda: results.append(m.get_latest_pump_data())) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert f.counts["pump_logs"] == 1 and all(results)


def test_failed_cold_fetch_is_not_retried_immediately():
    f = FakeTandem()  # no events: the pull returns nothing
    m = manager(f)
    m.authenticate()
    assert m.get_latest_pump_data() is None
    f.counts.clear()
    assert m.get_latest_pump_data() is None
    assert "pump_logs" not in f.counts


def test_state_reads_never_wait_on_a_slow_login():
    f = FakeTandem()
    m = manager(f)
    m.authenticate()
    started = threading.Event()

    def slow_login():
        with m._lock:
            started.set()
            time.sleep(1.0)

    t = threading.Thread(target=slow_login)
    t.start()
    started.wait()
    t0 = time.monotonic()
    m.cached_pump_state()
    assert time.monotonic() - t0 < 0.1
    t.join()


def test_estimate_from_a_real_fetch_with_an_offset_pump_clock():
    from pump_estimator import estimate_pump_state

    # pump on eastern daylight time, its clock 2.4 minutes slow
    f = FakeTandem()
    f.clock_offset = timedelta(hours=-4, minutes=-2, seconds=-24)
    utc_now = datetime.now(timezone.utc).replace(microsecond=0)
    pump_now = utc_now.replace(tzinfo=None) + f.clock_offset
    f.add_stream(pump_now - timedelta(days=1), pump_now - timedelta(minutes=25))
    f.renumber()
    m = manager(f)
    m.authenticate()
    state = m.extract_pump_state(m.fetch_pump_events(*window()), meta={})
    out = estimate_pump_state(state, utc_now)
    # the newest snapshot is 25-30 minutes old in real time, whatever the clocks say
    assert 25 <= out["dataAgeMinutes"] <= 30


def test_renewal_reads_the_code_from_the_redirect_without_loading_the_web_app():
    # the fake fails the test on any GET to REDIR, the tandem web app page
    f = FakeTandem()
    m = manager(f)
    m.authenticate()
    expire_token(m)
    f.counts.clear()
    m.authenticate()
    assert f.counts == {"authorize": 1, "token": 1}


def test_connect_then_cold_fetch_reads_the_profile_once(stocked):
    f, m, _ = stocked
    f.counts.clear()
    assert m.fetch_metadata()  # what connect() does
    assert m.get_latest_pump_data()  # the cold fetch right after
    assert f.counts == {"pumper": 1, "pump_logs": 1}


# --- backoff ---

@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(tc.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(tc, "BACKOFF_JITTER", 0.0)
    return now


def test_failing_endpoint_backs_off_and_is_not_asked_meanwhile(stocked, clock):
    f, m, _ = stocked
    f.fail["pump_logs"] = Resp(400, {"detail": "Unrecognized key"})
    mn, mx = window()
    waits = []
    for _ in range(6):
        assert m.fetch_pump_events(mn, mx) is None
        waits.append(round(m.retry_after()))
        f.counts.clear()
        assert m.fetch_pump_events(mn, mx) is None  # inside the pause: nothing sent
        assert "pump_logs" not in f.counts
        clock[0] += m.retry_after() + 1
    assert waits == [180, 360, 720, 1440, 1800, 1800]

    f.fail.clear()
    assert m.fetch_pump_events(mn, mx)
    assert m.retry_after() == 0


def test_rate_limit_pauses_every_endpoint_for_its_retry_after(stocked, clock):
    f, m, _ = stocked
    f.fail["pumper"] = Resp(429, headers={"Retry-After": "3600"})
    assert m.fetch_metadata() is None
    assert m.retry_after() >= 3600
    f.fail.clear()
    f.counts.clear()
    expire_token(m)
    assert m.fetch_metadata() is None
    assert m.fetch_pump_events(*window()) is None
    assert f.counts == {}  # not even a token renewal
    clock[0] += 3601
    assert m.fetch_metadata() is not None


def test_retry_after_accepts_seconds_or_a_date():
    when = email.utils.format_datetime(datetime.now(timezone.utc) + timedelta(minutes=10), usegmt=True)
    assert 590 <= tc._retry_after_seconds(Resp(429, headers={"Retry-After": when})) <= 600
    assert tc._retry_after_seconds(Resp(429, headers={"Retry-After": "120"})) == 120
    assert tc._retry_after_seconds(Resp(429)) == 0


def test_refused_even_with_a_fresh_token_backs_off(stocked, clock):
    # a waf block, not an expired token: one renewal, then a pause
    f, m, _ = stocked
    f.fail["pumper"] = Resp(403, {"error": "blocked"})
    f.counts.clear()
    assert m.fetch_metadata() is None
    assert f.counts == {"pumper": 2, "authorize": 1, "token": 1}
    f.counts.clear()
    assert m.fetch_metadata() is None
    assert f.counts == {}
    assert m.retry_after() >= tc.BACKOFF_BASE_SECONDS


def test_sign_in_outage_holds_back_the_password(stocked, clock):
    f, m, _ = stocked
    f.fail["login"] = Resp(503)
    f.session_valid = False
    expire_token(m)
    f.counts.clear()
    for _ in range(5):
        assert m.fetch_metadata() is None
    assert f.counts == {"authorize": 1, "login_page": 1, "login": 1}


def test_read_timeout_backs_off(stocked, clock):
    f, m, _ = stocked

    def slow(url, **kw):
        raise requests.exceptions.ReadTimeout("no answer")

    f.get = slow
    assert m.fetch_metadata() is None
    assert m.retry_after() >= tc.BACKOFF_BASE_SECONDS


def test_network_down_is_not_counted_against_tandem(stocked, clock):
    f, m, _ = stocked

    def offline(url, **kw):
        raise requests.exceptions.ConnectionError("name resolution failed")

    f.get = offline
    assert m.fetch_metadata() is None
    assert m.retry_after() == 0


# --- sign-in on tandem's own page ---

from fake_tandem import session_manager  # noqa: E402


def test_sign_in_flow_describes_the_page_and_keeps_the_verifier():
    flow = tc.start_sign_in("US")
    assert flow["authorizeUrl"].startswith(tc.AUTH + "?client_id=" + tc.CID)
    assert "state=" + flow["state"] in flow["authorizeUrl"]
    assert "offline_access" not in flow["authorizeUrl"]
    assert flow["redirectUri"] == tc.REDIR
    assert flow["sourceHost"] == "source.tandemdiabetes.com"
    assert flow["countryCookie"]["value"] == "US"
    assert len(flow["verifier"]) > 40
    eu = tc.start_sign_in("eu")
    assert eu["region"] == "EU" and eu["authorizeUrl"].startswith(tc.REGIONS["EU"].authorize)
    assert eu["countryCookie"]["value"] == "GB"
    assert tc.start_sign_in("nowhere")["region"] == "US"


def test_cookies_from_the_sign_in_window_are_kept_by_host():
    got = tc.cookies_from_headers({
        tc.AUTH: "idsrv=S1; idsrv.session=X; empty=",
        "https://sso.tandemdiabetes.com/": [{"name": "td_origin_country", "value": "US"}, {"name": "", "value": "x"}],
        "not a url": "a=b",
    })
    assert got == {"tdcservices.tandemdiabetes.com": {"idsrv": "S1", "idsrv.session": "X"},
                   "sso.tandemdiabetes.com": {"td_origin_country": "US"}}


def test_code_from_the_page_signs_in_and_keeps_the_session():
    f = FakeTandem()
    saved = []
    m = session_manager(f, on_session=saved.append)
    m.complete_sign_in("C1", "verifier")
    assert m.pumper_id == "P1" and not m.auth_rejected
    assert saved == [{"tdcservices.tandemdiabetes.com": {"idsrv": "S1"}}]
    f.counts.clear()
    m._authorized_get(PUMPER)
    assert f.counts == {"pumper": 1}


def test_saved_session_renews_without_any_password():
    f = FakeTandem()
    m = session_manager(f)
    m.authenticate()  # a fresh launch: no token yet, only the session
    assert f.counts == {"authorize": 1, "token": 1, "jwks": 1}
    expire_token(m)
    f.counts.clear()
    m._authorized_get(PUMPER)
    assert f.counts == {"authorize": 1, "token": 1, "pumper": 1}
    assert "login" not in f.counts


def test_ended_session_needs_a_new_sign_in_and_stops_retrying():
    f = FakeTandem()
    m = session_manager(f)
    m.authenticate()
    f.live_sessions.clear()  # tandem ended the session
    expire_token(m)
    with pytest.raises(AuthError) as e:
        m.authenticate()
    assert str(e.value) == tc.SESSION_ENDED_MESSAGE
    assert m.auth_rejected and m.auth_retry_at is None


def test_requests_say_they_come_from_pumpdash():
    f = FakeTandem()
    m = session_manager(f)
    m.authenticate()
    assert f.user_agents and all(ua.startswith("PumpDash/") for ua in f.user_agents)


def test_password_login_from_an_older_version_hands_over_its_session():
    f = FakeTandem()
    saved = []
    m = manager(f)
    m._on_session = saved.append
    f.cookies.set("idsrv", "S9", domain="tdcservices.tandemdiabetes.com", path="/")
    f.live_sessions.add("S9")
    m.authenticate()
    assert saved == [{"tdcservices.tandemdiabetes.com": {"idsrv": "S9"}}]


def test_eu_data_comes_from_the_eu_source():
    m = tc.TandemManager(region="EU")
    assert m.region.source == "https://source.eu.tandemdiabetes.com"
    assert tc._endpoint_kind("https://source.eu.tandemdiabetes.com/api/reports/bff/pump-logs/x") == "events"
    assert tc._endpoint_kind("https://source.eu.tandemdiabetes.com/api/reports/bff/pumper/P1") == "profile"


def test_a_closed_manager_keeps_no_session():
    # a renewal still running when the user signs out must not save the session back
    f = FakeTandem()
    saved = []
    m = session_manager(f, on_session=saved.append)
    m.close()
    expire_token(m)
    f.cookies.set("idsrv", "S2", domain="tdcservices.tandemdiabetes.com", path="/")
    f.live_sessions.add("S2")
    m.authenticate()
    assert saved == []
