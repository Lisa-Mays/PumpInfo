# PumpDash

Real-time diabetes dashboard for Dexcom G7 CGM + Tandem Mobi insulin pump.

My kiddo was recently diagnosed with Type 1 diabetes.  Although there are some amazing things to help manage this disease, I'd really like a desktop screen that can keep an eye on her insulin on board, blood sugar values, pump charge, and more at a glance.

The ultimate goal of this project is to use a 7.9 inch lcd screen to display all of this information.

This started as a Python script to pull Tandem Mobi pump events and Dexcom CGM readings.  It's now grown into a full desktop dashboard app (Tauri + React) with a Python backend that handles all the data fetching and parsing.

---

## Screenshots

### macOS
![PumpDash on macOS](screenshots/macos.png)

### Windows
![PumpDash on Windows](screenshots/windows.png)

---

## Installation

Download the latest release from the [Releases page](https://github.com/Lisa-Mays/PumpInfo/releases).

### macOS

The macOS build is Apple Silicon only.

The app is not signed with an Apple Developer certificate ($99/yr), so macOS will block it on first launch.

**Option A — Right-click Open (easiest)**
1. Unzip `PumpDash-x.x.x-macOS.zip`
2. Drag `PumpDash.app` to Applications (optional)
3. **Right-click** the app → **Open** → click **Open** on the warning
4. After the first time, it opens normally

**Option B — Terminal (if right-click doesn't work)**
```bash
xattr -cr ~/Downloads/PumpDash.app
```
Then double-click to open normally.  This strips the quarantine flag macOS adds to downloaded apps.

### Windows

1. Run `PumpDash_x.x.x_x64-setup.exe`
2. If SmartScreen warns "Windows protected your PC", click **More info** → **Run anyway**
3. Follow the installer

---

## What It Does

- Real-time glucose monitoring via Dexcom Share (polls every 60 seconds to catch CGM updates as soon as they land)
- Fetches Tandem Mobi pump events via Tandem Source API (PKCE OAuth, JWT auth, binary event decoding)
- Live dashboard showing: current BG with trend arrow, 3/6/12/24 hour glucose graph, IOB, last bolus, daily carbs, battery, insulin remaining, last charge, last site change, and last Tandem Source upload time
- High (180) and Low (70) threshold lines always visible on the glucose graph
- Between Tandem Source uploads, the dashboard estimates IOB decay and insulin consumption in real-time using the last known basal rate, then snaps back to ground truth when fresh data arrives
- Self-adapting Tandem Source poller that learns when the pump uploads and adjusts its schedule automatically
- Credentials stored in OS keychain (macOS Keychain, Windows Credential Manager, Linux Secret Service) — never stored as plaintext
- 4 switchable themes: Glass, Neon, Cyberpunk, Retro Terminal
- Cross-platform: builds for macOS and Windows via Tauri
- Demo mode for UI development without real accounts

---

## Login Notes

- **Dexcom**: Use your actual Dexcom login, not your follow account.  Sharing must be enabled in the Dexcom app.
- **Tandem Source**: Use the same credentials you use for source.tandemdiabetes.com.

---

## How The Calculations Work

**Insulin Remaining**

The pump reports how many units were loaded when the cartridge was filled (`LID_CARTRIDGE_FILLED` event with `insulinVolume`).  From that point forward, the app subtracts everything that gets delivered: all boluses (`LID_BOLUS_COMPLETED`), all extended boluses (`LID_BOLEX_COMPLETED`), all basal delivery (`LID_DAILY_BASAL` cumulative from midnight), and cannula primes (`LID_CANNULA_FILLED`).

One wrinkle: on the day of a cartridge change, `dailyTotalBasal` includes insulin delivered from the OLD cartridge before the fill.  The app snapshots the basal value at fill time and subtracts it so only insulin from the new cartridge is counted.

Between Tandem Source uploads, the app estimates consumption using the last known basal rate x time elapsed.  When real data arrives, it corrects.

**IOB (Insulin on Board)**

IOB comes directly from the pump via `LID_DAILY_BASAL` events.  Between Tandem Source uploads, the dashboard projects IOB forward using the same exponential insulin model that Control-IQ uses — 5-hour duration of insulin action, 75-minute peak activity time.  The curve implementation comes from Tidepool's PyLoopKit.  With these parameters: 97.9% remaining at 15min, 76.4% at 1hr, 41.1% at 2hr, 15.9% at 3hr, and 0% at 5hr.

When an extended bolus is active, the dashboard decays the original IOB with the curve above and adds the full extended bolus amount.  This matches the Tandem app within ~0.05U.  The calculation slightly overestimates IOB rather than underestimates it.  When real data arrives from Tandem Source, everything snaps back to ground truth.

**Daily Carbs**

Sum of all `LID_CARBS_ENTERED` events from midnight to 11:59 PM local time on the current day.  Resets at midnight.

**Average BG and Time in Range**

Calculated from the last 24 hours of Dexcom readings regardless of what time range the graph is showing.  Time in range = readings between 70 and 180 mg/dL.

**Battery**

Reported directly by the pump in `LID_DAILY_BASAL` events.  The raw millivolt reading is decoded and mapped to a percentage using a lookup table calibrated against actual app readings.

**Last Charged**

The app walks the battery history looking for the transition from <=95% to 100%.  The first time the pump reports 100% after being at or below 95% is when the charge completed.  This catches the actual "fully charged" moment rather than just "was at 100% at some point."  It looks back 7 days to catch it.

**Last Site Change**

Timestamp of the most recent `LID_CANNULA_FILLED` event within the last 7 days.

**Extended Boluses**

When a `LID_BOLEX_ACTIVATED` event fires without a matching `LID_BOLEX_COMPLETED` (matched by `bolusid`), the dashboard shows an "Ext. Bolus ACTIVE" indicator with the planned units.  The pump doesn't encode the planned duration in the event data, so time remaining can't be shown — just that it's happening.  When the next Tandem Source upload includes the `BOLEX_COMPLETED` event, the indicator clears and the delivered insulin gets subtracted from the cartridge.  If the bolus was cancelled early, `insulindelivered` in the completed event reflects what was actually delivered, not what was planned.

**Pump Data Last Uploaded**

The `maxDateWithEvents` timestamp from Tandem Source metadata — this is when the pump last had new event data, not when the app last checked.

---

## Tandem Source Polling

The Mobi uploads to Tandem Source roughly every hour but the exact minute drifts.  The app checks the Tandem Source metadata endpoint every 5 minutes — this is a tiny call (~200 bytes) that just checks if `maxDateWithEvents` has changed.  When new data is detected, it pulls the full event binary and updates the dashboard.  Every check is logged to `tandem_upload_log.jsonl`.  Upload interval stats are available at `GET /tandem/patterns`.

---

## Multiple Pump Support

If you've replaced your pump (like I did), the app automatically picks the device with the most recent upload.  No manual configuration needed.

---

## Architecture

```
PumpInfo/
├── legacy/                    # Original Python scripts (still work standalone)
│   ├── get_mobi_events.py     # Tandem Mobi API client
│   ├── decode_mobi_events.py  # Binary pump event decoder
│   ├── get_dexcom_data.py     # Dexcom Share API client
│   ├── input_helpers.py       # Credential storage + date prompts
│   ├── data_manager.py        # Data orchestration for the old PySide6 GUI
│   └── main_gui_image.py      # Original PySide6 dashboard prototype
│
└── dashboard/                 # Tauri + React dashboard
    ├── src/                   # React frontend (TypeScript)
    ├── src-tauri/             # Tauri native shell (Rust)
    ├── backend/               # Python FastAPI backend
    │   ├── server.py          # WebSocket server + REST API
    │   ├── dexcom_client.py   # Dexcom Share poller (wraps pydexcom)
    │   ├── tandem_client.py   # Tandem PKCE auth + event fetch
    │   ├── tandem_poller.py   # Self-adapting poll scheduler
    │   ├── pump_estimator.py  # Real-time IOB/insulin estimation
    │   ├── event_decoder.py   # Binary pump event decoder (ported)
    │   ├── secure_creds.py    # OS keychain credential storage
    │   └── demo_data.py       # Demo mode data simulator
    └── start.sh               # Launch script
```

---

## Building from Source

```bash
# First time setup
cd dashboard
npm install
cd backend && python3.13 -m venv venv && source venv/bin/activate && pip install -r requirements.txt pyinstaller

# Run the backend
cd dashboard/backend && source venv/bin/activate
python3 -m uvicorn server:app --host 127.0.0.1 --port 8765

# In another terminal — bundle the backend sidecar, then build the app
cd dashboard
source backend/venv/bin/activate
npm run build:sidecar
cp backend/dist/pumpdash-backend src-tauri/binaries/pumpdash-backend-$(rustc -vV | grep host | cut -d' ' -f2)
npx tauri build
open src-tauri/target/release/bundle/macos/PumpDash.app

# Or demo mode (fake data, no accounts needed)
PUMPDASH_DEMO=1 python3 -m uvicorn server:app --host 127.0.0.1 --port 8765
```

---

## Running the Original Python Scripts

These still work standalone if you just want the raw data:

```bash
cd legacy
pip install -r requirements.txt
python3 get_mobi_events.py     # Fetch pump events
python3 decode_mobi_events.py pump_data.bin parsed_events.json
python3 get_dexcom_data.py     # Fetch latest glucose
```

`get_mobi_events.py` prompts for your Tandem credentials and stores tokens (not the password) in `tandem_creds.json`.

`get_dexcom_data.py` needs a `dexcom_creds.json` file:

```json
{"username": "...", "password": "..."}
```

`main_gui_image.py` is a legacy prototype with placeholder panels.

---

## Requirements

- Python 3.13+ (for dashboard backend) or Python 3.10+ (for legacy scripts)
- Node.js 22+ and Rust (for building the dashboard)
- legacy/requirements.txt (legacy scripts)
- dashboard/backend/requirements.txt (dashboard backend)

---

## Event Definitions

The pump event IDs are mapped thanks to other people's efforts in decoding from other open source projects.  These mappings may be incomplete or inaccurate for some event types.

---

## Disclaimer

This tool is for personal, educational, and research use only.
It is not affiliated with or endorsed by Tandem Diabetes Care or Dexcom.
Do not use this for medical decision-making. All parsing is based on personal observation of data from a device I legally own.
