# STAGE 1.6 — MILESTONE HANDOVER & STAGE 1.7 PREPARATION

**Project:** IoT-Based Smart Attendance Management System  
**Completed Milestone:** Stage 1.6 (Physical Hardware Verification, Integration Audit & Documentation)  
**Recommended Next Milestone:** Stage 1.7 — Controlled RFID-to-Attendance API Integration  

---

## 1. Current Project Status

Stage 1.6 is complete with documented limitations (**PASS WITH LIMITATIONS — DOCUMENTED**). Physical ESP32 hardware bring-up, Wi-Fi connectivity, Flask backend health and device authentication (`GET /api/health`, `GET /api/device/status`), OLED feedback, active buzzer signaling, and local RC522 test-mode detection are verified. The production SQLite database (`database/attendance.db`) was preserved untouched throughout verification.

---

## 2. Verified Working Components

### User-Reported Physical Hardware (Stage 1.5 Firmware on ESP32 DevKit V1)
- ESP32 DevKit V1 (`ESP32-D0WD-V3`, rev `3.1`, flashed via Arduino IDE 2 on `COM5`)
- 2.4 GHz Wi-Fi station connection using local `firmware/esp32_attendance/secrets.h`
- Backend health verification (`GET /api/health` -> `Backend health check: PASS.`)
- Device authentication (`GET /api/device/status` as `ESP32_ATTENDANCE_01` -> `Device authentication: PASS.`)
- SSD1306 I2C OLED (`0x3C`, `SDA=21`, `SCL=22`) showing READY / status screens
- RC522 SPI RFID reader (`SS=5`, `RST=4`, `SCK=18`, `MISO=19`, `MOSI=23`, `3.3V`) detecting cards locally
- Active buzzer (`GPIO 27`) beeping on startup and local card detection

### Antigravity-Verified Backend & Automated Coverage
- Live LAN endpoints on `http://192.168.1.4:5000`: `/api/health` (HTTP 200) and `/api/device/status` (HTTP 401 unauthenticated, HTTP 200 authenticated).
- Prioritized test suite: `50/50` passed (`test_device_status.py`, `test_device_auth.py`, `test_health.py`, `test_esp32_readiness.py`, `tests/firmware_sim/test_firmware_unit.py`).
- Core attendance & auth suites in full run: `test_attendance.py` (`28/28`), `test_auth.py` (`35/35`), `tests/firmware_sim/e2e/` (`19/19`).

---

## 3. Existing Code and Important Paths

| Purpose | Path |
|---|---|
| Application Factory | `app/__init__.py` |
| Configuration & Env Validation | `app/config.py` |
| Device & Admin Auth / CSRF / Rate Limits | `app/auth.py` |
| Health Endpoint (`GET /api/health`) | `app/routes/health.py` |
| Device Readiness Endpoint (`GET /api/device/status`) | `app/routes/device.py` |
| Attendance Scan & Query API (`POST /api/scans`, `GET /api/attendance`) | `app/routes/attendance.py` |
| Session Expiry Scheduler | `app/scheduler.py` |
| SQLite Database Layer | `app/database.py` |
| Google Sheets Outbox & Worker | `app/services/sheets_outbox.py`, `app/services/sheets_worker.py`, `app/services/google_sheets.py` |
| LAN Server Entry Point | `run.py` |
| Active Physical Readiness Firmware (Stage 1.5) | `firmware/esp32_attendance/esp32_attendance.ino`, `config.h`, `secrets.example.h`, `secrets.h` (gitignored), `README.md` |
| Legacy Milestone 1 Modular Firmware & Sim Tests | `firmware/esp32_attendance_device/`, `tests/firmware_sim/` |
| Production SQLite Database | `database/attendance.db` |
| Local Environment Secrets (gitignored) | `.env` |

---

## 4. Current Firmware Behavior (`firmware/esp32_attendance/`)

- **Boot:** Initializes `GPIO 27` (`LOW`), Serial (`115200`), OLED (`0x3C`), and RC522 (`VersionReg` check).
- **Network & Auth:** Connects to 2.4 GHz Wi-Fi, validates `GET /api/health` and `GET /api/device/status` using `X-Device-Id` and `X-API-Key`, and refreshes status every `15 s`.
- **RFID Handling:** Test-only (`handleLocalTestCardDetection()`). Detects card presence, halts PICC immediately, displays `"CARD DETECTED / TEST MODE ONLY / NO ATTENDANCE SENT"`, beeps `60 ms`, waits `2000 ms`, and returns to status screen. **Never reads/transmits UIDs and never calls `POST /api/scans`.**

---

## 5. Current Backend Behavior

- Flask binds to `0.0.0.0:5000` with debug mode forcibly disabled (`run.py`).
- `POST /api/scans` is fully implemented and unit/E2E-tested in Python/C++ simulation: validates JSON payload, enforces `source == authenticated_device`, verifies student active status, checks active non-expired session under `BEGIN IMMEDIATE`, enforces `UNIQUE(student_id, session_id)` duplicate protection, records UTC timestamp, and atomically inserts a `pending` row into `sheets_sync_queue`.
- Google Sheets sync runs decoupled from scan requests and does not block local attendance or device readiness when credentials are placeholders.

---

## 6. Outstanding Integration Work

1. Connect the physical ESP32 RFID read loop (`firmware/esp32_attendance/`) to `POST /api/scans` in **Stage 1.7**.
2. Implement uppercase hex UID extraction/normalization, card-removal & UID cooldown debouncing, and JSON response parsing on ESP32.
3. Map backend HTTP outcomes (`201`, `404`, `403`, `409`, `401`, `429`, network errors) to distinct OLED messages and buzzer patterns.
4. Design and verify safe retry / timeout handling so ambiguous network responses do not cause accidental duplicate scans or UI confusion.

---

## 7. Recommended Next Milestone: Stage 1.7 — Controlled RFID-to-Attendance API Integration

### Proposed End-to-End Flow (Planning Only — Not Implemented)
1. ESP32 detects an RFID card via RC522.
2. ESP32 reads and normalizes the RFID UID (uppercase hex string, e.g., `A1B2C3D4`, validated length 4–50).
3. ESP32 sends an authenticated `POST /api/scans` request (`X-Device-Id`, `X-API-Key`, `Content-Type: application/json`) with body `{"card_uid": "<UID>", "source": "ESP32_ATTENDANCE_01"}`.
4. Flask verifies device credentials and confirms `payload["source"] == g.authenticated_device`.
5. Flask looks up the student by normalized `card_uid` and checks `active == 1`.
6. Flask acquires `BEGIN IMMEDIATE`, verifies an active non-expired `class_sessions` row, and checks duplicate attendance for `(student_id, session_id)`.
7. Flask generates the authoritative server UTC timestamp (`YYYY-MM-DDTHH:MM:SZ`).
8. Flask commits the `attendance` row in SQLite.
9. Flask atomically inserts a `pending` row in `sheets_sync_queue` within the same transaction.
10. ESP32 parses the HTTP status code and JSON body (`scan_result`, `student`, `message`).
11. OLED displays the clear outcome (student roll/name on success, or specific reason on error).
12. Buzzer plays a distinct acoustic cue per outcome category.

### Planned API Outcome Mapping

| HTTP / Outcome | Backend `scan_result` | Proposed ESP32 OLED & Buzzer Behavior |
|---|---|---|
| **201 Created** | `SUCCESS` | Display `"PRESENT"` + student roll/name; short success beep |
| **404 Not Found** | `UNKNOWN_CARD` | Display `"UNKNOWN CARD"`; distinct double error beep |
| **403 Forbidden** | `INACTIVE_STUDENT` / `DEVICE_SOURCE_MISMATCH` | Display `"INACTIVE STUDENT"` or `"SOURCE MISMATCH"`; error beep |
| **409 Conflict** | `NO_ACTIVE_SESSION` / `SESSION_EXPIRED` / `DUPLICATE` | Display `"NO SESSION"`, `"SESSION EXPIRED"`, or `"ALREADY MARKED"`; warning beep |
| **401 Unauthorized** | *(Auth failure)* | Display `"DEVICE AUTH FAILED"`; long error tone; mark `deviceAuthenticated = false` |
| **429 Too Many Requests** | `RATE_LIMITED` | Display `"RATE LIMITED"` + wait notice; honor cooldown before next attempt |
| **Network Error / Timeout (`<= 0`)** | *(No HTTP response)* | Display `"SERVER TIMEOUT"` / `"NET ERROR"`; trigger safe bounded retry policy |

### Planned Safe Retry & Anti-Duplicate Design Requirements
- **Card Hold Debounce & Cooldown:** Require card removal (`PICC_IsNewCardPresent()` absent for N consecutive cycles) plus a per-UID cooldown window (e.g., 3–5 seconds) before submitting the same UID again.
- **Ambiguous Timeout Handling:** If `POST /api/scans` times out (`HTTP_TIMEOUT_MS`), **do not** blindly spam retries in a tight loop; allow at most 1 bounded retry after verifying `/api/health`, recognizing that Flask's `UNIQUE(student_id, session_id)` constraint guarantees server-side idempotency against duplicate DB rows (a successful commit before timeout will safely return `409 DUPLICATE` on retry, which firmware should handle gracefully).
- **Rate-Limit Protection:** Never retry `401`, `403`, `404`, `409`, or `429` responses automatically for the same card tap.

---

## 8. Safety Requirements for Stage 1.7

1. **Preserve Physical Pinout:** Keep `RFID_SS_PIN = 5`, `RFID_RST_PIN = 4`, `RFID_SCK_PIN = 18`, `RFID_MISO_PIN = 19`, `RFID_MOSI_PIN = 23`, `OLED_SDA_PIN = 21`, `OLED_SCL_PIN = 22`, `BUZZER_PIN = 27` (`OUTPUT LOW` at boot). Do not overwrite with `esp32_attendance_device` pins (`SS=27`, `Buzzer=25`).
2. **Database Backup & Isolated Testing First:** Back up `database/attendance.db` (or test against a temporary `DATABASE_PATH` override) before executing live physical scan tests.
3. **Never Bypass Auth or Validation:** Keep `X-Device-Id`, `X-API-Key`, and `source` matching intact; never log `DEVICE_API_KEY` or `WIFI_PASSWORD`.
4. **Explicit Firmware Upload Gate:** Obtain user review/approval before flashing updated Stage 1.7 firmware to `COM5`.

---

## 9. Exact Known Limitations

- Current Stage 1.5 firmware on the ESP32 is **test-only** and cannot record attendance.
- Local LAN testing uses plaintext HTTP (`http://192.168.1.4:5000`); HTTPS/TLS is required before production deployment.
- `BACKEND_HOST` (`192.168.1.4`) depends on the laptop's current DHCP IPv4 address.
- Google Sheets sync credentials are currently placeholders (`GOOGLE_SERVICE_ACCOUNT_EXISTS = False`), so cloud sync is inactive while local SQLite remains operational.
- 26 pre-existing legacy Google Sheets / manual-DB tests fail in the full `pytest` run and require separate maintenance outside Stage 1.6.
