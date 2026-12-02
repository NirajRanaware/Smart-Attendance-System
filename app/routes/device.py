"""
Hardware Device Status API Route.
Provides a dedicated, authenticated, non-mutating readiness check endpoint
for ESP32 RFID terminals (GET /api/device/status).
"""

from flask import Blueprint, jsonify, g
from app.auth import device_auth_required, check_and_record_scan_rate_limit

device_bp = Blueprint("device", __name__)


@device_bp.route("/device/status", methods=["GET"])
@device_auth_required
def device_status():
    """
    GET /api/device/status
    Verifies registered hardware device credentials without touching SQLite
    or creating attendance/outbox records.
    """
    device_id = g.authenticated_device

    allowed, rate_msg, retry_after = check_and_record_scan_rate_limit(f"device_status:{device_id}")
    if not allowed:
        resp = jsonify({
            "success": False,
            "error": "Too Many Requests",
            "message": rate_msg,
            "scan_result": "RATE_LIMITED",
        })
        resp.headers["Retry-After"] = str(retry_after)
        return resp, 429

    return jsonify({
        "success": True,
        "authenticated": True,
        "device_id": device_id,
        "message": "Device authenticated successfully",
        "service": "Smart Attendance API",
    }), 200
