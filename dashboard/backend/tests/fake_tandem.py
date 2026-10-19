"""in-memory stand-in for tdcservices (login) and source.tandemdiabetes.com
(bff api), behaving the way the live service does: pump-logs rejects an
eventIds parameter and filters its date bounds on naive pump-local time."""

import json
import time
import urllib.parse
from datetime import datetime, timedelta

import jwt
import requests
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

import tandem_client as tc

_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_PUB = json.loads(RSAAlgorithm.to_jwk(_KEY.public_key()))
_PUB.update({"kid": "K1", "use": "sig", "alg": "RS256"})


LOGIN_PAGE = "https://tdcservices.tandemdiabetes.com/accounts/login"


class Resp:
    def __init__(self, status=200, body=None, url=None, headers=None):
        self.status_code = status
        self._body = body
        self.url = url
        self.headers = headers or {}
        self.text = json.dumps(body) if body is not None else ""

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            err = requests.HTTPError(str(self.status_code))
            err.response = self
            raise err


class FakeTandem:
    def __init__(self, token_ttl=1800):
        self.token_ttl = token_ttl
        self.counts: dict = {}
        self.ranges: list = []  # (start, end) of each pump-logs request
        self.events: list = []
        self.seq = 1000
        self.device = "dev-1"
        self.valid_access: set = set()
        self.session_valid = False
        # sign-in sessions from tandem's own page, by cookie value; the
        # manager's cookies live in this jar once it is the session
        self.live_sessions: set = set()
        self.cookies = requests.cookies.RequestsCookieJar()
        self.user_agents: list = []
        # pump clock minus utc; estimatedDateTime is the event's real utc time
        self.clock_offset = timedelta(0)
        # counts key -> Resp served instead of the normal answer, while set
        self.fail: dict = {}

    def hit(self, key):
        self.counts[key] = self.counts.get(key, 0) + 1
        return self.fail.get(key)

    # event stream
    def add_stream(self, start: datetime, end: datetime, step_min: int = 5):
        t = start
        while t < end:
            for code, props in (
                (81, {"iob": 1.0, "dailyTotalBasal": 4.0, "lastBasalRate": 0.7, "liPoMV": 4000}),
                (279, {"commandedRate": 700, "commandedRateSource": 1}),
                (399, {"currentGlucoseDisplayValue": 140, "rate": 0, "glucoseValueStatus": 0}),
                (219, {"currentScannerState": 1}),
            ):
                self.add(code, t, **props)
            t += timedelta(minutes=step_min)

    def add(self, code: int, t: datetime, **props):
        """t is pump-local time"""
        self.seq += 1
        ts = t.strftime("%Y-%m-%dT%H:%M:%S")
        utc = (t - self.clock_offset).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.events.append({
            "eventCode": code, "pumpDateTime": ts, "estimatedDateTime": utc,
            "sequenceNumber": self.seq, "sequenceGroup": 1,
            "deviceAssignmentId": self.device, "eventProperties": props,
        })

    def renumber(self, since: int = 0):
        """pump sequence numbers follow pump time; renumber a batch in time order"""
        batch = sorted(self.events[since:], key=lambda e: (e["pumpDateTime"], e["sequenceNumber"]))
        base = self.events[since - 1]["sequenceNumber"] if since else 1000
        for i, e in enumerate(batch, 1):
            e["sequenceNumber"] = base + i
        self.events[since:] = batch
        self.seq = base + len(batch)

    # tokens
    def _access(self):
        tok = jwt.encode({"exp": int(time.time()) + self.token_ttl, "n": time.time()}, "k" * 32, algorithm="HS256")
        self.valid_access.add(tok)
        return tok

    @staticmethod
    def _id_token():
        now = int(time.time())
        return jwt.encode({"aud": tc.CID, "iat": now, "exp": now + 3600, "pumperId": "P1"},
                          _KEY, algorithm="RS256", headers={"kid": "K1"})

    # http
    def post(self, url, json=None, data=None, headers=None, timeout=None):
        if url == tc.LOGIN:
            if forced := self.hit("login"):
                return forced
            if json["password"] != "pw":
                return Resp(401, {"error": "bad"})
            self.session_valid = True
            return Resp(200, {"ok": True})
        if url == tc.TOKEN:
            if forced := self.hit("token"):
                return forced
            return Resp(200, {"access_token": self._access(), "id_token": self._id_token()})
        raise AssertionError("unexpected POST " + url)

    def get(self, url, headers=None, timeout=None, allow_redirects=True):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        # authorize answers with redirects, like the live service: straight to
        # REDIR with the code, or to the login page when the sso session is gone
        if url.startswith(tc.AUTH):
            if forced := self.hit("authorize"):
                return forced
            assert allow_redirects is False, "authorize redirects are followed by hand"
            self.user_agents.append((headers or {}).get("User-Agent"))
            has_cookie = any(c.name == "idsrv" and c.value in self.live_sessions for c in self.cookies)
            if not (self.session_valid or has_cookie):
                return Resp(302, headers={"Location": "/accounts/login?ReturnUrl=%2Faccounts%2Fapi"})
            return Resp(302, headers={"Location": tc.REDIR + "?code=C1"})
        if url.startswith(LOGIN_PAGE):
            self.hit("login_page")
            return Resp(200)
        if url == tc.JWKS:
            if forced := self.hit("jwks"):
                return forced
            return Resp(200, {"keys": [_PUB]})
        bearer = (headers or {}).get("Authorization", "")[7:]
        if "/bff/" in url and bearer not in self.valid_access:
            self.hit("api_401")
            return Resp(401, {"status": 401})
        if "/bff/pumper/" in url:
            if forced := self.hit("pumper"):
                return forced
            last = max((e["pumpDateTime"] for e in self.events), default="2026-10-03T00:00:00")
            return Resp(200, {"highGlucoseThreshold": 180, "lowGlucoseThreshold": 70, "pumps": [
                {"assignmentId": self.device, "lastUploadDate": last + "Z", "maxDateOfEvents": last,
                 "settings": {"details": {"reminders": {"siteChangeDays": 3}}}}]})
        if "/bff/pump-logs/" in url:
            if forced := self.hit("pump_logs"):
                return forced
            if "eventIds" in q:
                return Resp(400, {"success": False, "error": {"name": "ZodError"}})
            start, end = q["startDate"][0].rstrip("Z"), q["endDate"][0].rstrip("Z")
            self.ranges.append((start, end))
            return Resp(200, {"events": [e for e in self.events if start <= e["pumpDateTime"] <= end],
                              "clockChanges": []})
        raise AssertionError("unexpected GET " + url)

    def close(self):
        pass


def manager(fake: FakeTandem, password: str = "pw") -> tc.TandemManager:
    m = tc.TandemManager("e@x", password)
    m.sess = fake
    return m


def session_manager(fake: FakeTandem, value: str = "S1", **kw) -> tc.TandemManager:
    """a manager signed in on tandem's page: the session cookie, no password"""
    fake.live_sessions.add(value)
    m = tc.TandemManager(**kw)
    m.sess = fake
    m._load_session({"tdcservices.tandemdiabetes.com": {"idsrv": value}})
    return m


def expire_token(m: tc.TandemManager):
    m.access_token = jwt.encode({"exp": int(time.time()) - 10}, "k" * 32, algorithm="HS256")
