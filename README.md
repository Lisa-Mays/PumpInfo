# PumpDash

**A real-time desktop dashboard for Tandem Mobi + Dexcom G7.**

My kiddo was diagnosed with Type 1 diabetes, and while we have some amazing technology to help manage it, I needed a way to see her pump and dexcom info without having to look at the app on her phone.

What's her blood sugar? Which direction is it moving? How much insulin does she have on board? How much is left in the pump? Does it need to be charged? When did we last change her site?

I couldn't find exactly what I wanted, so I built it. PumpDash started as a small Python project to bring her pump and CGM data together, and it has grown into a full cross-platform desktop application. I purchased a small 7 inch screen that sits below my regular monitors so when I'm at my computer (which is a large portion of the day!!) I can easily glance and see all the information I need quickly.

PumpDash is an independent personal project. It is not affiliated with Tandem Diabetes Care or Dexcom, and it is not intended for medical decision-making.

---

## Screenshots

![PumpDash](screenshots/pumpdash.png)

Running on the 7 inch screen below my monitors:

![PumpDash on a 7 inch desktop screen](screenshots/pumpdash-hardware.png)

---

## What It Does

PumpDash brings CGM and insulin pump information together in one dashboard:

- Current blood glucose, trend, and change since the last reading, with 3, 6, 12, and 24-hour graphs
- Boluses, corrections, and basal delivery on their own rows under the graph, like Tandem Source
- Insulin on board, last bolus, extended bolus status, and daily carbohydrates
- Estimated insulin remaining, pump battery, last full charge, and last site change
- 24-hour average glucose and time in range
- Last pump data upload time

When something needs attention — battery getting low, insulin running out, a sensor about to expire — it turns amber, then red, so a glance is enough.

Dexcom readings update throughout the day, and PumpDash automatically checks for newly available pump data. Because pump data arrives less frequently than CGM readings, PumpDash estimates values like IOB and insulin remaining between uploads, then reconciles them when fresh data lands. These estimates exist to make the dashboard more useful between updates and should never be used for dosing or treatment decisions.

It ships with six themes (Midnight, OLED, Light, Slate, Glass, Retro Terminal) and a Demo Mode with simulated data, so you can explore the app without connecting real accounts.

PumpDash is read-only. It does not control the pump, deliver insulin, or change any settings.

---

## Installation

Download the latest version from the [Releases page](https://github.com/Lisa-Mays/PumpInfo/releases).

### Windows

1. Run `PumpDash_x.x.x_x64-setup.exe`
2. If SmartScreen warns, select **More info** then **Run anyway**
3. Follow the installer

### macOS (Apple Silicon)

PumpDash isn't signed with an Apple Developer certificate, so macOS will warn on first launch:

1. Unzip, then **right-click** `PumpDash.app` and select **Open**
2. Select **Open** again on the warning

If macOS keeps quarantining it: `xattr -cr ~/Downloads/PumpDash.app`

On first launch, a setup wizard walks you through connecting your accounts. Credentials are verified as you go and stored in the operating system's secure credential storage (macOS Keychain, Windows Credential Manager, Linux Secret Service), never in plaintext files, and you stay signed in between launches.

---

## Accounts

**Dexcom:** use the account of the person who wears the sensor, not a Follow or caregiver account, and make sure sharing is enabled in their Dexcom app. New readings appear within about a minute.

**Tandem:** use the same login as Tandem Source. Pump data arrives when the pump uploads to Tandem Source, so it refreshes less often than glucose.

---

## Building From Source

Requires Python 3.13+, Node.js 22+, and Rust.

```bash
# setup
cd dashboard
npm install
cd backend && python3.13 -m venv venv && source venv/bin/activate
pip install -r requirements.txt pyinstaller

# build the app (from dashboard/)
source backend/venv/bin/activate
npm run build:sidecar
cp backend/dist/pumpdash-backend src-tauri/binaries/pumpdash-backend-$(rustc -vV | grep host | cut -d' ' -f2)
npx tauri build

# or run the backend alone, with simulated data
PUMPDASH_DEMO=1 python3 -m uvicorn server:app --host 127.0.0.1 --port 8765
```

---

## Safety & Disclaimer

PumpDash is not a medical device. Information it displays may be delayed, incomplete, estimated, or unavailable. Never use it to calculate insulin doses or make treatment decisions; rely on your pump, CGM, meter, official manufacturer apps, and your healthcare team. PumpDash is not affiliated with, endorsed by, or supported by Tandem Diabetes Care or Dexcom; all trademarks belong to their respective owners. Third-party services and data formats can change without notice, so functionality may occasionally break until updated. When reporting bugs, never include passwords, tokens, or medical records.

---

## License

Licensed under the [PolyForm Noncommercial License 1.0.0](LICENSE): free to use, modify, and share for any noncommercial purpose.

If PumpDash is useful to you or your family, consider giving the repository a ⭐. It helps other people find the project, and I'd love to know that something I originally built for my own family is helping someone else's too.
