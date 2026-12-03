# STAGE 1.6 — HARDWARE VERIFICATION & MILESTONE REPORT

**Project:** IoT-Based Smart Attendance Management System  
**Milestone:** Stage 1.6 — Physical Hardware Verification, End-to-End Integration Audit & Milestone Closure  
**Workspace:** `C:\Projects\Smart-Attendance-System`  
**Audit Date:** 2026-12-03  
**Milestone Status:** **PASS WITH LIMITATIONS — DOCUMENTED**

> [!IMPORTANT]
> **Scope & Evidence Distinction:**
> Stage 1.6 is a verification, security audit, and documentation milestone—not an attendance-write implementation milestone. The active ESP32 firmware (`firmware/esp32_attendance/`) remains in **TEST MODE ONLY** and does not submit `POST /api/scans` requests. All physical hardware observations below are explicitly attributed to **USER-REPORTED PHYSICAL VERIFICATION**, separated from **Antigravity-executed automated tests**, **Antigravity-executed read-only live checks**, **code-inspection findings**, and **unverified/pending Stage 1.7 functionality**.

---

## 1. Project and Milestone Details

| Field | Value |
|---|---|
| **Project Name** | IoT-Based Smart Attendance Management System |
| **Milestone** | Stage 1.6 |
| **Firmware Under Test** | `firmware/esp32_attendance/` (Stage 1.5 Test-Only Readiness) |
| **Target Device ID** | `ESP32_ATTENDANCE_01` |
| **Primary Backend** | Flask REST API (`run.py`, `app/`) with SQLite (`database/attendance.db`) |
| **Secondary Destination** | Google Sheets (outbox queue `sheets_sync_queue`; placeholder config in local `.env`) |

---

## 2. Executive Summary

Physical ESP32 hardware bring-up, Wi-Fi connectivity, Flask backend reachability (`GET /api/health`), hardware device authentication (`GET /api/device/status`), SSD1306 OLED status output, local RC522 RFID detection, and active buzzer acoustic signaling were all **reported as passing by the user** on physical hardware.

Independent Antigravity verification confirmed:
- Read-only `GET /api/health` (HTTP 200) and `GET /api/device/status` (HTTP 401 unauthenticated, HTTP 200 authenticated as `ESP32_ATTENDANCE_01`) over the configured LAN address `192.168.1.4:5000`.
- `50/50` prioritized automated tests (`test_device_status.py`, `test_device_auth.py`, `test_health.py`, `test_esp32_readiness.py`, `tests/firmware_sim/test_firmware_unit.py`) passed.
- `623/649` full-suite tests passed (`26` pre-existing unrelated failures in legacy Google Sheets Milestone 5/6/allocator/claim-fencing/hash tests).
- Production SQLite database (`database/attendance.db`) row counts remained completely unchanged before and after all read-only checks and isolated automated tests (`students: 3`, `class_sessions: 3`, `attendance: 4`, `sheets_sync_queue: 4`).
- No secrets (`.env`, `secrets.h`, Wi-Fi passwords, API keys, `SECRET_KEY`) were exposed in code, logs, or reports.

Because `firmware/esp32_attendance/` intentionally operates in **test-only mode** (no `POST /api/scans` submission), end-to-end physical RFID-to-attendance recording remains unimplemented and is planned for **Stage 1.7**.

---

## 3. User-Reported Physical Test Results (USER-REPORTED PHYSICAL VERIFICATION)

The observations in Sections 3 through 10 summarize physical tests reported directly by the user and were **not** independently witnessed via physical serial/camera capture by Antigravity.

| Component | User-Reported Verification | Result |
|---|---|---|
| **ESP32 DevKit V1** | Firmware uploaded and running | PASS (User-reported) |
| **RC522 RFID Reader** | Card detected | PASS (User-reported) |
| **SSD1306 OLED** | READY status displayed | PASS (User-reported) |
| **Active Buzzer** | Beep observed during RFID detection | PASS (User-reported) |

---

## 4. Firmware Upload Evidence (USER-REPORTED PHYSICAL VERIFICATION)

- **Board Selected:** `ESP32 Dev Module`
- **Chip Detected:** `ESP32-D0WD-V3` (ESP32 revision `3.1`)
- **IDE / Tooling:** Arduino IDE 2
- **Serial Port:** `COM5`
- **Upload Result:** Firmware uploaded successfully; flash verification hash verified; automatic reset completed
- **Reported Memory Usage:** Firmware storage ~80%; global memory ~16%
- **Result:** PASS (User-reported)

---

## 5. ESP32 Wi-Fi Verification (USER-REPORTED PHYSICAL VERIFICATION + Code Inspection)

- **User-Reported Observation:** ESP32 successfully connected to the configured 2.4 GHz Wi-Fi network using local credentials stored in `firmware/esp32_attendance/secrets.h`.
- **Code/Config Inspection (Antigravity):** Confirmed `firmware/esp32_attendance/secrets.h` exists, is excluded from Git via `.gitignore`, and defines non-placeholder `WIFI_SSID`, `WIFI_PASSWORD`, and `DEVICE_API_KEY` (64 chars, matching `.env`). Credential values were never printed.
- **Result:** PASS (User-reported Serial Monitor output; structure verified by Antigravity without exposing secrets)

---

## 6. Backend Connectivity Verification (USER-REPORTED + Antigravity Live Read-Only Check)

- **User-Reported Observation:**
  - Initial attempt while Flask was stopped returned `connection refused`.
  - After starting Flask with `.venv\Scripts\python.exe run.py`, ESP32 Serial Monitor reported: `Backend health check: PASS.`
- **Antigravity Read-Only Verification:**
  - Confirmed `python.exe` listening on `0.0.0.0:5000` (PID `33336`) and laptop Wi-Fi IPv4 `192.168.1.4` matching `BACKEND_HOST` in `firmware/esp32_attendance/config.h`.
  - Executed `GET http://192.168.1.4:5000/api/health` -> **HTTP 200**:
    `{"database":"connected","message":"Smart Attendance API is running","success":true}`
- **Result:** PASS (User-reported ESP32 output + Antigravity live read-only HTTP check)

---

## 7. Device Authentication Verification (USER-REPORTED + Antigravity Live Read-Only Check)

- **User-Reported Observation:**
  - ESP32 Serial Monitor reported: `Device authentication: PASS.` for Device ID `ESP32_ATTENDANCE_01`.
- **Antigravity Read-Only Verification:**
  - Executed unauthenticated `GET http://192.168.1.4:5000/api/device/status` -> **HTTP 401**:
    `{"error":"Unauthorized","message":"Incomplete device credentials: both X-Device-Id and X-API-Key are required.","success":false}`
  - Executed authenticated `GET http://192.168.1.4:5000/api/device/status` (using `ESP32_ATTENDANCE_01` key in memory, never printed) -> **HTTP 200**:
    `{"authenticated":true,"device_id":"ESP32_ATTENDANCE_01","message":"Device authenticated successfully","service":"Smart Attendance API","success":true}`
- **Result:** PASS (User-reported ESP32 output + Antigravity live read-only HTTP check)

---

## 8. OLED Verification (USER-REPORTED PHYSICAL VERIFICATION + Code Inspection)

- **User-Reported Observation:** SSD1306 OLED displayed the READY status (`SYSTEM ONLINE` / `RFID:   READY`) and confirmed visual operation during RFID card presentation.
- **Code Inspection (Antigravity):** `firmware/esp32_attendance/esp32_attendance.ino` configures I2C `SDA=GPIO21`, `SCL=GPIO22`, address `0x3C`, `128x64` resolution (`config.h`), and renders status screens via `updateOLEDStatus()` and `handleLocalTestCardDetection()`.
- **Result:** PASS (User-reported physical observation; pinout and state machine verified by code inspection)

---

## 9. RFID Detection Verification (USER-REPORTED PHYSICAL VERIFICATION + Code Inspection)

- **User-Reported Observation:** User presented an RFID card to the RC522 reader; card detection succeeded.
- **Code Inspection (Antigravity):** `handleLocalTestCardDetection()` in `esp32_attendance.ino` checks `PICC_IsNewCardPresent()` and `PICC_ReadCardSerial()`, immediately calls `PICC_HaltA()` and `PCD_StopCrypto1()`, displays `"CARD DETECTED / TEST MODE ONLY / NO ATTENDANCE SENT"`, and **never** calls `POST /api/scans` or transmits card UIDs.
- **Result:** PASS — TEST MODE ONLY (User-reported physical observation; must not be interpreted as attendance registration)

---

## 10. Buzzer Verification (USER-REPORTED PHYSICAL VERIFICATION + Code Inspection)

- **User-Reported Observation:** Active buzzer beeped during RFID card detection.
- **Code Inspection (Antigravity):** `BUZZER_PIN` (`GPIO 27`) is initialized `OUTPUT` + `LOW` (`setBuzzerState(false)`) immediately at boot in `initializeHardware()`, enforced `LOW` at the top of `loop()`, and pulsed for `STARTUP_BEEP_MS` (`60 ms`) via `safeShortBeep()` on startup and test-mode card detection.
- **Result:** PASS (User-reported physical observation; safe LOW initialization verified by code inspection)

---

## 11. Automated Test Results (Antigravity-Executed)

All automated tests executed against isolated temporary databases (`tmp_path` or disposable test files) without touching `database/attendance.db`.

### 11.1 Prioritized Verification Run

**Command:**
```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_device_status.py tests/test_device_auth.py tests/test_health.py tests/test_esp32_readiness.py tests/firmware_sim/test_firmware_unit.py -v
```

| Test Module | Passed | Failed | Skipped | Notes |
|---|---|---|---|---|
| `tests/test_device_status.py` | 12 | 0 | 0 | Auth, 401/403/429, non-mutation, session isolation |
| `tests/test_device_auth.py` | 14 | 0 | 0 | `DEVICE_API_KEYS` validation, CSRF bypass only on allowed endpoints |
| `tests/test_health.py` | 8 | 0 | 0 | `/api/health`, JSON 404/405/503 handlers |
| `tests/test_esp32_readiness.py` | 14 | 0 | 0 | Source match, rate limits, `run.py` LAN safety, `.env` |
| `tests/firmware_sim/test_firmware_unit.py` | 2 | 0 | 0 | Native C++ host simulation build & execution (for `esp32_attendance_device`) |
| **Total (Prioritized)** | **50** | **0** | **0** | **1 warning** (`google.api_core` Python 3.10 `FutureWarning`) |

### 11.2 Full Test Suite Run

**Command:**
```powershell
.\.venv\Scripts\python.exe -m pytest -v --tb=short
```

- **Collected:** 649 items
- **Passed:** 623 (including `tests/test_attendance.py` 28/28, `tests/test_auth.py` 35/35, `tests/firmware_sim/e2e/` 19/19, `tests/test_integration.py` 5/5, `tests/test_google_sheets.py` 25/25, `tests/test_google_sheets_deterministic_update.py` 21/21)
- **Failed:** 26 (all pre-existing unrelated failures in legacy Google Sheets / manual test DB suites; zero failures in ESP32/auth/attendance/health/firmware-sim)
- **Skipped:** 0
- **Warnings:** 1 (`FutureWarning` from `google.api_core` regarding Python 3.10.11 support)

**Pre-Existing Unrelated Failures Documented:**
1. `tests/test_milestone5_reliability.py` (7 failures): Tests call legacy `append_attendance_batch` / `appended_count` and invoke `move_to_dead_letter()` without the Phase 3 Milestone 5 `claim_token` parameter.
2. `tests/test_milestone6_integration.py` (9 failures): Tests expect legacy `APPEND_FAILED` / `appended_count` and invoke `schedule_retry()` without `claim_token`.
3. `tests/test_settings_sheets_ui.py::test_original_database_remains_untouched` (1 failure): Compares `database/attendance.db` SHA-256 against a hardcoded historical hash (`0F9953D52F...`) that predates the current database state (`EB90061C1F...`).
4. `tests/test_sheets_claim_fencing.py` (3 failures) & `tests/test_sheets_row_allocator.py` (6 failures): Both tests operate against a persistent manual test database (`database/manual_test/...`) rather than fresh per-test temporary DBs, failing state/counter assertions on repeat runs (`next_sheet_row == 37` vs `5`).

---

## 12. Database Before/After Verification (Antigravity-Executed)

Inspected `C:\Projects\Smart-Attendance-System\database\attendance.db` using SQLite read-only URI (`?mode=ro`) before and after all live read-only HTTP checks and automated test runs:

| Table | Count Before | Count After | Delta |
|---|---|---|---|
| `students` | 3 | 3 | 0 |
| `class_sessions` | 3 | 3 | 0 |
| `attendance` | 4 | 4 | 0 |
| `sheets_sync_queue` | 4 (`synced`: 4) | 4 (`synced`: 4) | 0 |
| `admin_users` | 1 | 1 | 0 |
| `sheets_sync_meta` | 1 | 1 | 0 |

**Outcome:** Production SQLite database integrity preserved with zero mutations.

---

## 13. Security Audit Findings (Code Inspection + Live Check)

- **Device Authentication:** Fail-closed `load_device_api_keys()`, constant-time comparison via `hmac.compare_digest()`, strict header validation, and per-IP/per-device rate limiting.
- **Boundary Isolation:** `verify_device_and_csrf()` restricts device credentials strictly to `POST /api/scans` and `GET /api/device/status` (HTTP 403 on all other routes). Browser admin session cookies cannot access `GET /api/device/status` (even with `LOGIN_DISABLED=True`). Partial/invalid device headers never fall back to an admin session.
- **LAN Safety:** `run.py` forcibly disables `FLASK_DEBUG` and Werkzeug debugger/reloader whenever `SERVER_HOST` is non-loopback (`0.0.0.0`).
- **Secrets Hygiene:** `.env`, `credentials/`, and `firmware/esp32_attendance/secrets.h` are in `.gitignore`. Neither firmware Serial/OLED output nor Flask logs print API keys, Wi-Fi passwords, or `SECRET_KEY`.
- **Firewall Posture:** Windows Defender Firewall is enabled across Domain, Private, and Public profiles; Wi-Fi network category is `Private`; inbound allow rules exist specifically for `python.exe` (no broad wildcard port-5000 rule). Note that `python.exe` rules include both `Private` and `Public` profiles.

---

## 14. Known Limitations

1. **Test-Only Firmware:** `firmware/esp32_attendance/` does not yet read/transmit RFID UIDs to `POST /api/scans`.
2. **Plaintext HTTP on LAN:** ESP32 communicates over unencrypted HTTP (`http://192.168.1.4:5000`) during controlled local testing; production requires HTTPS/TLS.
3. **Static DHCP Host IP:** `BACKEND_HOST` is hardcoded to `"192.168.1.4"` in `config.h`; a DHCP lease change requires updating `config.h` and reflashing (or assigning a router DHCP reservation).
4. **In-Memory Rate Limiters:** Rate-limit buckets (`_failed_device_attempts`, `_scan_requests`) reset on server restart and are per-process.
5. **Dual Firmware Directories:** `firmware/esp32_attendance/` (Stage 1.5, `SS=5`, `Buzzer=27`) and `firmware/esp32_attendance_device/` (Milestone 1, `SS=27`, `Buzzer=25`) use different GPIO assignments for SS and Buzzer.
6. **Google Sheets Placeholder Config:** `.env` has a placeholder `GOOGLE_SHEETS_SPREADSHEET_ID` and no `service_account.json` file; SQLite and ESP32 connectivity remain unaffected.
7. **26 Pre-Existing Test Failures:** Legacy Milestone 5/6/row-allocator/claim-fencing/hash tests fail against current Phase 3 Milestone 5 outbox code and persistent manual test DB state.

---

## 15. Remaining Work

- Implement **Stage 1.7** (Controlled RFID-to-Attendance API Integration) on the verified Stage 1.5 hardware pinout (`SS=5`, `Buzzer=27`).
- Add UID reading/normalization, retry-safe deduplication/cooldown, and HTTP status handling (`201`, `401`, `403`, `404`, `409`, `429`, network errors) to `firmware/esp32_attendance/`.
- Perform controlled end-to-end physical attendance write tests in Stage 1.7 against an active test session.
- Reconcile or archive legacy `firmware/esp32_attendance_device/` pin definitions and update legacy Google Sheets tests in a separate cleanup task.

---

## 16. Final Milestone Status

**Status:** **PASS WITH LIMITATIONS — DOCUMENTED**

Physical hardware bring-up, Wi-Fi connectivity, Flask health/authentication endpoints, non-mutating device readiness, database integrity, and security boundaries are verified. The complete RFID-to-attendance write workflow is intentionally unimplemented in Stage 1.6 (test-only firmware) and deferred to Stage 1.7.
