"""
standalone windows debug script, no build needed
run: python debug_fetch.py

reads tandem creds from keychain (same as the app) and tests
the full auth -> metadata -> event fetch pipeline, printing every step.
"""

import sys
import base64
import traceback
from datetime import datetime, timezone, timedelta

print(f"python {sys.version}")
print(f"platform: {sys.platform}")
print()

# check imports
try:
    import requests
    print(f"requests {requests.__version__} ok")
except ImportError as e:
    print(f"MISSING: {e}")
    print("run: pip install -r requirements.txt")
    sys.exit(1)

try:
    import secure_creds
    print("secure_creds ok")
except ImportError as e:
    print(f"MISSING: {e} - run from dashboard/backend/ folder")
    sys.exit(1)

# load creds
print()
creds = secure_creds.load_tandem_creds()
if not creds:
    print("no tandem creds in keychain - connect via the app first")
    sys.exit(1)
print(f"creds loaded for: {creds['email']}")

# auth
print()
print("--- auth ---")
try:
    from tandem_client import TandemManager
    mgr = TandemManager(creds["email"], creds["password"])
    ok = mgr.authenticate()
    print(f"auth ok: {ok}")
    print(f"pumper_id: {mgr.pumper_id}")
    print(f"token: {'present' if mgr.access_token else 'MISSING'}")
except Exception as e:
    print(f"AUTH FAILED: {e}")
    traceback.print_exc()
    sys.exit(1)

# metadata
print()
print("--- metadata ---")
try:
    meta = mgr.fetch_metadata()
    print(f"device_id: {mgr.device_id}")
    print(f"metadata: {meta}")
except Exception as e:
    print(f"METADATA FAILED: {e}")
    traceback.print_exc()

# event fetch, raw step by step
print()
print("--- event fetch (raw) ---")
try:
    now = datetime.now(timezone.utc)
    min_date = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    max_date = (now + timedelta(days=1)).strftime("%Y-%m-%d")
    print(f"date range: {min_date} -> {max_date}")

    from tandem_client import SRC, HDR
    event_ids = ",".join([
        "3","4","5","6","11","12","13","14","16","20","21","26","28","33","36","37",
        "48","53","55","59","60","61","81","64","65","66","90","99","140","171","172",
        "191","203","212","213","214","230","256","279","280","307","313","369","370",
        "371","372","394","399","404","405","406","447","460","461",
    ])
    url = (
        f"{SRC}/api/reports/reportsfacade/pumpevents/{mgr.pumper_id}/{mgr.device_id}"
        f"?minDate={min_date}&maxDate={max_date}&eventIds={event_ids}"
    )
    print(f"url: {url[:80]}...")

    headers = {**HDR, "Authorization": f"Bearer {mgr.access_token}"}
    resp = mgr.sess.get(url, headers=headers)
    print(f"status: {resp.status_code}")
    print(f"content-type: {resp.headers.get('content-type', 'unknown')}")
    print(f"encoding (resp.encoding): {resp.encoding}")
    print(f"content length: {len(resp.content)} bytes")
    print(f"first 80 bytes (raw): {resp.content[:80]}")

    # try base64 decode on content (bytes)
    try:
        raw_bin = base64.b64decode(resp.content)
        print(f"base64 decode (content): SUCCESS - {len(raw_bin)} bytes")
    except Exception as e:
        print(f"base64 decode (content): FAILED - {e}")

    # also try .text to show the old broken path
    try:
        raw_bin2 = base64.b64decode(resp.text)
        print(f"base64 decode (.text):   SUCCESS - {len(raw_bin2)} bytes")
    except Exception as e:
        print(f"base64 decode (.text):   FAILED - {e}  <-- this is the Windows bug")

except Exception as e:
    print(f"FETCH FAILED: {e}")
    traceback.print_exc()

# full fetch via mgr
print()
print("--- full fetch via mgr.fetch_pump_events ---")
try:
    raw = mgr.fetch_pump_events(min_date, max_date)
    if raw:
        print(f"SUCCESS - {len(raw)} bytes")
        from event_decoder import decode_events
        events = decode_events(raw)
        print(f"decoded {len(events)} events")
        names = {}
        for e in events:
            n = e.get("name", "?")
            names[n] = names.get(n, 0) + 1
        for k, v in sorted(names.items(), key=lambda x: -x[1])[:10]:
            print(f"  {k}: {v}")
    else:
        print(f"FAILED - returned None")
        print(f"last_error: {mgr._last_error}")
except Exception as e:
    print(f"EXCEPTION: {e}")
    traceback.print_exc()

print()
print("done")
