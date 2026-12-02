"""
Smart Attendance Management System - Application Entry Point.
Starts the local Flask development server for controlled local/LAN testing.

WARNING: Flask's built-in development server is strictly for controlled local
testing only and MUST NOT be used for production deployment.
"""

import os
from typing import Tuple

from app import create_app
from app.config import load_environment_file
from app.scheduler import init_scheduler


LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def is_loopback_host(host: str) -> bool:
    """Returns True only when host refers to the local loopback interface."""
    normalized = (host or "").strip().lower()
    return normalized in LOOPBACK_HOSTS


def _parse_bool_env(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def resolve_server_settings() -> Tuple[str, int, bool, bool]:
    """
    Resolves host, port, effective debug flag, and whether debug was forcibly
    disabled for LAN safety.

    Rules:
    - SERVER_HOST defaults to '127.0.0.1'. Set to '0.0.0.0' for controlled LAN testing.
    - SERVER_PORT defaults to 5000 (must be 1..65535).
    - Debug mode (Werkzeug debugger/reloader) is ALWAYS disabled when bound to a
      non-loopback address so the interactive debugger is never exposed on the LAN.
    """
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        load_environment_file()

    host = (os.environ.get("SERVER_HOST") or "127.0.0.1").strip() or "127.0.0.1"

    raw_port = (os.environ.get("SERVER_PORT") or "5000").strip()
    try:
        port = int(raw_port)
    except ValueError as err:
        raise ValueError(f"Invalid SERVER_PORT '{raw_port}': must be an integer between 1 and 65535.") from err
    if port < 1 or port > 65535:
        raise ValueError(f"Invalid SERVER_PORT '{port}': must be between 1 and 65535.")

    env_name = (os.environ.get("FLASK_ENV") or os.environ.get("APP_ENV") or "development").strip().lower()
    loopback = is_loopback_host(host)
    requested_debug = _parse_bool_env("FLASK_DEBUG", default=(env_name == "development" and loopback))

    debug_forced_off = False
    if not loopback:
        if requested_debug:
            debug_forced_off = True
        effective_debug = False
    elif env_name == "production":
        effective_debug = False
    else:
        effective_debug = requested_debug

    return host, port, effective_debug, debug_forced_off


def create_server_app():
    """Creates the Flask app and enforces LAN debug safety before starting."""
    host, port, effective_debug, debug_forced_off = resolve_server_settings()
    env_name = (os.environ.get("FLASK_ENV") or os.environ.get("APP_ENV") or "development").strip().lower()
    application = create_app(env_name)

    if not effective_debug:
        application.config["DEBUG"] = False
        application.debug = False
        # Ensure background expiry scheduler runs even when Werkzeug reloader is disabled
        init_scheduler(application)

    return application, host, port, effective_debug, debug_forced_off


# Load .env before creating module-level app (supports `flask` CLI as well)
load_environment_file()
app = create_app(os.environ.get("FLASK_ENV") or os.environ.get("APP_ENV") or "development")


if __name__ == "__main__":
    app, host, port, effective_debug, debug_forced_off = create_server_app()
    lan_accessible = not is_loopback_host(host)
    device_count = len(app.config.get("DEVICE_API_KEYS") or {})

    print("=" * 72)
    print("IoT-Based Smart Attendance Management System - Backend Server")
    print("=" * 72)
    print("NOTICE: Flask built-in server is for CONTROLLED LOCAL TESTING ONLY.")
    print("        Do NOT use this development server for production deployment.")
    print("-" * 72)
    print(f"Bind Host:       {host}")
    print(f"Bind Port:       {port}")
    print(f"LAN Accessible:  {'Yes (debug & Werkzeug debugger DISABLED)' if lan_accessible else 'No (loopback only)'}")
    print(f"Debug Mode:      {'ON (loopback only)' if effective_debug else 'OFF (Werkzeug debugger disabled)'}")
    print(f"Device Keys:     {device_count} device(s) configured")
    if debug_forced_off:
        print("SECURITY:        FLASK_DEBUG ignored because host is non-loopback.")
    if device_count == 0:
        print("WARNING:         DEVICE_API_KEYS is empty; ESP32 scan requests will fail closed (401).")
    if lan_accessible:
        print("-" * 72)
        print("ESP32 LAN Testing Setup:")
        print("  1. On Windows, run 'ipconfig' in PowerShell/CMD and note your")
        print("     Wi-Fi adapter's 'IPv4 Address' (e.g., 192.168.1.100).")
        print(f"  2. Health Check (local): http://127.0.0.1:{port}/api/health")
        print(f"  3. Health Check (LAN):   http://<YOUR_IPV4>:{port}/api/health")
        print("  4. Ensure Windows Firewall allows inbound TCP on port", port, "on Private Wi-Fi.")
    else:
        print(f"Server URL:      http://127.0.0.1:{port}")
        print(f"Health Check:    http://127.0.0.1:{port}/api/health")
    print("=" * 72)

    app.run(
        host=host,
        port=port,
        debug=effective_debug,
        use_debugger=effective_debug,
        use_reloader=effective_debug,
    )
