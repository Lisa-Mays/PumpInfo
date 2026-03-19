Pump Data

---

My kiddo was recently diagnosed with Type 1 diabetes.  Although there are some amazing things to help manage this disease, I'd
really like a desktop screen that can keep an eye on her insulin on board, blood sugar values, pump charge, and more at a glance.

The ultimate goal of this project is to use a 7.9 inch lcd screen to display all of this information.

This started as a Python script to pull Tandem Mobi pump events and Dexcom CGM readings.  It's now grown into a full desktop dashboard app (Tauri + React) with a Python backend that handles all the data fetching and parsing.

---

What It Does

- Pulls real-time glucose readings from Dexcom Share (polls every 60 seconds to catch the 5-min CGM updates ASAP)
- Fetches Tandem Mobi pump events via the Tandem Source API (PKCE OAuth, JWT auth, binary event decoding)
- Displays everything on a live dashboard: current BG with trend arrow, 3/6/12/24 hour glucose graph, IOB, last bolus, battery, insulin remaining, site change, charge time
- Smart Tandem polling that learns when your pump uploads and adapts its check schedule automatically
- Credentials stored in OS keychain (macOS Keychain, Windows Credential Manager, Linux Secret Service) — no more plaintext json files
- 4 themes: Glass, Neon, Cyberpunk, Retro Terminal — switchable live from the dashboard
- Cross-platform: builds for macOS, Windows, Linux via Tauri

---

Architecture

```
PumpInfo/                      # Original Python scripts (still work standalone)
├── get_mobi_events.py         # Tandem Mobi API client
├── decode_mobi_events.py      # Binary pump event decoder
├── get_dexcom_data.py         # Dexcom Share API client
├── data_manager.py            # Data orchestration for the old PySide6 GUI
├── main_gui_image.py          # Original PySide6 dashboard (legacy)
│
└── dashboard/                 # New Tauri + React dashboard
    ├── src/                   # React frontend (TypeScript)
    ├── src-tauri/             # Tauri native shell (Rust)
    ├── backend/               # Python FastAPI backend
    │   ├── server.py          # WebSocket server + REST API
    │   ├── dexcom_client.py   # Dexcom poller (wraps pydexcom)
    │   ├── tandem_client.py   # Tandem PKCE auth + event fetch
    │   ├── tandem_poller.py   # Self-adapting poll scheduler
    │   ├── event_decoder.py   # Binary event decoder (ported)
    │   ├── secure_creds.py    # OS keychain credential storage
    │   └── demo_data.py       # Demo mode data simulator
    └── start.sh               # Launch script
```

---

Running the Dashboard

```bash
# First time setup
cd dashboard
npm install
cd backend && python3.13 -m venv venv && source venv/bin/activate && pip install -r requirements.txt

# Run
cd dashboard/backend && source venv/bin/activate
python3 -m uvicorn server:app --host 127.0.0.1 --port 8765

# In another terminal — build + run the app
cd dashboard
npx tauri build
open src-tauri/target/release/bundle/macos/PumpDash.app

# Or demo mode (fake data, no accounts needed)
PUMPDASH_DEMO=1 python3 -m uvicorn server:app --host 127.0.0.1 --port 8765
```

---

Running the Original Python Scripts

These still work standalone if you just want the raw data:

```bash
python3 get_mobi_events.py     # Fetch pump events
python3 decode_mobi_events.py pump_data.bin parsed_events.json
python3 get_dexcom_data.py     # Fetch latest glucose
```

---

Requirements

- Python 3.13+ (for dashboard backend) or Python 3.9+ (for standalone scripts)
- Node.js 18+ and Rust (for building the dashboard)
- requirements.txt (standalone scripts)
- dashboard/backend/requirements.txt (dashboard backend)

---

Disclaimer

This tool is for personal, educational, and research use only.
It is not affiliated with or endorsed by Tandem Diabetes Care or Dexcom.
Do not use this for medical decision-making. All parsing is based on personal observation of data from a device I legally own.