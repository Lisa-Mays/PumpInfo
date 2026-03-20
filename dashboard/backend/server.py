"""
PumpDash Backend — FastAPI + WebSocket for real-time glucose + pump data.
Supports --demo flag for dummy data. Tandem poller auto-adapts its polling
schedule based on observed upload patterns. Credentials stored in OS keychain.
"""

import asyncio
import json
import os
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from demo_data import DemoGlucoseSimulator, generate_demo_pump_state
from tandem_poller import TandemPoller, DemoTandemPoller
from pump_estimator import estimate_pump_state
import secure_creds

app = FastAPI(title="PumpDash Backend")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Global State ──────────────────────────────────────────────────────────────
DATA_DIR = Path(__file__).parent / "data"
DATA_DIR.mkdir(exist_ok=True)

DEMO_MODE = "--demo" in sys.argv or os.environ.get("PUMPDASH_DEMO") == "1"

dexcom_poller = None
tandem_mgr = None
tandem_poller = None
connected_clients: list[WebSocket] = []
demo_pump_state: Optional[dict] = None


# ── Models ────────────────────────────────────────────────────────────────────
class DexcomCreds(BaseModel):
    username: str
    password: str
    region: str = "us"

class TandemCreds(BaseModel):
    email: str
    password: str


# ── Helpers ───────────────────────────────────────────────────────────────────
async def broadcast(message: dict):
    """Push data to all connected WebSocket clients.
    When a glucose update fires, also piggyback an estimated pump update."""
    dead = []
    for ws in connected_clients:
        try:
            await ws.send_json(message)
        except Exception:
            dead.append(ws)
    for ws in dead:
        connected_clients.remove(ws)

    # Piggyback: when glucose updates fire (every 60s), also push estimated pump state
    if message.get("type") == "glucose_update" and not DEMO_MODE:
        pump_data = tandem_mgr.get_latest_pump_data() if tandem_mgr else None
        if pump_data:
            estimated = estimate_pump_state(pump_data)
            for ws in connected_clients:
                try:
                    await ws.send_json({"type": "pump_update", "data": estimated})
                except Exception:
                    pass


# ── Dexcom Endpoints ──────────────────────────────────────────────────────────
@app.get("/health")
async def health():
    saved = secure_creds.has_saved_creds() if not DEMO_MODE else {"dexcom": True, "tandem": True}
    return {
        "status": "ok", "demo": DEMO_MODE,
        "dexcom": dexcom_poller is not None,
        "tandem": tandem_mgr is not None or demo_pump_state is not None,
        "tandem_poller": tandem_poller is not None,
        "saved_creds": saved,
    }

@app.post("/dexcom/connect")
async def dexcom_connect(creds: DexcomCreds):
    global dexcom_poller
    if DEMO_MODE:
        sim = DemoGlucoseSimulator()
        dexcom_poller = sim
        sim.start(callback=broadcast)
        return {"status": "connected", "demo": True}
    try:
        from dexcom_client import DexcomPoller
        poller = DexcomPoller(creds.username, creds.password, creds.region)
        await poller.test_connection()
        secure_creds.save_dexcom_creds(creds.username, creds.password, creds.region)
        if dexcom_poller:
            dexcom_poller.stop()
        dexcom_poller = poller
        dexcom_poller.start(callback=broadcast)
        return {"status": "connected"}
    except ConnectionError as e:
        raise HTTPException(status_code=401, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Could not connect to Dexcom: {e}")

@app.post("/dexcom/disconnect")
async def dexcom_disconnect():
    global dexcom_poller
    if dexcom_poller:
        dexcom_poller.stop()
        dexcom_poller = None
    return {"status": "disconnected"}

@app.get("/dexcom/current")
async def dexcom_current():
    if not dexcom_poller:
        return {"glucose": None, "status": "disconnected"}
    return dexcom_poller.get_current_state()

@app.post("/dexcom/history")
async def dexcom_history(hours: int = 3):
    """Fetch extended glucose history and push via WebSocket."""
    if not dexcom_poller:
        return {"status": "disconnected"}

    hours = min(hours, 24)

    if DEMO_MODE:
        state = dexcom_poller.get_current_state(hours=hours)
    else:
        loop = asyncio.get_event_loop()
        minutes = hours * 60
        max_count = hours * 12
        try:
            readings = await loop.run_in_executor(
                None,
                lambda: dexcom_poller.dexcom.get_glucose_readings(minutes, max_count),
            )
            from dexcom_client import reading_to_dict
            history = [reading_to_dict(r) for r in readings if r]
            history.sort(key=lambda r: r["timestamp"] if r else "")
            dexcom_poller._history = history
            state = dexcom_poller.get_current_state()
        except Exception as e:
            print(f"[Dexcom] Extended history error: {e}")
            state = dexcom_poller.get_current_state()

    await broadcast({"type": "glucose_update", "data": state})
    return {"status": "ok", "readings": len(state.get("history", []))}


# ── Tandem Endpoints ──────────────────────────────────────────────────────────
@app.post("/tandem/connect")
async def tandem_connect(creds: TandemCreds):
    global tandem_mgr, tandem_poller, demo_pump_state

    if DEMO_MODE:
        demo_pump_state = generate_demo_pump_state()
        await broadcast({"type": "pump_update", "data": demo_pump_state})
        if not tandem_poller:
            tandem_poller = DemoTandemPoller(broadcast_fn=broadcast)
            tandem_poller.start()
        return {"status": "connected", "demo": True}

    try:
        from tandem_client import TandemManager
        mgr = TandemManager(creds.email, creds.password)
        mgr.authenticate()
        secure_creds.save_tandem_creds(creds.email, creds.password)
        tandem_mgr = mgr

        if tandem_poller:
            tandem_poller.stop()
        tandem_poller = TandemPoller(mgr, broadcast_fn=broadcast)
        tandem_poller.start()

        # Fetch pump data immediately — don't wait for the 5-min poller
        meta = mgr.fetch_metadata()
        pump_data = mgr.get_latest_pump_data()
        if pump_data:
            await broadcast({"type": "pump_update", "data": pump_data})

        return {"status": "connected", "metadata": meta}
    except ConnectionError as e:
        raise HTTPException(status_code=401, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=401, detail=f"Could not connect to Tandem: {e}")

@app.get("/tandem/status")
async def tandem_status():
    if DEMO_MODE and demo_pump_state:
        return {"status": "connected", "pump": demo_pump_state}
    if not tandem_mgr:
        return {"status": "disconnected"}
    meta = tandem_mgr.fetch_metadata()
    pump_data = tandem_mgr.get_latest_pump_data()
    return {"status": "connected", "metadata": meta, "pump": pump_data}

@app.post("/tandem/sync")
async def tandem_sync(days: int = 7):
    global demo_pump_state
    if DEMO_MODE:
        demo_pump_state = generate_demo_pump_state()
        await broadcast({"type": "pump_update", "data": demo_pump_state})
        return {"status": "ok", "event_count": 42, "pump": demo_pump_state, "demo": True}

    if not tandem_mgr:
        raise HTTPException(status_code=400, detail="Tandem not connected")
    now = datetime.now(timezone.utc)
    min_date = (now - timedelta(days=days)).strftime("%Y-%m-%d")
    max_date = (now + timedelta(days=1)).strftime("%Y-%m-%d")
    raw_data = tandem_mgr.fetch_pump_events(min_date, max_date)
    if raw_data is None:
        raise HTTPException(status_code=500, detail="Failed to fetch pump events")
    from event_decoder import decode_events
    events = decode_events(raw_data)
    pump_state = tandem_mgr.extract_pump_state(events)
    await broadcast({"type": "pump_update", "data": pump_state})
    return {"status": "ok", "event_count": len(events), "pump": pump_state}

@app.get("/tandem/patterns")
async def tandem_patterns():
    """View the upload pattern analysis — model state, intervals, hit rate."""
    if DEMO_MODE:
        return DemoTandemPoller.get_pattern_summary()
    return TandemPoller.get_pattern_summary()

@app.delete("/credentials")
async def clear_credentials():
    """Remove all stored credentials from OS keychain."""
    secure_creds.clear_all()
    return {"status": "cleared"}

@app.get("/credentials/status")
async def credentials_status():
    """Check which credentials are stored (without revealing them)."""
    if DEMO_MODE:
        return {"dexcom": True, "tandem": True, "storage": "demo"}
    saved = secure_creds.has_saved_creds()
    return {**saved, "storage": "os_keychain"}


# ── WebSocket ─────────────────────────────────────────────────────────────────
@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    connected_clients.append(ws)
    print(f"[WS] Client connected ({len(connected_clients)} total)")

    if dexcom_poller:
        state = dexcom_poller.get_current_state()
        await ws.send_json({"type": "glucose_update", "data": state})

    pump_data = demo_pump_state if DEMO_MODE else (tandem_mgr.get_latest_pump_data() if tandem_mgr else None)
    if pump_data:
        estimated = estimate_pump_state(pump_data) if not DEMO_MODE else pump_data
        await ws.send_json({"type": "pump_update", "data": estimated})

    try:
        while True:
            msg = await ws.receive_text()
            data = json.loads(msg)
            if data.get("type") == "ping":
                await ws.send_json({"type": "pong"})
    except WebSocketDisconnect:
        connected_clients.remove(ws)
        print(f"[WS] Client disconnected ({len(connected_clients)} total)")


# ── Startup/Shutdown ──────────────────────────────────────────────────────────
@app.on_event("startup")
async def startup():
    global dexcom_poller, tandem_mgr, tandem_poller, demo_pump_state

    if DEMO_MODE:
        print("[Startup] DEMO MODE — simulated data")
        sim = DemoGlucoseSimulator()
        dexcom_poller = sim
        sim.start(callback=broadcast)
        demo_pump_state = generate_demo_pump_state()
        tandem_poller = DemoTandemPoller(broadcast_fn=broadcast)
        tandem_poller.start()
        return

    # Auto-connect from OS keychain
    dex_creds = secure_creds.load_dexcom_creds()
    if dex_creds:
        try:
            from dexcom_client import DexcomPoller
            poller = DexcomPoller(dex_creds["username"], dex_creds["password"], dex_creds.get("region", "us"))
            await poller.test_connection()
            dexcom_poller = poller
            dexcom_poller.start(callback=broadcast)
            print("[Startup] Dexcom auto-connected from keychain")
        except Exception as e:
            print(f"[Startup] Dexcom auto-connect failed: {e}")

    tan_creds = secure_creds.load_tandem_creds()
    if tan_creds:
        try:
            from tandem_client import TandemManager
            mgr = TandemManager(tan_creds["email"], tan_creds["password"])
            if mgr.authenticate():
                tandem_mgr = mgr
                tandem_poller = TandemPoller(mgr, broadcast_fn=broadcast)
                tandem_poller.start()
                print("[Startup] Tandem auto-connected from keychain + poller started")
        except Exception as e:
            print(f"[Startup] Tandem auto-connect failed: {e}")

@app.on_event("shutdown")
async def shutdown():
    if dexcom_poller:
        dexcom_poller.stop()
    if tandem_poller:
        tandem_poller.stop()


if __name__ == "__main__":
    import uvicorn
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args, _ = parser.parse_known_args()

    print(f"PumpDash Backend {'[DEMO]' if DEMO_MODE else ''} on {args.host}:{args.port}")
    uvicorn.run(app, host=args.host, port=args.port)