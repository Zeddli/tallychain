// scale_test: one sketch to test ALL of the TallyChain hardware wiring
// (load cell, RGB LED, button) with no Wi-Fi needed.
//
// Wiring (see ../README.md for the full table):
//   HX711:  DT -> GPIO 16, SCK -> GPIO 4, VCC -> 3V3, GND -> GND
//   RGB module (common cathode, pins "- R G B", built-in resistors):
//           "-" -> GND, R -> GPIO 18, G -> GPIO 19, B -> GPIO 21, HIGH = on
//   Button: GPIO 22 (INPUT_PULLUP) -> one leg, other leg -> GND
//
// Serial monitor at 115200. Commands:
//   t        = tare (empty plate)
//   c<grams> = calibrate with a known weight now on the plate, e.g. c100
// Prints raw reading + grams every 500 ms.

#include "HX711.h"

const int PIN_DT = 16;
const int PIN_SCK = 4;
const int PIN_BTN = 22;
const int PIN_R = 18;
const int PIN_G = 19;
const int PIN_B = 21;

// Purely a starting guess: always run the c<grams> calibration to find yours.
const float DEFAULT_CAL_FACTOR = 2280.0f;

HX711 scale;

int lastBtn = HIGH;

void ledOff() {
  digitalWrite(PIN_R, LOW);
  digitalWrite(PIN_G, LOW);
  digitalWrite(PIN_B, LOW);
}

void ledBlink(int pin, const char* name) {
  Serial.print("LED ");
  Serial.println(name);
  digitalWrite(pin, HIGH);
  delay(400);
  digitalWrite(pin, LOW);
  delay(100);
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_BTN, INPUT_PULLUP);
  pinMode(PIN_R, OUTPUT);
  pinMode(PIN_G, OUTPUT);
  pinMode(PIN_B, OUTPUT);
  ledOff();

  // LED wiring test: one blink of each colour.
  ledBlink(PIN_R, "red");
  ledBlink(PIN_G, "green");
  ledBlink(PIN_B, "blue");

  scale.begin(PIN_DT, PIN_SCK);
  bool found = false;
  for (int i = 0; i < 30 && !found; i++) {
    found = scale.is_ready();
    if (!found) delay(100);
  }
  if (!found) {
    Serial.println("HX711 NOT FOUND - check DT=GPIO16, SCK=GPIO4 wiring");
  } else {
    Serial.println("HX711 found");
    scale.set_scale(DEFAULT_CAL_FACTOR);
    scale.tare();
    Serial.println("Tared at boot (plate empty = 0 g)");
  }
  Serial.println("Commands: t = tare | c<grams> = calibrate, e.g. c100");
}

void loop() {
  // Serial commands.
  if (Serial.available()) {
    char cmd = Serial.read();
    if (cmd == 't') {
      scale.tare();
      Serial.println("Tared (plate empty, right?)");
    } else if (cmd == 'c') {
      float known = Serial.parseFloat();
      if (known > 0 && scale.is_ready()) {
        float factor = scale.get_value(10) / known;
        scale.set_scale(factor);
        Serial.print("Calibration factor: ");
        Serial.println(factor, 1);
        Serial.println("Put this in firmware/tallynode/secrets.h as CAL_FACTOR");
      } else {
        Serial.println("Usage: put the known weight on the plate, then e.g. c100");
      }
    }
  }

  // Raw reading + grams every 500 ms.
  if (scale.is_ready()) {
    long raw = scale.get_value(1);
    float grams = scale.get_units(1);
    Serial.print("raw=");
    Serial.print(raw);
    Serial.print("  grams=");
    Serial.println(grams, 1);
  }
  delay(500);

  // Button wiring test: print on press (LOW).
  int btn = digitalRead(PIN_BTN);
  if (btn == LOW && lastBtn == HIGH) {
    delay(30);  // settle bounce
    if (digitalRead(PIN_BTN) == LOW) Serial.println("button pressed");
  }
  lastBtn = btn;
}
