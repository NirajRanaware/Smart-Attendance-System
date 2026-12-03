# STAGE 1.6 — END-TO-END INTEGRATION & SECURITY AUDIT

**Project:** IoT-Based Smart Attendance Management System  
**Milestone:** Stage 1.6  
**Scope:** Backend (`app/`), Entry Point (`run.py`), Physical Readiness Firmware (`firmware/esp32_attendance/`), Network & Firewall Posture, Database & Google Sheets Boundaries  

---

## 1. Existing Architecture

The system follows a **SQLite-authoritative, decoupled outbox** architecture:

```text
+---------------------------+        HTTP / LAN (Wi-Fi)         +----------------------------------+
| ESP32 DevKit V1           |  GET /api/health                  | Flask REST API (run.py -> app/)  |
| (firmware/esp32_attendance| --------------------------------> |  - auth.py (Device & Admin Auth) |
|  Stage 1.5 Test-Only)     |  GET /api/device/status           |  - routes/health.py              |
|  - RC522 RFID (VSPI)      |  (X-Device-Id, X-API-Key)         |  - routes/device.py              |
|  - SSD1306 OLED (I2C)     | <-------------------------------- |  - routes/attendance.py          |
|  - Active Buzzer (GPIO27) |        JSON Status Response       |  - scheduler.py (Session Expiry) |
+---------------------------+                                   +----------------+-----------------+
                                                                                 |
                                                                   Authoritative | Transaction
                                                                                 v
+---------------------------+     Decoupled Worker (Outbox)     +----------------------------------+
| Google Sheets             | <-------------------------------- | SQLite (database/attendance.db)  |
| (Secondary Reporting)     |   services/sheets_worker.py       |  - students, class_sessions      |
| Attendance_Log!A{row}:I   |   services/sheets_outbox.py       |  - attendance, sheets_sync_queue |
+---------------------------+                                   +----------------------------------+
```

### Verified Physical Hardware Mapping (`firmware/esp32_attendance/config.h`)

| Hardware Signal | Configured Pin / Value | Matches Section 3 Spec |
|---|---|---|
| RC522 SS / SDA | `GPIO 5` (`RFID_SS_PIN`) | Yes |
| RC522 RST | `GPIO 4` (`RFID_RST_PIN`) | Yes |
| RC522 SCK | `GPIO 18` (`RFID_SCK_PIN`) | Yes |
| RC522 MISO | `GPIO 19` (`RFID_MISO_PIN`) | Yes |
| RC522 MOSI | `GPIO 23` (`RFID_MOSI_PIN`) | Yes |
| SSD1306 OLED SDA | `GPIO 21` (`OLED_SDA_PIN`) | Yes |
| SSD1306 OLED SCL | `GPIO 22` (`OLED_SCL_PIN`) | Yes |
| SSD1306 I2C Address | `0x3C` (`OLED_I2C_ADDRESS`) | Yes |
| Active Buzzer Signal | `GPIO 27` (`BUZZER_PIN`, `BUZZER_ACTIVE_HIGH = true`) | Yes |
| Module Power Supply | `3.3V` common rail (documented in `README.md` & `.ino`) | Yes |

> [!WARNING]
> **Divergence with Legacy Firmware Directory:** An earlier Milestone 1 modular codebase exists in `firmware/esp32_attendance_device/` with `RFID_SS_PIN = 27` and `BUZZER_PIN = 25`. Do **not** compile or flash `esp32_attendance_device/` onto the current Stage 1.5/1.6 breadboard without updating its pin constants to match `firmware/esp32_attendance/config.h`.

---

## 2. Firmware / Backend Communication Flow

In `firmware/esp32_attendance/esp32_attendance.ino`:
1. **`initializeHardware()`**: Sets `GPIO 27` (`BUZZER_PIN`) to `OUTPUT` + `LOW` immediately, initializes Serial (`115200`), initializes SSD1306 OLED (`Wire.begin(21, 22)`, `0x3C`), sounds a `60 ms` startup beep, and initializes RC522 over VSPI (verifying `MFRC522::VersionReg` is neither `0x00` nor `0xFF`).
2. **`connectToWiFi()`**: Validates `WIFI_SSID` is non-empty and not the placeholder `"YOUR_WIFI_SSID"`, connects in `WIFI_STA` mode with a `15,000 ms` timeout.
3. **`checkBackendHealth()`**: Sends `GET http://<BACKEND_HOST>:<BACKEND_PORT>/api/health` (`HTTP_TIMEOUT_MS = 5000`), verifying HTTP `200` and JSON fields `"success":true` and `"database":"connected"`.
4. **`authenticateDevice()`**: Verifies `DEVICE_API_KEY` length `>= 32` and non-placeholder, then sends `GET http://<BACKEND_HOST>:<BACKEND_PORT>/api/device/status` with `X-Device-Id` and `X-API-Key` headers, checking HTTP `200` and `"success":true`, `"authenticated":true`, `"device_id":"ESP32_ATTENDANCE_01"`.
5. **`loop()`**:
   - Forces `setBuzzerState(false)` (`LOW`) on every iteration.
   - Checks Wi-Fi state; if disconnected, clears `serverReachable` and `deviceAuthenticated` and calls `reconnectWiFi()` (throttled every `10,000 ms`).
   - Every `15,000 ms` (`STATUS_REFRESH_INTERVAL_MS`), refreshes `/api/health` and `/api/device/status`; updates OLED/Serial only on state change.
   - Polls `handleLocalTestCardDetection()` for local RC522 card presence without reading/transmitting UIDs.

---

## 3. Device Authentication Flow

1. **Configuration Loading (`app/config.py`)**:
   - `load_device_api_keys()` parses `DEVICE_API_KEYS` JSON with duplicate-key rejection and `validate_device_api_keys()` (enforces `device_id` length `3..50`, regex `^[A-Za-z0-9_-]+$`, and `api_key` length `>= 32`).
   - Empty or unset `DEVICE_API_KEYS` returns `{}` (fail-closed).
   - Verified in local `.env`: `ESP32_ATTENDANCE_01` is configured with a 64-character key matching `firmware/esp32_attendance/secrets.h`.
2. **Pre-Request Guard (`app/auth.py::verify_device_and_csrf`)**:
   - Any request containing `X-Device-Id` or `X-API-Key` is restricted strictly to `DEVICE_ALLOWED_ENDPOINTS`: `{("/api/scans", "POST"), ("/api/device/status", "GET")}`. All other routes/methods return **HTTP 403 Forbidden**.
   - Calls `authenticate_device_request()`:
     - Checks per-IP failed-attempt rate limit (`10` failures / `300 s`, ignoring `X-Forwarded-For` unless `TRUSTED_PROXIES` matches `request.remote_addr`).
     - Rejects missing or whitespace-only headers with **HTTP 401**.
     - Validates `device_id` existence and compares `api_key` using constant-time `hmac.compare_digest()`.
     - On success, resets failed-attempt counter, sets `g.authenticated_device = dev_id` and `g.is_device_authenticated = True`, and bypasses browser CSRF checks.
3. **Route Decorators**:
   - `@device_auth_required` (`GET /api/device/status`): Accepts only `g.is_device_authenticated`; never accepts admin cookie sessions or `LOGIN_DISABLED`.
   - `@scan_auth_required` (`POST /api/scans`): Accepts authenticated hardware device OR authenticated admin session (with CSRF), and explicitly blocks fallback to admin session if any device header was supplied.

---

## 4. API Endpoint Audit

### `GET /api/health` (`app/routes/health.py`)
- Intentionally public; executes `SELECT 1;` against SQLite.
- Returns HTTP `200` (`{"success": true, "message": "Smart Attendance API is running", "database": "connected"}`) or HTTP `503` on database failure.
- Non-mutating.

### `GET /api/device/status` (`app/routes/device.py`)
- Protected by `@device_auth_required` and `verify_device_and_csrf()`.
- Enforces sliding-window rate limit via `check_and_record_scan_rate_limit(f"device_status:{device_id}")` (`120` requests / `60 s` by default; returns HTTP `429` + `Retry-After`).
- Reads `device_id` exclusively from `g.authenticated_device` (verified context, ignoring query/body parameters).
- Does **not** import `get_db`, touch SQLite, create attendance records, or insert `sheets_sync_queue` rows.
- Actual HTTP 200 payload verified in code and live test:
  ```json
  {
    "success": true,
    "authenticated": true,
    "device_id": "ESP32_ATTENDANCE_01",
    "message": "Device authenticated successfully",
    "service": "Smart Attendance API"
  }
  ```

### `POST /api/scans` (`app/routes/attendance.py`)
- Protected by `@scan_auth_required`.
- Enforces `source == g.authenticated_device` (`HTTP 403`, `scan_result: "DEVICE_SOURCE_MISMATCH"`) when `g.is_device_authenticated` is true, preventing device impersonation.
- Uses `BEGIN IMMEDIATE` transaction serialization, checks student existence/active status, active session & expiry (`is_session_expired`), duplicate prevention (`UNIQUE(student_id, session_id)`), server-generated UTC timestamp, and atomic outbox insertion into `sheets_sync_queue`.
- Not called by `firmware/esp32_attendance/` in Stage 1.5/1.6.

---

## 5. RFID Processing Audit (Test-Only Verification)

Code inspection of `handleLocalTestCardDetection()` (`firmware/esp32_attendance/esp32_attendance.ino:511-533`) confirms:
1. Card detection is strictly local (`PICC_IsNewCardPresent()` + `PICC_ReadCardSerial()`).
2. `PICC_HaltA()` and `PCD_StopCrypto1()` are called immediately after detection, followed by a `2000 ms` (`CARD_NOTICE_DURATION_MS`) display hold.
3. Card UID bytes (`rfid.uid.uidByte`) are **never** formatted, logged to Serial, shown on OLED, or transmitted over HTTP.
4. No `POST /api/scans` code path exists in `firmware/esp32_attendance/`.
5. Firmware does not access SQLite or bypass Flask validation.
6. Test-only mode is explicitly displayed on OLED (`"CARD DETECTED / TEST MODE ONLY / NO ATTENDANCE SENT"`), Serial Monitor, and `firmware/esp32_attendance/README.md`.

---

## 6. Network Configuration Audit

| Parameter | Audited State | Status |
|---|---|---|
| Firmware `BACKEND_HOST` | `192.168.1.4` (`config.h`) | Matches current laptop Wi-Fi IPv4 (`192.168.1.4/24`) |
| Firmware `BACKEND_PORT` | `5000` (`config.h`) | Matches `.env` `SERVER_PORT=5000` |
| Backend Bind Host | `0.0.0.0` (`.env` `SERVER_HOST`, confirmed listening PID `33336`) | Active on LAN |
| Flask Debug Mode | `false` (`.env` + forced off in `run.py` for non-loopback hosts) | Safe |
| Wi-Fi Network Profile | `Private` (`InterfaceAlias: Wi-Fi`) | Appropriate for controlled LAN test |
| Windows Firewall | Enabled on `Domain`, `Private`, `Public` | Enabled (never disabled) |
| Firewall Inbound Rules | Specific `python.exe` allow rules (`Inbound`, `Allow`, `Private, Public`); no broad port-5000 wildcard rule | Acceptable for test; see recommendation #3 |
| Transport Security | Plaintext HTTP (`http://192.168.1.4:5000`) | **Known local-testing limitation**; HTTPS/TLS required for production |

---

## 7. Security Audit

- **Constant-Time Key Verification:** `hmac.compare_digest()` used for both device API keys and CSRF tokens.
- **Fail-Closed Auth:** Unconfigured `DEVICE_API_KEYS` rejects all device requests with HTTP `401`.
- **No Auth Fallback:** Invalid/partial device headers never fall back to admin cookie sessions.
- **No Unrelated Endpoint Bypass:** All dashboard views (`views.py`) and admin/student/session/report/attendance APIs enforce `@login_required` (and CSRF on state-changing methods).
- **Rate Limiting:** Device auth failures (`10/300s` per IP) and authenticated requests (`120/60s`) return HTTP `429` with `Retry-After`.
- **Secret Protection:** `.env` and `secrets.h` are gitignored; no credentials appear in Serial output, OLED screens, Flask error responses, or application logs.

---

## 8. Database Integrity Audit

- Inspected `C:\Projects\Smart-Attendance-System\database\attendance.db` in read-only mode (`?mode=ro`) before and after live HTTP checks and automated test execution.
- Row counts remained identical: `students = 3`, `class_sessions = 3`, `attendance = 4`, `sheets_sync_queue = 4` (all `'synced'`), `admin_users = 1`, `sheets_sync_meta = 1`.
- All prioritized automated tests and `tests/firmware_sim/e2e/` run strictly against `tmp_path` temporary SQLite databases.

---

## 9. Google Sheets Integration Boundary

- **SQLite Primary Authority:** Verified in `app/routes/attendance.py` (`POST /api/scans` commits attendance + outbox row locally; never calls Google Sheets synchronously).
- **Non-Blocking Placeholder Config:** Local `.env` currently has `GOOGLE_SHEETS_SYNC_ENABLED=True`, placeholder `GOOGLE_SHEETS_SPREADSHEET_ID`, and no `service_account.json` file (`GOOGLE_SERVICE_ACCOUNT_EXISTS=False`). Live `GET /api/health` and `GET /api/device/status` succeeded without error, confirming Google Sheets configuration does not block ESP32-to-Flask connectivity.
- **Device Status Boundary:** `GET /api/device/status` creates zero `sheets_sync_queue` entries (verified by code inspection and `test_8_and_9_status_endpoint_does_not_create_attendance_or_outbox`).

---

## 10. Issues Discovered

1. **Divergent GPIO Assignments Between Firmware Directories:** `firmware/esp32_attendance/config.h` (`SS=5`, `Buzzer=27`) differs from legacy `firmware/esp32_attendance_device/config.h` (`SS=27`, `Buzzer=25`).
2. **26 Legacy Automated Test Failures:** Pre-existing failures in `test_milestone5_reliability.py` (7), `test_milestone6_integration.py` (9), `test_settings_sheets_ui.py::test_original_database_remains_untouched` (1), `test_sheets_claim_fencing.py` (3), and `test_sheets_row_allocator.py` (6).
3. **`python.exe` Firewall Rules Include `Public` Profile:** Existing Windows Defender Firewall allow rules for `python.exe` apply to `Private, Public` rather than `Private` only.
4. **Blocking Window Inside `reconnectWiFi()`:** `connectToWiFi()` blocks up to `15,000 ms` during Wi-Fi reconnection; acceptable for test-only mode, though non-blocking state-machine reconnect is cleaner for production scanning.
5. **Continuous Card Hold Re-Trigger (2s):** In test-only mode, holding a card continuously against the RC522 re-triggers local detection every `2000 ms`; Stage 1.7 must add explicit card-removal/UID cooldown before enabling `POST /api/scans`.

---

## 11. Recommended Fixes (For Future Stages, Not Applied in Stage 1.6)

1. **Align Pinout Before Stage 1.7:** Standardize `firmware/esp32_attendance/` as the canonical hardware firmware (or update `esp32_attendance_device/config.h` and `STAGE_10_2_ESP32_WIRING_GUIDE.md` if unified) so `SS=5` and `Buzzer=27` are never overwritten.
2. **Restrict `python.exe` Firewall Rule to `Private` Profile:** Keep `Public` blocked unless explicitly required.
3. **Repair/Isolate Legacy Google Sheets Tests:** Update Milestone 5/6 tests to current Phase 3 Milestone 5 signatures (`claim_token`, `update_attendance_row`/`batch`) and migrate `test_sheets_claim_fencing.py` / `test_sheets_row_allocator.py` to `tmp_path` databases.
4. **Add Explicit UID Cooldown / Retry-Safe Idempotency in Stage 1.7:** Prevent repeated `POST /api/scans` submissions when a card is held steady or when a network timeout leaves response status ambiguous.

---

## 12. Production-Readiness Gaps

1. **HTTPS/TLS Termination:** Plaintext HTTP exposes `X-API-Key` and `card_uid` on the local Wi-Fi segment; deploy behind a TLS reverse proxy (Nginx/Caddy) with `WiFiClientSecure` certificate/pin verification in production.
2. **Production WSGI Server:** `run.py` explicitly warns Flask's built-in server is for controlled local testing only; production requires Waitress/Gunicorn + reverse proxy and `FLASK_ENV=production` (`ProductionConfig` enforces non-default `SECRET_KEY` and `SESSION_COOKIE_SECURE=True`).
3. **Shared Rate-Limit Store:** Multi-worker deployments require Redis or SQLite-backed rate limiting instead of process-local dictionaries.
4. **Dynamic Server Discovery / Static IP:** Relying on laptop DHCP IP (`192.168.1.4`) is fragile across reboots/networks; use a DHCP reservation, local DNS/mDNS, or configurable captive-portal/NVS provisioning.
5. **Hardware Buzzer Driver Verification & Enclosure:** Ensure active buzzer current remains within ESP32 GPIO limits (`<= 12 mA` continuous) and finalize physical enclosure/power stability.
