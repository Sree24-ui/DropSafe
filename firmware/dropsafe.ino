/*
 * DropSafe — ESP32 Firmware v2.0
 * Smart IV Drip Monitor
 * ══════════════════════════════════════════════════════════
 *
 * Hardware:
 *   ESP32 DevKit v1
 *   HX711 Load Cell Amplifier
 *   1kg Load Cell (clips to IV stand hook)
 *   Red LED  →  GPIO 26  (via 330Ω resistor)
 *   Buzzer   →  GPIO 27  (active buzzer)
 *
 * Wiring:
 *   HX711 VCC  → 3.3V
 *   HX711 GND  → GND
 *   HX711 DT   → GPIO 21
 *   HX711 SCK  → GPIO 22
 *   LED Anode  → GPIO 26 → 330Ω → GND
 *   Buzzer +   → GPIO 27
 *   Buzzer -   → GND
 *
 * Libraries needed (install via Arduino Library Manager):
 *   1. HX711 by bogde
 *   2. ArduinoJson by Benoit Blanchon
 *   (ESP32 board: add via Board Manager from Espressif)
 *
 * Author: The Byte Club — AMD Slingshot Hackathon 2026
 * ══════════════════════════════════════════════════════════
 */

#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include "HX711.h"

// ╔══════════════════════════════════════════════════════════╗
// ║              ← EDIT THESE SETTINGS →                    ║
// ╚══════════════════════════════════════════════════════════╝

// 1. Your WiFi credentials (everyone must be on same network)
const char* WIFI_SSID     = "YOUR_WIFI_NAME";
const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";

// 2. Your Flask server IP (Bhavesh's laptop IP)
//    Find it: Windows → ipconfig | Mac → ifconfig
const char* SERVER_URL = "http://192.168.1.100:5000/api/update";

// 3. Your Hospital Token
//    Get this from: DropSafe → Devices page → "Your Hospital Token"
//    OR from the Devices page → Firmware Configuration snippet
const char* HOSPITAL_TOKEN = "demo-token-001";

// 4. This specific device's identity (change per device)
const char* BED_ID = "BED_01";     // e.g., BED_01, BED_02, BED_07 ...
const char* WARD   = "ICU-A";      // e.g., ICU-A, Ward-B, OPD ...

// 5. Load cell calibration factor
//    Run the calibration sketch (see README) to find this number
//    Then put a minus sign in front
const float CALIBRATION_FACTOR = -7050.0;

// 6. IV bag configuration
const float FULL_BAG_WEIGHT_G = 500.0;  // 500ml saline = ~500g

// 7. Alert thresholds (match what you set in the dashboard Settings)
const float ALERT_LOW_PCT      = 10.0;  // Yellow LOW at 10%
const float ALERT_CRITICAL_PCT = 5.0;   // Red CRITICAL at 5%

// ══════════════════════════════════════════════════════════

// HX711 pins
#define LOADCELL_DOUT  21
#define LOADCELL_SCK   22

// Output pins
#define LED_PIN    26
#define BUZZER_PIN 27

// How often to send data (ms)
#define SEND_INTERVAL_MS 3000

// How many samples to average (reduces noise)
#define SAMPLE_COUNT 5

// ── GLOBALS ──────────────────────────────────────────────
HX711 scale;

float samples[SAMPLE_COUNT] = {0};
int sampleIdx = 0;

float lastWeight   = -9999;
bool  alertActive  = false;
unsigned long lastSendTime = 0;

// ── SETUP ────────────────────────────────────────────────
void setup() {
  Serial.begin(115200);
  delay(500);

  Serial.println("\n╔══════════════════════════════╗");
  Serial.println("║   DropSafe v2.0 Starting…    ║");
  Serial.printf( "║   Bed: %-6s | Ward: %-6s ║\n", BED_ID, WARD);
  Serial.println("╚══════════════════════════════╝\n");

  // GPIO setup
  pinMode(LED_PIN,    OUTPUT);
  pinMode(BUZZER_PIN, OUTPUT);
  digitalWrite(LED_PIN, LOW);

  // Startup blink — 3 quick flashes = booting
  for (int i = 0; i < 3; i++) {
    digitalWrite(LED_PIN, HIGH); delay(80);
    digitalWrite(LED_PIN, LOW);  delay(80);
  }

  // Init load cell
  scale.begin(LOADCELL_DOUT, LOADCELL_SCK);
  scale.set_scale(CALIBRATION_FACTOR);

  Serial.println("Place bag on hook. Taring in 3 seconds...");
  delay(3000);
  scale.tare();
  Serial.println("✓ Tare complete — scale zeroed.\n");

  // Connect to WiFi
  connectWiFi();

  // Send boot ping
  sendData(0.0, 100.0, "ONLINE");

  Serial.println("✓ DropSafe ready. Monitoring started.\n");

  // Two long blinks = ready
  for (int i = 0; i < 2; i++) {
    digitalWrite(LED_PIN, HIGH); delay(300);
    digitalWrite(LED_PIN, LOW);  delay(200);
  }
}

// ── MAIN LOOP ────────────────────────────────────────────
void loop() {
  // 1. Read weight with rolling average
  float grams = readAverageWeight();
  if (grams < 0) grams = 0;

  // 2. Calculate percentage
  float pct = (grams / FULL_BAG_WEIGHT_G) * 100.0;
  if (pct > 100.0) pct = 100.0;

  // 3. Determine status & drive local outputs
  String status;

  if (pct > ALERT_LOW_PCT) {
    // ── NORMAL ──
    status = "OK";
    alertActive = false;
    digitalWrite(LED_PIN, LOW);
    noTone(BUZZER_PIN);

  } else if (pct > ALERT_CRITICAL_PCT) {
    // ── LOW ──
    status = "LOW";
    alertActive = true;
    slowBlink();   // 1 blink per second, no buzzer

  } else {
    // ── CRITICAL ──
    status = "CRITICAL";
    alertActive = true;
    fastBlinkBuzzer();  // Fast blink + buzzer beeps
  }

  // 4. Detect bag replacement (sudden weight jump > 100g)
  if (grams > lastWeight + 100.0 && lastWeight >= 0) {
    Serial.println(">>> BAG REPLACEMENT DETECTED");
    status = "BAG_REPLACED";
    // Tare again so new bag starts at correct weight
    delay(500);
    scale.tare();
    Serial.println(">>> Auto-tared for new bag");
  }

  // 5. Send data to server on interval
  unsigned long now = millis();
  if (now - lastSendTime >= SEND_INTERVAL_MS) {
    if (WiFi.status() != WL_CONNECTED) connectWiFi();
    sendData(grams, pct, status);
    lastWeight    = grams;
    lastSendTime  = now;
  }

  // 6. Serial output for debugging
  Serial.printf("[%s | %s] %.1fg | %.1f%% | %s\n",
    WARD, BED_ID, grams, pct, status.c_str());

  delay(500);
}

// ── FUNCTIONS ────────────────────────────────────────────

/**
 * Read load cell and return rolling average of SAMPLE_COUNT readings.
 * This smooths out noise from vibrations on the IV stand.
 */
float readAverageWeight() {
  if (!scale.is_ready()) {
    // Return last known value if scale not ready yet
    return samples[(sampleIdx - 1 + SAMPLE_COUNT) % SAMPLE_COUNT];
  }

  samples[sampleIdx] = scale.get_units(1);
  sampleIdx = (sampleIdx + 1) % SAMPLE_COUNT;

  float sum = 0;
  for (int i = 0; i < SAMPLE_COUNT; i++) sum += samples[i];
  return sum / SAMPLE_COUNT;
}

/**
 * Send sensor data to the Flask server as JSON.
 * JSON payload structure:
 * {
 *   "token":         "your-hospital-token",
 *   "bed_id":        "BED_01",
 *   "ward":          "ICU-A",
 *   "weight_grams":  213.4,
 *   "pct_remaining": 42.7,
 *   "status":        "OK"
 * }
 */
void sendData(float grams, float pct, String status) {
  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("✗ WiFi disconnected — skipping send");
    return;
  }

  HTTPClient http;
  http.begin(SERVER_URL);
  http.addHeader("Content-Type", "application/json");
  http.setTimeout(3000);  // 3 second timeout

  // Build JSON
  StaticJsonDocument<300> doc;
  doc["token"]         = HOSPITAL_TOKEN;
  doc["bed_id"]        = BED_ID;
  doc["ward"]          = WARD;
  doc["weight_grams"]  = grams;
  doc["pct_remaining"] = pct;
  doc["status"]        = status;
  doc["uptime_ms"]     = millis();

  String body;
  serializeJson(doc, body);

  int httpCode = http.POST(body);

  if (httpCode == 200) {
    Serial.println("✓ Sent");
  } else if (httpCode > 0) {
    Serial.printf("✗ Server error: HTTP %d\n", httpCode);
  } else {
    Serial.printf("✗ Connection error: %s\n", http.errorToString(httpCode).c_str());
  }

  http.end();
}

/**
 * Connect to WiFi. Tries for 20 seconds then continues anyway
 * (device still monitors locally with LED/buzzer even if WiFi fails).
 */
void connectWiFi() {
  if (WiFi.status() == WL_CONNECTED) return;

  Serial.printf("Connecting to WiFi: %s", WIFI_SSID);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  int tries = 0;
  while (WiFi.status() != WL_CONNECTED && tries < 40) {
    delay(500);
    Serial.print(".");
    tries++;
    // Blink LED during connection attempt
    digitalWrite(LED_PIN, tries % 2 == 0 ? HIGH : LOW);
  }

  digitalWrite(LED_PIN, LOW);

  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf("\n✓ Connected! IP: %s\n", WiFi.localIP().toString().c_str());
    tone(BUZZER_PIN, 1500, 100);
  } else {
    Serial.println("\n✗ WiFi failed. Continuing in local-only mode.");
    Serial.println("  (LED/buzzer still work. Check SSID/password.)");
  }
}

/**
 * Slow non-blocking blink — 1 toggle per ~800ms
 * Used for LOW status
 */
void slowBlink() {
  static unsigned long last = 0;
  if (millis() - last > 800) {
    digitalWrite(LED_PIN, !digitalRead(LED_PIN));
    last = millis();
  }
}

/**
 * Fast blink + buzzer beep — every 200ms
 * Used for CRITICAL status
 */
void fastBlinkBuzzer() {
  static unsigned long last  = 0;
  static bool          state = false;
  if (millis() - last > 200) {
    state = !state;
    digitalWrite(LED_PIN, state);
    if (state) tone(BUZZER_PIN, 2400, 150);
    last = millis();
  }
}


// ════════════════════════════════════════════════════════
//  CALIBRATION SKETCH
//  Run this BEFORE the main code to find your CALIBRATION_FACTOR
//  Instructions:
//    1. Upload this (comment out setup() and loop() above)
//    2. Open Serial Monitor at 115200 baud
//    3. Put a known weight (e.g., 500ml bottle = 500g) on load cell
//    4. Note the number printed (e.g., 3525000)
//    5. Divide by weight: 3525000 / 500 = 7050
//    6. Put -7050 in CALIBRATION_FACTOR above
//    7. Delete/comment this section and re-upload the real code
// ════════════════════════════════════════════════════════

/*
void setup() {
  Serial.begin(115200);
  HX711 cal_scale;
  cal_scale.begin(21, 22);
  cal_scale.set_scale();
  cal_scale.tare();
  Serial.println("Put your known weight on the load cell...");
  delay(3000);
  while (true) {
    Serial.printf("Raw: %.0f  (divide by your weight in grams = your factor)\n",
      cal_scale.get_units(10));
    delay(1000);
  }
}
void loop() {}
*/
