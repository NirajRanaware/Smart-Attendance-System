# ESP32 Smart Attendance Firmware — Stage 1.5 (Test-Only Readiness)

> [!IMPORTANT]
> **Stage 1.5 Test-Only Scope:** This firmware verifies Wi-Fi connectivity, backend health (`GET /api/health`), device authentication (`GET /api/device/status`), SSD1306 OLED status output, and local RC522 RFID detection **only**. It **does not** submit `POST /api/scans` and **never** creates attendance records or outbox jobs.

---

## 1. Directory Structure

```text
firmware/esp32_attendance/
├── esp32_attendance.ino   # Main Arduino sketch (Stage 1.5 readiness & safe diagnostics)
├── config.h               # Non-secret backend IP/port, GPIO pins, timeouts, intervals
├── secrets.example.h      # Credential placeholder template (safe for Git)
├── secrets.h              # Local-only Wi-Fi & Device API Key (EXCLUDED from Git)
└── README.md              # Setup, wiring, compile, upload, and troubleshooting guide
```

---

## 2. Arduino IDE 2 Board & Library Requirements

- **Board Package:** `esp32` by Espressif Systems (verified with `esp32:esp32` `4.0.0`)
- **Board Selection:** `ESP32 Dev Module` (Target architecture: `ESP32-WROOM-32`)
- **Required Libraries:**
  - Built-in with ESP32 Arduino core: `WiFi.h`, `HTTPClient.h`, `WiFiClient.h`, `SPI.h`, `Wire.h`
  - Library Manager:
    - `MFRC522` (by GithubCommunity, e.g. `1.4.12`)
    - `Adafruit GFX Library` (e.g. `2.0.0`)
    - `Adafruit SSD1306` (e.g. `2.5.18`)
    - `Adafruit BusIO` (installed automatically as a dependency)

---

## 3. Configuration Instructions

### 3.1 Wi-Fi Credentials (`secrets.h`)
1. If `secrets.h` does not exist, copy `secrets.example.h` to `secrets.h`:
   ```powershell
   Copy-Item firmware\esp32_attendance\secrets.example.h firmware\esp32_attendance\secrets.h
   ```
2. Open `firmware/esp32_attendance/secrets.h` and set your **2.4 GHz** Wi-Fi network credentials:
   ```cpp
   #define WIFI_SSID       "Your_2_4GHz_WiFi_Name"
   #define WIFI_PASSWORD   "Your_WiFi_Password"
   ```
   *(ESP32 DevKit V1 supports 2.4 GHz Wi-Fi only, not 5 GHz.)*

### 3.2 Device API Key (`secrets.h`)
- Set `DEVICE_API_KEY` in `firmware/esp32_attendance/secrets.h` to match `DEVICE_API_KEYS["ESP32_ATTENDANCE_01"]` in the project root `.env` file (minimum 32 characters).
- Never commit `secrets.h` or `.env`, and never print or share the key.

### 3.3 Backend IP Address (`config.h`)
- Edit `BACKEND_HOST` in `firmware/esp32_attendance/config.h` (default `192.168.1.4`, port `5000`).
- Because laptop Wi-Fi IPv4 addresses are typically assigned via DHCP, verify your current IPv4 with `ipconfig` on Windows before compiling/testing.

---

## 4. Hardware GPIO Wiring Reference

> [!CAUTION]
> **3.3V Safety:** Never apply 5V to any ESP32 GPIO pin, and **never** connect the RC522 `VCC` pin to 5V/VIN. All modules share common `GND` and use `3.3V`.

### RC522 RFID Reader (SPI)
| RC522 Pin | ESP32 GPIO |
| :--- | :--- |
| SDA / SS | **GPIO 5** |
| SCK | **GPIO 18** |
| MOSI | **GPIO 23** |
| MISO | **GPIO 19** |
| RST | **GPIO 4** |
| IRQ | Unused |
| VCC / GND | **3.3V** / **GND** |

### SSD1306 128x64 OLED (I2C, `0x3C`)
| OLED Pin | ESP32 GPIO |
| :--- | :--- |
| SDA | **GPIO 21** |
| SCL | **GPIO 22** |
| VCC / GND | **3.3V** / **GND** |

### 3.3V Active Buzzer
| Buzzer Pin | ESP32 GPIO |
| :--- | :--- |
| Signal | **GPIO 27** (initialized `OUTPUT` + `LOW` immediately at boot) |
| VCC / GND | **3.3V** / **GND** |

---

## 5. Compilation & Manual Upload Instructions

### Option A: Compile via Bundled `arduino-cli`
```powershell
.\tools\arduino-cli\arduino-cli.exe compile --fqbn esp32:esp32:esp32 firmware\esp32_attendance
```

### Option B: Compile & Upload Manually via Arduino IDE 2
1. Open `firmware/esp32_attendance/esp32_attendance.ino` in **Arduino IDE 2**.
2. Select **Tools -> Board -> esp32 -> ESP32 Dev Module**.
3. Connect the ESP32 DevKit V1 via USB and detect the active COM port under **Tools -> Port** (do not assume `COM5` remains fixed).
4. Click **Verify** (Compile), then **Upload** (hold the **BOOT** button briefly if prompted `Connecting........`).
5. Open **Tools -> Serial Monitor** at **`115200` baud**.

---

## 6. Expected OLED & Serial Messages

- **Startup Sequence:**
  1. `SMART ATTENDANCE / Initializing... / Hardware startup`
  2. `SMART ATTENDANCE / Connecting WiFi... / Please wait`
  3. `SMART ATTENDANCE / WiFi Connected / IP: <ESP32 IP>`
  4. `SMART ATTENDANCE / Checking Server... / 192.168.1.4`
  5. `SMART ATTENDANCE / Device Auth... / Verifying identity`
  6. `SMART ATTENDANCE / SYSTEM ONLINE / WiFi: CONNECTED / Server: CONNECTED / Device: VERIFIED / RFID: READY`
- **Local Card Tap (Test Mode Only):**
  `CARD DETECTED / TEST MODE ONLY / NO ATTENDANCE SENT` (returns to status screen after 2 seconds; no network scan submitted).
- **Failure Screens:** `WIFI FAILED`, `SERVER UNREACHABLE`, `DEVICE AUTH FAILED`, `RFID INIT FAILED`.

---

## 7. Troubleshooting

- **`WIFI FAILED`:** Confirm `WIFI_SSID` and `WIFI_PASSWORD` in `secrets.h` and verify the router provides a **2.4 GHz** SSID.
- **`SERVER UNREACHABLE`:** Confirm the Flask server is running (`.\.venv\Scripts\python.exe run.py` with `SERVER_HOST=0.0.0.0`), check `ipconfig` matches `BACKEND_HOST` in `config.h`, and ensure Windows Firewall allows inbound TCP port `5000` on the Private Wi-Fi profile.
- **`DEVICE AUTH FAILED`:** Verify `DEVICE_ID` (`ESP32_ATTENDANCE_01`) and `DEVICE_API_KEY` in `secrets.h` match `DEVICE_API_KEYS` in `.env` (no trailing whitespace or typos). If HTTP `429` occurs after repeated failures, wait for the rate-limit window or restart the local test server.
- **`RFID INIT FAILED`:** Check `3.3V` power, common `GND`, and SPI pins (`SS=5`, `RST=4`, `SCK=18`, `MISO=19`, `MOSI=23`).

---

## 8. Security Warnings

- **Keep `secrets.h` private:** Never commit `secrets.h` to Git.
- **Plaintext HTTP on LAN:** Stage 1.5 uses HTTP over your local Wi-Fi network strictly for controlled local testing. Production deployments must use HTTPS/TLS.
- **No Credentials in Logs/Display:** Serial Monitor and OLED output intentionally omit Wi-Fi passwords and API keys.
