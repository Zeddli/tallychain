# TallyChain firmware

One ESP32 DevKit V1 (30-pin, CH340 USB chip) runs **both** the smart pick
face (load cell under Rack A) **and** the smart trolley T3 (button + RGB
LED). Two sketches live here:

- `scale_test/scale_test.ino` - wiring test, no Wi-Fi needed. Flash this
  first.
- `tallynode/tallynode.ino` - the real combined firmware (needs
  `secrets.h`).

## Wiring

| Part | Pin on the part | ESP32 pin |
|---|---|---|
| HX711 (load cell amp) | DT | GPIO 16 |
| HX711 | SCK | GPIO 4 |
| HX711 | VCC | 3V3 |
| HX711 | GND | GND |
| RGB LED module (pins "- R G B", common cathode, built-in resistors) | - | GND |
| RGB LED module | R | GPIO 25 |
| RGB LED module | G | GPIO 26 |
| RGB LED module | B | GPIO 27 |
| Button | one leg | GPIO 13 |
| Button | other leg | GND |

Notes:
- The RGB module is NOT a WS2812 strip. It is common cathode with resistors
  already on board, so HIGH = colour on. Just drive the pins HIGH/LOW.
- The button uses the ESP32's internal pull-up (INPUT_PULLUP), so it reads
  LOW when pressed. It must NOT be on GPIO 4 - HX711 SCK already owns that
  pin.

## Arduino IDE setup (one time)

1. File > Preferences > Additional Board Manager URLs, add:
   `https://espressif.github.io/arduino-esp32/package_esp32_index.json`
2. Tools > Board > Boards Manager: search "esp32", install
   "esp32 by Espressif Systems".
3. Tools > Manage Libraries: search "HX711", install **"HX711" by Bogdan
   Necula** (the sketch uses `HX711.h` with `scale.begin(DT, SCK)`).
4. Tools > Board > esp32 > **"ESP32 Dev Module"**.
5. If uploads keep failing, set Tools > Upload Speed to **115200** (the
   default 921600 is often too fast through the CH340).
6. CH340 driver: if no COM port shows up in Tools > Port, the USB chip's
   driver is missing. Install the "CH341SER" driver for your OS, then
   restart the Arduino IDE.

## Uploading

1. Plug in the board with a data USB cable.
2. Click Upload. When the bottom bar says **"Connecting..."**, hold the
   **BOOT** button on the board until the upload starts (it will say
   "Writing at 0x..."), then release.
3. Open Tools > Serial Monitor, set it to **115200 baud**.

## Step 1: test the wiring with scale_test

Open `scale_test/scale_test.ino` and upload. On boot the LED blinks red,
green, blue once each and the sketch tares the scale.

- **Red/green/blue blinks** = LED wiring OK.
- **"HX711 found"** in the monitor = load cell wiring OK. If it says
  "HX711 NOT FOUND", swap DT/SCK wires and re-check power.
- **Press the button** - the monitor prints "button pressed".
- Put a known weight on the plate (e.g. one filled demo carton, weighed on
  a kitchen scale - say it is 100 g). Type `c100` in the Serial Monitor
  send box and press Enter. The sketch prints the **calibration factor**.
- Type `t` to re-tare (plate empty) any time. Raw and grams print every
  500 ms.

## Step 2: the real firmware (tallynode)

1. Copy `firmware/secrets.h.example` to `firmware/tallynode/secrets.h`.
2. Fill in: `WIFI_SSID`, `WIFI_PASS`, `API_HOST` (the laptop's IP running
   the backend, e.g. "192.168.1.111"), `API_PORT` (8000), and the
   `CAL_FACTOR` you got from the scale_test calibration.
3. Open `tallynode/tallynode.ino` and upload (same board settings).

What it does, all on one board:

- **Scale**: tares at boot; posts every 1 s to `/scale` when the weight on
  the plate changes by more than 20 g. The backend turns grams into a
  carton count for Rack A.
- **Button**: a pressed button (50 ms debounce) posts `/trolleys/T3/button`
  - that completes an accepted task.
- **LED** (polls `/trolleys/T3/task` every second):
  - solid **blue** = an open or accepted task for T3,
  - **green** for 2 s = the task just finished,
  - blinking **red** = Wi-Fi down or the backend could not be reached,
  - **off** = nothing happening.
