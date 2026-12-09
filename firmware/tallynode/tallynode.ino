// tallynode: the ONE combined TallyChain firmware (ESP32 DevKit V1).
// Runs the smart pick face (load cell under RACK-A) AND the smart trolley
// T3 (button + RGB LED) on a single board.
//
// Wiring: DT=GPIO 16, SCK=GPIO 4, R=25, G=26, B=27 (common cathode,
// HIGH = on), button GPIO 22 -> GND (INPUT_PULLUP). See ../README.md.
//
// Requires firmware/tallynode/secrets.h (copy from ../secrets.h.example).
//
// Behaviour:
// - scale: POST /scale {"location":"RACK-A","sku":"MILO-24","grams":g}
//   every 1 s when the reading changed more than 20 g.
// - button: 50 ms debounce -> POST /trolleys/T3/button (completes an
//   accepted task on the backend).
// - LED, from GET /trolleys/T3/task (polled every 1 s):
//     blue       = open or accepted task
//     green 2 s  = task just went done
//     red blink  = Wi-Fi down or last API call failed
//     off        = no task
// Everything is non-blocking (millis timers); HTTP timeouts are 800 ms.

#include <WiFi.h>
#include <HTTPClient.h>
#include "HX711.h"
#include "secrets.h"

// ---- pins ----
const int PIN_DT = 16;
const int PIN_SCK = 4;
const int PIN_BTN = 22;
const int PIN_R = 18;
const int PIN_G = 19;
const int PIN_B = 21;

// ---- constants ----
const char* LOCATION = "RACK-A";   // pick face; the load cell sits here
const char* SKU = "MILO-24";       // the one SKU weighed by this load cell
const char* TROLLEY_ID = "T3";
const float SCALE_DELTA_G = 20.0;  // only post when weight moved this much
const unsigned long SCALE_PERIOD_MS = 1000;
const unsigned long POLL_PERIOD_MS = 1000;
const unsigned long DEBOUNCE_MS = 50;
const unsigned long HTTP_TIMEOUT_MS = 800;
const unsigned long GREEN_MS = 2000;
const unsigned long RED_MS = 2000;   // red blink window after an API error
const unsigned long WIFI_RETRY_MS = 5000;

HX711 scale;

// ---- timers / state ----
unsigned long lastScaleMs = 0;
unsigned long lastPollMs = 0;
unsigned long lastWifiTryMs = 0;
float lastSentG = 0.0;
bool scaleHasReading = false;

int btnReading = HIGH;
int btnState = HIGH;
unsigned long lastDebounceMs = 0;

enum TaskLedState { TS_NONE, TS_OPEN, TS_DONE };
TaskLedState taskStatus = TS_NONE;

unsigned long greenUntilMs = 0;
unsigned long redUntilMs = 0;

// ---- LED helpers (common cathode: HIGH = on) ----
void setLed(bool r, bool g, bool b) {
  digitalWrite(PIN_R, r ? HIGH : LOW);
  digitalWrite(PIN_G, g ? HIGH : LOW);
  digitalWrite(PIN_B, b ? HIGH : LOW);
}

void ledTick() {
  unsigned long now = millis();
  bool wifiDown = WiFi.status() != WL_CONNECTED;
  if (wifiDown || now < redUntilMs) {
    // red blink (2 Hz)
    bool on = (now / 250) % 2 == 0;
    setLed(on, false, false);
  } else if (now < greenUntilMs) {
    setLed(false, true, false);
  } else if (taskStatus == TS_OPEN) {
    setLed(false, false, true);
  } else {
    setLed(false, false, false);
  }
}

// ---- Wi-Fi ----
void wifiConnectBlocking() {
  Serial.print("Wi-Fi connecting to ");
  Serial.println(WIFI_SSID);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  for (int i = 0; i < 40 && WiFi.status() != WL_CONNECTED; i++) {
    delay(250);
    Serial.print('.');
  }
  if (WiFi.status() == WL_CONNECTED) {
    Serial.print("\nWi-Fi up, IP ");
    Serial.println(WiFi.localIP());
  } else {
    Serial.println("\nWi-Fi not connected yet; will keep retrying");
  }
}

void ensureWifi(unsigned long now) {
  if (WiFi.status() == WL_CONNECTED) return;
  if (now - lastWifiTryMs < WIFI_RETRY_MS) return;
  lastWifiTryMs = now;
  Serial.println("Wi-Fi down, retrying...");
  WiFi.disconnect();
  WiFi.begin(WIFI_SSID, WIFI_PASS);
}

void apiFailed(const char* what, int code) {
  Serial.print(what);
  Serial.print(" failed: ");
  Serial.println(code);
  redUntilMs = millis() + RED_MS;
}

// ---- HTTP ----
bool httpPost(const char* path, const String& body) {
  if (WiFi.status() != WL_CONNECTED) return false;
  HTTPClient http;
  http.setConnectTimeout(HTTP_TIMEOUT_MS);
  http.setTimeout(HTTP_TIMEOUT_MS);
  String url = String("http://") + API_HOST + ":" + API_PORT + path;
  http.begin(url);
  http.addHeader("Content-Type", "application/json");
  int code = http.POST(body);
  http.end();
  if (code <= 0 || code >= 400) {
    apiFailed("POST", code);
    return false;
  }
  return true;
}

// ---- scale part (smart pick face) ----
void scaleTick(unsigned long now) {
  if (now - lastScaleMs < SCALE_PERIOD_MS) return;
  lastScaleMs = now;
  if (!scale.is_ready()) return;
  float g = scale.get_units(1);
  if (scaleHasReading && fabs(g - lastSentG) <= SCALE_DELTA_G) return;
  String body = String("{\"location\":\"") + LOCATION + "\",\"sku\":\"" + SKU +
                "\",\"grams\":" + String(g, 1) + "}";
  Serial.print("POST /scale ");
  Serial.println(body);
  if (httpPost("/scale", body)) {
    lastSentG = g;
    scaleHasReading = true;
  }
}

// ---- trolley part (T3) ----
void postButton() {
  Serial.println("POST /trolleys/T3/button");
  httpPost("/trolleys/T3/button", "{}");
}

void buttonTick(unsigned long now) {
  int reading = digitalRead(PIN_BTN);
  if (reading != btnReading) {
    lastDebounceMs = now;
  }
  if (now - lastDebounceMs > DEBOUNCE_MS && reading != btnState) {
    btnState = reading;
    if (btnState == LOW) postButton();
  }
  btnReading = reading;
}

void pollTaskTick(unsigned long now) {
  if (now - lastPollMs < POLL_PERIOD_MS) return;
  lastPollMs = now;
  if (WiFi.status() != WL_CONNECTED) return;
  HTTPClient http;
  http.setConnectTimeout(HTTP_TIMEOUT_MS);
  http.setTimeout(HTTP_TIMEOUT_MS);
  String url = String("http://") + API_HOST + ":" + API_PORT +
               "/trolleys/" + TROLLEY_ID + "/task";
  http.begin(url);
  int code = http.GET();
  if (code != 200) {
    http.end();
    apiFailed("GET task", code);
    return;
  }
  String body = http.getString();
  http.end();
  // The endpoint replies {"task_id":...,"status":"..."}; a substring check
  // avoids pulling a JSON parser onto the ESP32.
  TaskLedState next;
  if (body.indexOf("\"status\":\"open\"") >= 0 ||
      body.indexOf("\"status\":\"accepted\"") >= 0) {
    next = TS_OPEN;
  } else if (body.indexOf("\"status\":\"done\"") >= 0) {
    next = TS_DONE;
  } else {
    next = TS_NONE;
  }
  if (next == TS_DONE && taskStatus != TS_DONE) {
    greenUntilMs = millis() + GREEN_MS;  // green 2 s after done
  }
  taskStatus = next;
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_BTN, INPUT_PULLUP);
  pinMode(PIN_R, OUTPUT);
  pinMode(PIN_G, OUTPUT);
  pinMode(PIN_B, OUTPUT);
  setLed(false, false, false);

  scale.begin(PIN_DT, PIN_SCK);
  bool found = false;
  for (int i = 0; i < 30 && !found; i++) {
    found = scale.is_ready();
    if (!found) delay(100);
  }
  if (found) {
    scale.set_scale(CAL_FACTOR);
    scale.tare();
    Serial.println("HX711 ready, tared (RACK-A pick face)");
  } else {
    Serial.println("HX711 NOT FOUND - check DT=GPIO16, SCK=GPIO4 wiring");
  }

  wifiConnectBlocking();
}

void loop() {
  unsigned long now = millis();
  ensureWifi(now);
  buttonTick(now);
  scaleTick(now);
  pollTaskTick(now);
  ledTick();
}
