"""
Stage 1.1 — Secure ESP32 Backend Readiness Automated Tests.
Covers:
1. Valid ESP32 device request (headers + matching source).
2. Missing device credentials (401/403 fail closed).
3. Invalid device credentials (unknown device, bad key, unconfigured server).
4. Mismatched payload source vs authenticated X-Device-Id (403 Forbidden).
5. Correct device source persistence.
6. Existing simulator/admin session scan behaviour preserved.
7. Existing duplicate scan prevention (409 DUPLICATE).
8. Existing active-session and expired-session validation (409).
9. Device auth rate limiting & scan flood rate limiting (429) without blocking
   normal consecutive scans from different students.
10. LAN server host/port/debug-off safety (run.py) & .env loading (app/config.py).
"""

import json
from datetime import datetime
import pytest

from app import create_app
from app.auth import clear_all_rate_limits, hash_password
from app.config import load_device_api_keys, load_environment_file
from app.database import close_db_connection, get_db_connection, init_db
from app.time_utils import KOLKATA_TZ, set_frozen_time
import run as server_runner


DEVICE_1_ID = "ESP32_ATTENDANCE_01"
DEVICE_1_KEY = "esp32-primary-secret-key-minimum-32-chars!"
DEVICE_2_ID = "ESP32_ATTENDANCE_02"
DEVICE_2_KEY = "esp32-secondary-secret-key-minimum-32-chars"


@pytest.fixture
def esp32_app(tmp_path, monkeypatch):
    """Isolated Flask app with strict auth, CSRF, and configured DEVICE_API_KEYS."""
    db_path = tmp_path / "test_esp32_readiness.db"
    keys_json = json.dumps({
        DEVICE_1_ID: DEVICE_1_KEY,
        DEVICE_2_ID: DEVICE_2_KEY,
    })
    monkeypatch.setenv("DEVICE_API_KEYS", keys_json)

    app = create_app("testing")
    app.config["DATABASE_PATH"] = db_path
    app.config["LOGIN_DISABLED"] = False
    app.config["CSRF_ENABLED"] = True
    app.config["WTF_CSRF_ENABLED"] = True
    app.config["DEVICE_API_KEYS"] = {
        DEVICE_1_ID: DEVICE_1_KEY,
        DEVICE_2_ID: DEVICE_2_KEY,
    }

    init_db(db_path)
    clear_all_rate_limits()

    conn = get_db_connection(db_path)
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO admin_users (username, password_hash, role, active, created_at)
        VALUES (?, ?, 'admin', 1, '2026-11-07T00:00:00Z');
        """,
        ("admin_user", hash_password("AdminPass123!")),
    )
    cur.execute(
        """
        INSERT INTO students (roll_number, full_name, card_uid, active, created_at)
        VALUES ('101', 'Aarav Kulkarni', 'A1B2C3D4', 1, '2026-11-07T00:00:00Z');
        """
    )
    cur.execute(
        """
        INSERT INTO class_sessions (course_name, session_date, start_time, end_time, active, created_at)
        VALUES ('Embedded Systems', '2026-11-07', '10:00', '12:00', 1, '2026-11-07T00:00:00Z');
        """
    )
    conn.commit()
    close_db_connection(conn)

    yield app
    clear_all_rate_limits()


@pytest.fixture
def client(esp32_app):
    return esp32_app.test_client()


def _device_headers(device_id=DEVICE_1_ID, api_key=DEVICE_1_KEY):
    return {
        "X-Device-Id": device_id,
        "X-API-Key": api_key,
        "Content-Type": "application/json",
    }


# ==============================================================================
# 1-5. VALID REQUEST, CREDENTIALS, AND DEVICE ID / SOURCE VALIDATION
# ==============================================================================

def test_1_valid_esp32_device_request_succeeds(client, esp32_app):
    """Valid ESP32 headers + matching source records attendance (HTTP 201)."""
    res = client.post(
        "/api/scans",
        json={"card_uid": "a1b2c3d4", "source": DEVICE_1_ID},
        headers=_device_headers(),
    )
    assert res.status_code == 201
    data = res.get_json()
    assert data["success"] is True
    assert data["scan_result"] == "SUCCESS"
    assert data["student"]["roll_number"] == "101"
    assert data["attendance"]["source"] == DEVICE_1_ID
    assert data["attendance"]["scanned_at"].endswith("Z")


def test_2_missing_device_credentials_rejected(client):
    """Requests missing device credentials or missing one header are rejected."""
    # Neither device headers nor admin session (CSRF blocks with 403 or auth blocks with 401)
    res_none = client.post(
        "/api/scans",
        json={"card_uid": "A1B2C3D4", "source": DEVICE_1_ID},
    )
    assert res_none.status_code in (401, 403)
    assert res_none.get_json()["success"] is False

    # Missing X-API-Key
    res_no_key = client.post(
        "/api/scans",
        json={"card_uid": "A1B2C3D4", "source": DEVICE_1_ID},
        headers={"X-Device-Id": DEVICE_1_ID, "Content-Type": "application/json"},
    )
    assert res_no_key.status_code == 401
    assert res_no_key.get_json()["success"] is False

    # Missing X-Device-Id
    res_no_id = client.post(
        "/api/scans",
        json={"card_uid": "A1B2C3D4", "source": DEVICE_1_ID},
        headers={"X-API-Key": DEVICE_1_KEY, "Content-Type": "application/json"},
    )
    assert res_no_id.status_code == 401
    assert res_no_id.get_json()["success"] is False


def test_3_invalid_device_credentials_rejected_and_fail_closed(client, esp32_app):
    """Invalid key, unknown device, and unconfigured server keys fail closed with 401."""
    # Wrong API key
    res_bad_key = client.post(
        "/api/scans",
        json={"card_uid": "A1B2C3D4", "source": DEVICE_1_ID},
        headers=_device_headers(DEVICE_1_ID, "wrong-secret-key-at-least-32-chars!!"),
    )
    assert res_bad_key.status_code == 401

    # Unknown device ID
    res_unknown_dev = client.post(
        "/api/scans",
        json={"card_uid": "A1B2C3D4", "source": "ESP32_UNKNOWN_99"},
        headers=_device_headers("ESP32_UNKNOWN_99", DEVICE_1_KEY),
    )
    assert res_unknown_dev.status_code == 401

    # Unconfigured server DEVICE_API_KEYS fails closed
    esp32_app.config["DEVICE_API_KEYS"] = {}
    res_unconfigured = client.post(
        "/api/scans",
        json={"card_uid": "A1B2C3D4", "source": DEVICE_1_ID},
        headers=_device_headers(),
    )
    assert res_unconfigured.status_code == 401
    assert "not configured" in res_unconfigured.get_json()["message"].lower()


def test_4_mismatched_payload_source_and_authenticated_device_rejected(client, esp32_app):
    """Device-authenticated scan with mismatched payload 'source' returns HTTP 403."""
    for spoofed_source in (DEVICE_2_ID, "SIMULATOR", "ESP32_SPOOFED"):
        res = client.post(
            "/api/scans",
            json={"card_uid": "A1B2C3D4", "source": spoofed_source},
            headers=_device_headers(DEVICE_1_ID, DEVICE_1_KEY),
        )
        assert res.status_code == 403
        data = res.get_json()
        assert data["success"] is False
        assert data["error"] == "Forbidden"
        assert data["scan_result"] == "DEVICE_SOURCE_MISMATCH"

    # Confirm zero attendance records were written
    conn = get_db_connection(esp32_app.config["DATABASE_PATH"])
    count = conn.execute("SELECT COUNT(*) FROM attendance;").fetchone()[0]
    close_db_connection(conn)
    assert count == 0


def test_5_correct_device_source_persisted_per_device(client, esp32_app):
    """Each authenticated device records its own matching device_id in attendance.source."""
    res = client.post(
        "/api/scans",
        json={"card_uid": "A1B2C3D4", "source": DEVICE_2_ID},
        headers=_device_headers(DEVICE_2_ID, DEVICE_2_KEY),
    )
    assert res.status_code == 201
    data = res.get_json()
    assert data["attendance"]["source"] == DEVICE_2_ID

    conn = get_db_connection(esp32_app.config["DATABASE_PATH"])
    row = conn.execute("SELECT source FROM attendance WHERE id = ?;", (data["attendance"]["id"],)).fetchone()
    close_db_connection(conn)
    assert row["source"] == DEVICE_2_ID


# ==============================================================================
# 6-8. SIMULATOR/ADMIN, DUPLICATE PREVENTION, ACTIVE SESSION VALIDATION
# ==============================================================================

def test_6_simulator_admin_scan_behaviour_preserved(client):
    """Authenticated admin session with CSRF token can still scan using source='SIMULATOR'."""
    client.get("/login")
    with client.session_transaction() as sess:
        csrf_token = sess["csrf_token"]

    login_res = client.post(
        "/login",
        json={"username": "admin_user", "password": "AdminPass123!"},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert login_res.status_code == 200

    with client.session_transaction() as sess:
        active_csrf = sess["csrf_token"]

    scan_res = client.post(
        "/api/scans",
        json={"card_uid": "A1B2C3D4", "source": "SIMULATOR"},
        headers={"Content-Type": "application/json", "X-CSRF-Token": active_csrf},
    )
    assert scan_res.status_code == 201
    assert scan_res.get_json()["attendance"]["source"] == "SIMULATOR"


def test_7_duplicate_scan_prevention_preserved_for_esp32(client, esp32_app):
    """Scanning the same card twice from ESP32 returns 201 then 409 DUPLICATE with 1 DB row."""
    res1 = client.post(
        "/api/scans",
        json={"card_uid": "A1B2C3D4", "source": DEVICE_1_ID},
        headers=_device_headers(),
    )
    assert res1.status_code == 201

    res2 = client.post(
        "/api/scans",
        json={"card_uid": "A1B2C3D4", "source": DEVICE_1_ID},
        headers=_device_headers(),
    )
    assert res2.status_code == 409
    data2 = res2.get_json()
    assert data2["success"] is False
    assert data2["scan_result"] == "DUPLICATE"

    conn = get_db_connection(esp32_app.config["DATABASE_PATH"])
    att_count = conn.execute("SELECT COUNT(*) FROM attendance;").fetchone()[0]
    q_count = conn.execute("SELECT COUNT(*) FROM sheets_sync_queue;").fetchone()[0]
    close_db_connection(conn)
    assert att_count == 1
    assert q_count == 1


def test_8_active_session_and_expiry_validation_preserved(client, esp32_app):
    """ESP32 scans fail with 409 when session is expired or inactive."""
    # Move frozen time past session end_time (12:00)
    set_frozen_time(datetime(2026, 11, 7, 12, 5, tzinfo=KOLKATA_TZ))
    res_expired = client.post(
        "/api/scans",
        json={"card_uid": "A1B2C3D4", "source": DEVICE_1_ID},
        headers=_device_headers(),
    )
    assert res_expired.status_code == 409
    assert res_expired.get_json()["scan_result"] == "SESSION_EXPIRED"

    # Subsequent scan now sees no active session
    res_no_sess = client.post(
        "/api/scans",
        json={"card_uid": "A1B2C3D4", "source": DEVICE_1_ID},
        headers=_device_headers(),
    )
    assert res_no_sess.status_code == 409
    assert res_no_sess.get_json()["scan_result"] == "NO_ACTIVE_SESSION"


# ==============================================================================
# 9. RATE LIMITING TESTS
# ==============================================================================

def test_9a_consecutive_scans_from_different_students_not_blocked(client, esp32_app):
    """Normal consecutive scans from 15 different students in rapid succession succeed (201)."""
    conn = get_db_connection(esp32_app.config["DATABASE_PATH"])
    for idx in range(2, 17):
        conn.execute(
            """
            INSERT INTO students (roll_number, full_name, card_uid, active, created_at)
            VALUES (?, ?, ?, 1, '2026-11-07T00:00:00Z');
            """,
            (f"1{idx:02d}", f"Student {idx}", f"CARD_STU_{idx:02d}"),
        )
    conn.commit()
    close_db_connection(conn)

    for idx in range(2, 17):
        res = client.post(
            "/api/scans",
            json={"card_uid": f"CARD_STU_{idx:02d}", "source": DEVICE_1_ID},
            headers=_device_headers(),
        )
        assert res.status_code == 201, f"Unexpected status {res.status_code} on student {idx}: {res.get_json()}"


def test_9b_failed_device_auth_rate_limited(client, esp32_app):
    """Repeated failed device auth attempts trigger HTTP 429 JSON with Retry-After."""
    esp32_app.config["DEVICE_AUTH_MAX_FAILED_ATTEMPTS"] = 3
    esp32_app.config["DEVICE_AUTH_RATE_LIMIT_WINDOW_SECONDS"] = 300

    bad_headers = _device_headers(DEVICE_1_ID, "wrong-secret-key-at-least-32-chars!!")
    for _ in range(3):
        r = client.post(
            "/api/scans",
            json={"card_uid": "A1B2C3D4", "source": DEVICE_1_ID},
            headers=bad_headers,
        )
        assert r.status_code == 401

    # 4th attempt (even with valid key) is temporarily blocked with 429
    r_blocked = client.post(
        "/api/scans",
        json={"card_uid": "A1B2C3D4", "source": DEVICE_1_ID},
        headers=_device_headers(),
    )
    assert r_blocked.status_code == 429
    data = r_blocked.get_json()
    assert data["success"] is False
    assert data["error"] == "Too Many Requests"
    assert data["scan_result"] == "RATE_LIMITED"
    assert "Retry-After" in r_blocked.headers


def test_9c_scan_flood_rate_limited(client, esp32_app):
    """Excessive authenticated scan requests beyond configured threshold return HTTP 429 JSON."""
    esp32_app.config["SCAN_RATE_LIMIT_MAX_REQUESTS"] = 4
    esp32_app.config["SCAN_RATE_LIMIT_WINDOW_SECONDS"] = 60

    for i in range(4):
        res = client.post(
            "/api/scans",
            json={"card_uid": f"UNKNOWN_{i:04d}", "source": DEVICE_1_ID},
            headers=_device_headers(),
        )
        assert res.status_code == 404

    res_limited = client.post(
        "/api/scans",
        json={"card_uid": "A1B2C3D4", "source": DEVICE_1_ID},
        headers=_device_headers(),
    )
    assert res_limited.status_code == 429
    data = res_limited.get_json()
    assert data["success"] is False
    assert data["error"] == "Too Many Requests"
    assert data["scan_result"] == "RATE_LIMITED"
    assert "Retry-After" in res_limited.headers


# ==============================================================================
# 10. LAN SERVER CONFIGURATION & .ENV LOADING TESTS
# ==============================================================================

def test_10a_run_lan_host_forces_debug_disabled(monkeypatch):
    """Binding to 0.0.0.0 or a LAN IP must disable debug mode even if FLASK_DEBUG=true."""
    monkeypatch.setenv("SERVER_HOST", "0.0.0.0")
    monkeypatch.setenv("SERVER_PORT", "5050")
    monkeypatch.setenv("FLASK_DEBUG", "true")
    monkeypatch.setenv("FLASK_ENV", "development")

    host, port, effective_debug, debug_forced_off = server_runner.resolve_server_settings()
    assert host == "0.0.0.0"
    assert port == 5050
    assert effective_debug is False
    assert debug_forced_off is True


def test_10b_run_localhost_default_settings(monkeypatch):
    """Default SERVER_HOST=127.0.0.1 and SERVER_PORT=5000 work cleanly."""
    monkeypatch.delenv("SERVER_HOST", raising=False)
    monkeypatch.delenv("SERVER_PORT", raising=False)
    monkeypatch.delenv("FLASK_DEBUG", raising=False)
    monkeypatch.setenv("FLASK_ENV", "development")

    host, port, effective_debug, debug_forced_off = server_runner.resolve_server_settings()
    assert host == "127.0.0.1"
    assert port == 5000
    assert effective_debug is True
    assert debug_forced_off is False


def test_10c_run_invalid_port_rejected(monkeypatch):
    """Invalid SERVER_PORT fails clearly with ValueError."""
    monkeypatch.setenv("SERVER_PORT", "99999")
    with pytest.raises(ValueError, match="between 1 and 65535"):
        server_runner.resolve_server_settings()


def test_10d_dotenv_loading_loads_device_keys_safely(tmp_path, monkeypatch):
    """load_environment_file loads .env safely without overriding existing OS env vars."""
    secret_key_val = "super-secret-esp32-key-minimum-32-characters!!"
    env_file = tmp_path / ".env"
    env_file.write_text(
        f'SERVER_HOST=0.0.0.0\nDEVICE_API_KEYS={{"ESP32_ATTENDANCE_01": "{secret_key_val}"}}\n',
        encoding="utf-8",
    )

    monkeypatch.delenv("SERVER_HOST", raising=False)
    monkeypatch.delenv("DEVICE_API_KEYS", raising=False)

    assert load_environment_file(env_file) is True
    loaded_keys = load_device_api_keys()
    assert loaded_keys == {"ESP32_ATTENDANCE_01": secret_key_val}

    # Verify invalid key error never prints the secret value
    monkeypatch.setenv("DEVICE_API_KEYS", '{"ESP32_01": "too-short-secret"}')
    with pytest.raises(ValueError) as exc_info:
        load_device_api_keys()
    assert "too-short-secret" not in str(exc_info.value)
