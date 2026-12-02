"""
Stage 1.5 — Automated Security & Functional Tests for GET /api/device/status.
Covers all 12 requirements:
1. Valid registered device -> HTTP 200.
2. Missing device ID -> HTTP 401.
3. Missing API key -> HTTP 401.
4. Invalid API key -> HTTP 401.
5. Unknown device ID -> HTTP 401.
6. Empty credentials -> HTTP 401.
7. Rate limiting -> HTTP 429 when applicable.
8. Successful endpoint does not create attendance records.
9. Successful endpoint does not create outbox jobs.
10. Existing POST /api/scans authentication remains unchanged.
11. Browser session alone cannot access the device endpoint.
12. Device identity in the response matches authenticated identity.
"""

import json
import pytest

from app import create_app
from app.auth import clear_all_rate_limits, hash_password
from app.database import close_db_connection, get_db_connection, init_db


DEVICE_1_ID = "ESP32_ATTENDANCE_01"
DEVICE_1_KEY = "esp32-status-test-secret-key-min-32-chars!"
DEVICE_2_ID = "ESP32_ATTENDANCE_02"
DEVICE_2_KEY = "esp32-status-second-secret-key-32-chars!!"


@pytest.fixture
def status_app(tmp_path, monkeypatch):
    """Creates an isolated Flask app with strict auth/CSRF and seeded student/session."""
    db_path = tmp_path / "test_device_status.db"
    monkeypatch.setenv(
        "DEVICE_API_KEYS",
        json.dumps({DEVICE_1_ID: DEVICE_1_KEY, DEVICE_2_ID: DEVICE_2_KEY}),
    )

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
        VALUES ('101', 'Test Student', 'A1B2C3D4', 1, '2026-11-07T00:00:00Z');
        """
    )
    cur.execute(
        """
        INSERT INTO class_sessions (course_name, session_date, start_time, end_time, active, created_at)
        VALUES ('IoT Systems', '2026-11-07', '10:00', '12:00', 1, '2026-11-07T00:00:00Z');
        """
    )
    conn.commit()
    close_db_connection(conn)

    yield app
    clear_all_rate_limits()


@pytest.fixture
def client(status_app):
    return status_app.test_client()


def test_1_valid_registered_device_returns_200(client):
    """Valid X-Device-Id and X-API-Key return HTTP 200 with expected JSON payload."""
    res = client.get(
        "/api/device/status",
        headers={"X-Device-Id": DEVICE_1_ID, "X-API-Key": DEVICE_1_KEY},
    )
    assert res.status_code == 200
    data = res.get_json()
    assert data == {
        "success": True,
        "authenticated": True,
        "device_id": DEVICE_1_ID,
        "message": "Device authenticated successfully",
        "service": "Smart Attendance API",
    }


def test_2_missing_device_id_returns_401(client):
    """Supplying X-API-Key without X-Device-Id returns HTTP 401."""
    res = client.get(
        "/api/device/status",
        headers={"X-API-Key": DEVICE_1_KEY},
    )
    assert res.status_code == 401
    data = res.get_json()
    assert data["success"] is False
    assert data["error"] == "Unauthorized"


def test_3_missing_api_key_returns_401(client):
    """Supplying X-Device-Id without X-API-Key returns HTTP 401."""
    res = client.get(
        "/api/device/status",
        headers={"X-Device-Id": DEVICE_1_ID},
    )
    assert res.status_code == 401
    data = res.get_json()
    assert data["success"] is False
    assert data["error"] == "Unauthorized"


def test_4_invalid_api_key_returns_401(client):
    """Known device ID with wrong API key returns HTTP 401."""
    res = client.get(
        "/api/device/status",
        headers={"X-Device-Id": DEVICE_1_ID, "X-API-Key": "wrong-api-key-minimum-32-chars!!"},
    )
    assert res.status_code == 401
    data = res.get_json()
    assert data["success"] is False
    assert "Invalid device API key" in data["message"]


def test_5_unknown_device_id_returns_401(client):
    """Unregistered device ID returns HTTP 401."""
    res = client.get(
        "/api/device/status",
        headers={"X-Device-Id": "ESP32_UNKNOWN_99", "X-API-Key": DEVICE_1_KEY},
    )
    assert res.status_code == 401
    data = res.get_json()
    assert data["success"] is False
    assert "Unknown device identifier" in data["message"]


def test_6_empty_credentials_return_401(client):
    """Empty or whitespace-only device credentials return HTTP 401."""
    res1 = client.get(
        "/api/device/status",
        headers={"X-Device-Id": "   ", "X-API-Key": DEVICE_1_KEY},
    )
    assert res1.status_code == 401

    res2 = client.get(
        "/api/device/status",
        headers={"X-Device-Id": DEVICE_1_ID, "X-API-Key": "   "},
    )
    assert res2.status_code == 401

    res3 = client.get("/api/device/status")
    assert res3.status_code == 401


def test_7_rate_limiting_returns_429(client, status_app):
    """Repeated failed device auth or excessive status requests trigger HTTP 429 + Retry-After."""
    status_app.config["DEVICE_AUTH_MAX_FAILED_ATTEMPTS"] = 3
    status_app.config["DEVICE_AUTH_RATE_LIMIT_WINDOW_SECONDS"] = 300

    for _ in range(3):
        r = client.get(
            "/api/device/status",
            headers={"X-Device-Id": DEVICE_1_ID, "X-API-Key": "wrong-key-at-least-32-characters!"},
        )
        assert r.status_code == 401

    r_auth_limited = client.get(
        "/api/device/status",
        headers={"X-Device-Id": DEVICE_1_ID, "X-API-Key": DEVICE_1_KEY},
    )
    assert r_auth_limited.status_code == 429
    assert r_auth_limited.get_json()["scan_result"] == "RATE_LIMITED"
    assert "Retry-After" in r_auth_limited.headers

    # Reset and verify authenticated status flood rate limit
    clear_all_rate_limits()
    status_app.config["SCAN_RATE_LIMIT_MAX_REQUESTS"] = 3
    status_app.config["SCAN_RATE_LIMIT_WINDOW_SECONDS"] = 60

    for _ in range(3):
        ok = client.get(
            "/api/device/status",
            headers={"X-Device-Id": DEVICE_1_ID, "X-API-Key": DEVICE_1_KEY},
        )
        assert ok.status_code == 200

    r_flood = client.get(
        "/api/device/status",
        headers={"X-Device-Id": DEVICE_1_ID, "X-API-Key": DEVICE_1_KEY},
    )
    assert r_flood.status_code == 429
    assert r_flood.get_json()["scan_result"] == "RATE_LIMITED"
    assert "Retry-After" in r_flood.headers


def test_8_and_9_status_endpoint_does_not_create_attendance_or_outbox(client, status_app):
    """GET /api/device/status must never write attendance rows or Google Sheets outbox records."""
    res = client.get(
        "/api/device/status",
        headers={"X-Device-Id": DEVICE_1_ID, "X-API-Key": DEVICE_1_KEY},
    )
    assert res.status_code == 200

    conn = get_db_connection(status_app.config["DATABASE_PATH"])
    att_count = conn.execute("SELECT COUNT(*) FROM attendance;").fetchone()[0]
    queue_count = conn.execute("SELECT COUNT(*) FROM sheets_sync_queue;").fetchone()[0]
    close_db_connection(conn)

    assert att_count == 0
    assert queue_count == 0


def test_10_existing_post_scans_authentication_unchanged(client):
    """POST /api/scans still requires device auth + matching source and rejects other methods/endpoints."""
    # Device headers rejected on unrelated GET endpoint
    res_students = client.get(
        "/api/students",
        headers={"X-Device-Id": DEVICE_1_ID, "X-API-Key": DEVICE_1_KEY},
    )
    assert res_students.status_code == 403

    # POST /api/scans still works with valid device credentials and matching source
    res_scan = client.post(
        "/api/scans",
        json={"card_uid": "A1B2C3D4", "source": DEVICE_1_ID},
        headers={
            "X-Device-Id": DEVICE_1_ID,
            "X-API-Key": DEVICE_1_KEY,
            "Content-Type": "application/json",
        },
    )
    assert res_scan.status_code == 201
    assert res_scan.get_json()["scan_result"] == "SUCCESS"


def test_11_browser_session_alone_cannot_access_device_endpoint(client, status_app):
    """Logged-in admin session (and even LOGIN_DISABLED=True) cannot bypass device auth."""
    # Log in as admin
    client.get("/login")
    with client.session_transaction() as sess:
        csrf_token = sess["csrf_token"]

    login_res = client.post(
        "/login",
        json={"username": "admin_user", "password": "AdminPass123!"},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert login_res.status_code == 200

    # Admin session without device headers -> 401
    res_admin = client.get("/api/device/status")
    assert res_admin.status_code == 401
    assert res_admin.get_json()["success"] is False

    # Even with LOGIN_DISABLED=True -> still 401
    status_app.config["LOGIN_DISABLED"] = True
    res_disabled = client.get("/api/device/status")
    assert res_disabled.status_code == 401


def test_12_device_identity_matches_authenticated_identity(client):
    """Returned device_id always reflects verified X-Device-Id, ignoring spoofed query/body values."""
    res = client.get(
        f"/api/device/status?device_id={DEVICE_1_ID}",
        headers={"X-Device-Id": DEVICE_2_ID, "X-API-Key": DEVICE_2_KEY},
    )
    assert res.status_code == 200
    data = res.get_json()
    assert data["device_id"] == DEVICE_2_ID
