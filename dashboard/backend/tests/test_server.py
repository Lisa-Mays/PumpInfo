"""the local api guard and pump payload handling, in demo mode."""

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketDenialResponse
from starlette.websockets import WebSocketDisconnect

import server

APP = "http://tauri.localhost"
HOST = {"Host": "127.0.0.1:8765"}


@pytest.fixture(scope="module")
def client():
    with TestClient(server.app, base_url="http://127.0.0.1:8765") as c:
        yield c


@pytest.mark.parametrize("origin", ["tauri://localhost", "http://tauri.localhost", "https://tauri.localhost"])
def test_app_origins_allowed(client, origin):
    assert client.get("/health", headers={"Origin": origin}).status_code == 200


def test_no_origin_allowed_for_the_shells_own_calls(client):
    assert client.get("/health").status_code == 200


@pytest.mark.parametrize("method,path", [("get", "/health"), ("get", "/tandem/patterns"),
                                         ("post", "/dexcom/disconnect"), ("post", "/shutdown")])
def test_foreign_origin_refused(client, method, path):
    resp = getattr(client, method)(path, headers={"Origin": "https://evil.example"})
    assert resp.status_code == 403


def test_cross_site_request_without_origin_refused(client):
    # what an <img src="http://127.0.0.1:8765/..."> sends
    assert client.get("/tandem/patterns", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403


def test_dns_rebinding_host_refused(client):
    assert client.get("/health", headers={"Host": "rebind.evil.example:8765"}).status_code == 400


def test_websocket_streams_to_the_app(client):
    with client.websocket_connect("/ws", headers={"Origin": APP, **HOST}) as ws:
        assert ws.receive_json()["type"] == "glucose_update"
        assert ws.receive_json()["type"] == "pump_update"


@pytest.mark.parametrize("headers", [{"Origin": "https://evil.example", **HOST},
                                     {"Origin": APP, "Host": "rebind.evil.example:8765"}])
def test_websocket_refused_to_other_sites(client, headers):
    # refused before accept: an http 403/400 on a real server, a 1008 close here
    with pytest.raises((WebSocketDenialResponse, WebSocketDisconnect)):
        with client.websocket_connect("/ws", headers=headers):
            pass


def test_debug_endpoints_not_exposed(client):
    for path in ("/tandem/debug", "/tandem/cgm-debug", "/tandem/test-fetch", "/dexcom/current", "/log"):
        assert client.get(path).status_code == 404


def test_bad_region_rejected(client):
    body = {"username": "u", "password": "p", "region": "mars"}
    assert client.post("/dexcom/connect", json=body).status_code == 422


def test_log_redacts_secrets():
    fmt = server._RedactingFormatter("%(message)s")
    import logging
    rec = logging.LogRecord("x", logging.WARNING, "", 0,
                            "POST /Read?sessionId=1ef04e87-2eb0&minutes=10 and /auth/callback?code=SECRET&state=x", None, None)
    out = fmt.format(rec)
    assert "1ef04e87" not in out and "SECRET" not in out and "minutes=10" in out


def test_pump_payload_is_estimated_once(monkeypatch):
    calls = []

    class Pump:
        def estimate(self, raw):
            calls.append(raw)
            return {**raw, "iobEstimated": True}

    monkeypatch.setattr(server, "pump", Pump())
    raw = {"iob": 1.0}
    out = server._pump_payload(raw)
    assert out["iobEstimated"] and calls == [raw] and "iobEstimated" not in raw


def test_pump_payload_carries_the_learned_upload_interval(monkeypatch):
    class Pump:
        def estimate(self, raw):
            return dict(raw)

    class Poller:
        interval = None

        def learned_interval(self):
            return self.interval

    poller = Poller()
    monkeypatch.setattr(server, "pump", Pump())
    monkeypatch.setattr(server, "cgm", None)
    monkeypatch.setattr(server, "pump_poller", poller)
    assert "uploadIntervalMinutes" not in server._pump_payload({"iob": 1.0})
    poller.interval = 300.0
    assert server._pump_payload({"iob": 1.0})["uploadIntervalMinutes"] == 5.0
    poller.interval = 3612.0
    assert server._pump_payload({"iob": 1.0})["uploadIntervalMinutes"] == 60.2
    assert "uploadRhythmLearning" not in server._pump_payload({"iob": 1.0})
    poller.rhythm_learning = lambda: True
    assert server._pump_payload({"iob": 1.0})["uploadRhythmLearning"] is True


def test_tandem_disconnect_completes_when_close_fails(client, monkeypatch):
    class BrokenPump:
        def close(self):
            raise RuntimeError("session already gone")

    class Poller:
        stopped = False

        def stop(self):
            Poller.stopped = True

    monkeypatch.setattr(server, "pump", BrokenPump())
    monkeypatch.setattr(server, "pump_poller", Poller())
    assert client.post("/tandem/disconnect").status_code == 200
    assert server.pump is None and server.pump_poller is None and Poller.stopped


def test_startup_connect_retries_outages_but_not_a_rejected_password(monkeypatch):
    import asyncio
    from errors import AuthError

    slept = []

    async def fake_sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr(server.asyncio, "sleep", fake_sleep)

    attempts = []

    async def outage_then_ok():
        attempts.append(1)
        if len(attempts) < 4:
            raise ConnectionError("network not up yet")

    asyncio.run(server._connect_with_retry("Test", outage_then_ok))
    assert len(attempts) == 4 and slept == [30, 60, 120]

    rejected = []

    async def bad_password():
        rejected.append(1)
        raise AuthError("rejected")

    slept.clear()
    monkeypatch.setitem(server._startup_rejected, "tandem", False)
    asyncio.run(server._connect_with_retry("Tandem", bad_password))
    assert rejected == [1] and slept == []
    assert server._startup_rejected["tandem"]  # /health can say why there's no pump data


def test_demo_refresh_keeps_the_newest_simulated_upload():
    import asyncio
    from providers.demo import DemoPumpProvider

    sent = []

    async def broadcast(message):
        sent.append(message)

    provider = DemoPumpProvider()
    asyncio.run(provider.connect())
    poller = provider.create_poller(broadcast)
    fresh = {"iob": 9.9}
    asyncio.run(poller.broadcast({"type": "pump_update", "data": fresh}))
    assert provider.cached_state() is fresh and sent[-1]["data"] is fresh


def test_api_docs_not_exposed(client):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setattr(server, "API_TOKEN", "s3cret")
    return "s3cret"


def test_token_required_when_the_shell_sets_one(client, token):
    assert client.get("/health").status_code == 401
    assert client.get("/health", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.post("/shutdown", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/health", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_preflight_needs_no_token(client, token):
    resp = client.options("/health", headers={
        "Origin": APP, "Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "authorization",
    })
    assert resp.status_code == 200


def test_websocket_takes_the_token_as_a_subprotocol(client, token):
    with client.websocket_connect("/ws", headers={"Origin": APP, **HOST},
                                  subprotocols=["pumpdash", f"token.{token}"]) as ws:
        assert ws.accepted_subprotocol == "pumpdash"
        assert ws.receive_json()["type"] == "glucose_update"
    with pytest.raises((WebSocketDenialResponse, WebSocketDisconnect)):
        with client.websocket_connect("/ws", headers={"Origin": APP, **HOST}, subprotocols=["pumpdash", "token.nope"]):
            pass
    with pytest.raises((WebSocketDenialResponse, WebSocketDisconnect)):
        with client.websocket_connect("/ws", headers={"Origin": APP, **HOST}):
            pass


def test_demo_disconnect_leaves_the_keychain_alone(client, monkeypatch):
    cleared = []
    monkeypatch.setattr(server.secure_creds, "clear_all", lambda: cleared.append(1))
    assert client.delete("/credentials").status_code == 200
    assert cleared == []


def test_health_reports_a_rejected_password(client, monkeypatch):
    class Rejected:
        auth_rejected = True

    monkeypatch.setattr(server, "cgm", Rejected())
    assert client.get("/health").json()["rejected"] == {"dexcom": True, "tandem": False}


def test_disconnect_cancels_a_pending_auto_connect(client, monkeypatch):
    class Task:
        cancelled = False

        def cancel(self):
            Task.cancelled = True

    monkeypatch.setitem(server._autoconnects, "dexcom", Task())
    assert client.post("/dexcom/disconnect").status_code == 200
    assert Task.cancelled and "dexcom" not in server._autoconnects


def test_failed_estimate_still_sends_the_pump_values(monkeypatch):
    class Pump:
        def estimate(self, raw):
            raise TypeError("can't compare offset-naive and offset-aware datetimes")

    monkeypatch.setattr(server, "pump", Pump())
    monkeypatch.setattr(server, "cgm", None)
    assert server._pump_payload({"iob": 1.0}) == {"iob": 1.0}


@pytest.mark.parametrize("how", ["app went away", "app asked"])
def test_backend_started_by_the_app_exits_cleanly(tmp_path, how):
    """with the app holding its stdin: an app that dies without asking leaves
    no backend holding the port, and /shutdown still exits with status 0"""
    import os
    import socket
    import subprocess
    import sys
    import time
    import urllib.request
    from pathlib import Path

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "APPDATA": str(tmp_path), "PUMPDASH_DEMO": "1", "PUMPDASH_TOKEN": "t"}
    proc = subprocess.Popen([sys.executable, "server.py", "--port", str(port)], cwd=Path(server.__file__).parent,
                            env=env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    auth = {"Authorization": "Bearer t"}
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/health", headers=auth), timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise AssertionError("backend did not start")
        if how == "app went away":
            proc.stdin.close()
        else:
            urllib.request.urlopen(urllib.request.Request(
                f"http://127.0.0.1:{port}/shutdown", method="POST", headers=auth), timeout=5)
        assert proc.wait(timeout=10) == 0, proc.stderr.read().decode(errors="replace")[-500:]
    finally:
        if proc.poll() is None:
            proc.kill()
        if not proc.stdin.closed:
            proc.stdin.close()
        proc.stderr.close()


def test_poller_starts_after_the_first_fetch(monkeypatch):
    """so its first check can reuse that fetch instead of repeating it"""
    import asyncio

    order = []

    class Poller:
        def start(self):
            order.append("poller")

        def stop(self):
            pass

    class Pump:
        async def get_latest_state(self):
            order.append("fetch")
            return None

        def create_poller(self, broadcast_fn):
            return Poller()

    monkeypatch.setattr(server, "pump", None)
    monkeypatch.setattr(server, "pump_poller", None)
    asyncio.run(server._activate_pump(Pump()))
    assert order == ["fetch", "poller"]


def test_health_lists_accounts_and_updates(client):
    body = client.get("/health").json()
    assert body["demo"] is True and body["demoForced"] is True
    assert set(body["accounts"]) == {"tandem", "dexcom"}
    assert body["updates"] == {}


def test_account_changes_are_refused_in_demo_mode(client):
    assert client.post("/tandem/auth/start", json={"region": "US"}).status_code == 409
    assert client.post("/tandem/signout").status_code == 409
    assert client.post("/dexcom/signout").status_code == 409
    assert client.post("/dexcom/connect", json={"username": "u", "password": "p"}).status_code == 409


def test_forced_demo_cannot_be_turned_off(client):
    assert client.post("/demo", json={"enabled": False}).json() == {"demo": True, "forced": True}


def test_delete_all_data_in_forced_demo_leaves_the_keychain_alone(client, monkeypatch):
    forgot = []
    monkeypatch.setattr(server.secure_creds, "forget_all", lambda: forgot.append(1) or True)
    server.DATA_DIR.mkdir(parents=True, exist_ok=True)
    stray = server.DATA_DIR / "tandem_upload_log.jsonl"
    stray.write_text("{}\n")
    body = client.delete("/data").json()
    assert body["status"] == "deleted" and forgot == []
    assert not stray.exists()
    assert server.pump is not None  # the demo comes straight back


def test_sign_in_on_tandems_page_end_to_end(client, monkeypatch):
    """start hands out the page without the verifier; complete exchanges the
    code with it, keeps the session and replaces any saved password"""
    saved, cleared, activated = [], [], []

    class Mgr:
        email = "e@x"

        def session_cookies(self):
            return {"tdcservices.tandemdiabetes.com": {"idsrv": "S1"}}

    class Provider:
        mgr = Mgr()
        email = "e@x"

        async def complete_sign_in(self, code, verifier):
            assert code == "C1" and verifier == flow_verifier[0]
            return {"lastUploadedAt": "x"}

    def create(demo, *a, **kw):
        assert not demo and kw["region"] == "US"
        assert kw["session"] == {"tdcservices.tandemdiabetes.com": {"idsrv": "S1"}}
        return Provider()

    async def activate(provider):
        activated.append(provider)

    monkeypatch.setattr(server, "_demo", False)
    monkeypatch.setattr(server, "create_pump_provider", create)
    monkeypatch.setattr(server, "_activate_pump", activate)
    monkeypatch.setattr(server.secure_creds, "save_tandem_session", lambda *a: saved.append(a))
    monkeypatch.setattr(server.secure_creds, "clear_tandem_creds", lambda: cleared.append(1))
    flow = client.post("/tandem/auth/start", json={"region": "US"}).json()
    assert "verifier" not in flow and flow["state"] in server._sign_ins
    flow_verifier = [server._sign_ins[flow["state"]]["verifier"]]
    resp = client.post("/tandem/auth/complete", json={
        "state": flow["state"], "code": "C1", "cookies": {flow["cookieUrls"][0]: "idsrv=S1"}})
    assert resp.status_code == 200 and resp.json()["email"] == "e@x"
    assert saved and saved[0][0] == "US" and cleared == [1] and len(activated) == 1
    assert server._accounts["tandem"] == {"email": "e@x", "region": "US"}
    # the same sign-in can't be completed twice
    again = client.post("/tandem/auth/complete", json={"state": flow["state"], "code": "C1"})
    assert again.status_code == 400
    server._accounts["tandem"] = None


def test_a_session_from_before_a_sign_out_is_never_saved(monkeypatch):
    saved = []
    monkeypatch.setattr(server.secure_creds, "save_tandem_session", lambda *a: saved.append(a))

    class Mgr:
        email = "e@x"
        password = None
        _on_session = None

    class Provider:
        mgr = Mgr()

    p = Provider()
    server._keep_session(p, "US")
    p.mgr._on_session({"h": {"a": "b"}})
    assert len(saved) == 1
    server._forget_sessions()
    p.mgr._on_session({"h": {"a": "c"}})
    assert len(saved) == 1
    server._accounts["tandem"] = None
