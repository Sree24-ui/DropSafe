# DropSafe — Complete Setup Guide
**Team: The Byte Club | AMD Slingshot Hackathon 2026**

---

## Folder Structure

```
DropSafe/
├── static/
│   ├── index.html        ← Landing/home page
│   ├── login.html        ← Login page
│   ├── register.html     ← Registration page
│   ├── dashboard.html    ← Live nurse dashboard
│   ├── devices.html      ← Device management
│   ├── settings.html     ← Hospital settings
│   ├── shared.css        ← Design system
│   └── shared.js         ← Auth + nav logic
├── firmware/
│   └── dropsafe.ino      ← ESP32 firmware
├── app.py                ← Flask backend server
├── requirements.txt
└── README.md
```

---

## Quick Start (3 steps)

### Step 1 — Start the server (Bhavesh)

```bash
cd DropSafe
pip install flask
python app.py
```

Open your browser → **http://localhost:5000**

Demo accounts are built in:
- `demo@cityhospital.com` / `demo1234`
- `admin@ramaimc.in` / `admin1234`

---

### Step 2 — Flash the ESP32 (Sreepad)

1. Open **Arduino IDE**
2. Install libraries: `HX711 by bogde`, `ArduinoJson`
3. Install ESP32 board support (see README below)
4. Open `firmware/dropsafe.ino`
5. Edit the top section:

```cpp
const char* WIFI_SSID      = "YOUR_WIFI";
const char* WIFI_PASSWORD  = "YOUR_PASSWORD";
const char* SERVER_URL     = "http://192.168.x.x:5000/api/update";
const char* HOSPITAL_TOKEN = "your-token-from-devices-page";
const char* BED_ID         = "BED_01";
const char* WARD           = "ICU-A";
```

6. Run calibration first (instructions inside the .ino file)
7. Upload → watch Serial Monitor for `✓ Sent`

---

### Step 3 — Open dashboard (Atharva)

Go to **http://localhost:5000/dashboard** and log in.

---

## Hardware (₹370 total)

| Part | Cost | Where |
|---|---|---|
| ESP32 DevKit v1 | ₹200 | Robu.in |
| HX711 + Load Cell 1kg | ₹120 | Robu.in |
| Red LED | ₹5 | Local shop |
| Active Buzzer | ₹15 | Local shop |
| Jumper wires | ₹30 | Local shop |

## Wiring

```
HX711 → ESP32         Other
VCC  → 3.3V           LED+  → GPIO 26 → 330Ω → GND
GND  → GND            BUZ+  → GPIO 27
DT   → GPIO 21        BUZ-  → GND
SCK  → GPIO 22
```

## All Pages

| URL | What it does |
|---|---|
| `/` | Landing page |
| `/login` | Sign in |
| `/register` | Create hospital account |
| `/dashboard` | Live bed monitoring |
| `/devices` | Manage ESP32 devices, get token |
| `/settings` | Hospital profile & alert thresholds |

## Demo Script for Judges

1. Open `http://localhost:5000` — show the landing page
2. Click "Get started" → show registration
3. Log in with demo account → show dashboard (6 beds live)
4. Put a 500ml bottle on load cell → percentage appears on screen
5. Slowly pour water out → watch % drop in real time
6. Hits 10% → yellow LOW alert
7. Hits 5% → red CRITICAL + buzzer beeps + toast popup
8. Click Acknowledge → alert clears
9. Show Devices page → copy token for firmware
10. Show Settings page → change thresholds

**Pitch line:** *"In government hospitals, one nurse handles 20+ patients. This ₹370 device prevents IV air embolisms by alerting nurses before a bag runs dry."*
