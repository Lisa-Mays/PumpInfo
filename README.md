Pump Data

---

My kiddo was recently diagnosed with Type 1 diabetes.  Although there are some amazing things to help manage this disease, I'd
really like a desktop screen that can keep an eye on her insulin on board, blood sugar values, pump charge, and more at a glance.  Currently the app is just pulling Tandem Mobi data but I'm going to add in Dexcom data shortly.

The ultimate goal of this project is to use a 7.9 inch lcd screen to display all of this information.
Currently this project allows you to fetch event data from a Tandem Mobi insulin pump, decode it using known event definitions, and export it as a readable JSON file.

---

Features

- Authenticates with the Tandem Source using your account credentials.
- Credentials are stored in a .json file this will be updated shortly to something better.
- Fetches raw pump event data over a specified date range.
- Parses known 26-byte Tandem binary records into structured JSON.
- Filters for meaningful event types (bolus, alerts, CGM readings, etc.).
- Outputs a user-friendly `.json` log file of your pump history.

---

Requirements

- Python 3.9+
- `requests`
- `pyjwt`

---

Disclaimer

This tool is for personal, educational, and research use only.
It is not affiliated with or endorsed by Tandem Diabetes Care.
Do not use this for medical decision-making. All decoding is based on personal observation of data from a device I legally own.