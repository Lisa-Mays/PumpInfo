Pump Data

---

My kiddo was recently diagnosed with Type 1 diabetes.  Although there are some amazing things to help manage this disease, I'd
really like a desktop screen that can keep an eye on her insulin on board, blood sugar values, pump charge, and more at a glance.  Currently the app is pulling Tandem Mobi data and Dexcom data (sandbox data atm).  Displaying that data is up next.

The ultimate goal of this project is to use a 7.9 inch lcd screen to display all of this information.
Currently this project allows you to fetch event data from a Tandem Mobi insulin pump, parse it using known event definitions, and export it as a readable JSON file.  It also pulls in Dexcom CGM readings(sandbox data) and displays the readings on a graph. 

---

Features

- Authenticates with the Tandem Source using your account credentials.
- Credentials are stored in a .json file (this will be updated later)
- Fetches pump event data over a specified date range.
- Filters for meaningful event types (bolus, alerts, CGM readings, etc.).
- Outputs a user-friendly `.json` log file of your pump history.
- Uses Dexcom API to pull in blood sugar readings (sandbox atm)
- Stores credentials in a .json file (this will be updated later)

---

Requirements

- Python 3.9+
- requirements.txt

---

Disclaimer

This tool is for personal, educational, and research use only.
It is not affiliated with or endorsed by Tandem Diabetes Care.
Do not use this for medical decision-making. All parsing is based on personal observation of data from a device I legally own.