"""
Authentication and Authorization Module for Smart Attendance Management System.
Provides login/logout helpers, secure password hashing, session management,
login rate limiting, CSRF verification, and route protection decorators.
"""

import hmac
import os
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from functools import wraps
from urllib.parse import urlsplit
from flask import (
    Flask,
    current_app,
    g,
    has_app_context,
    jsonify,
    redirect,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash
from app.database import get_db

# Thread-safe in-memory tracking of failed login attempts, failed device auth attempts, and scan rates
_rate_limit_lock = threading.Lock()
_failed_attempts: dict[str, list[float]] = {}
_failed_device_attempts: dict[str, list[float]] = {}
_scan_requests: dict[str, list[float]] = {}
RATE_LIMIT_WINDOW_SECONDS = 300  # 5 minutes
MAX_FAILED_ATTEMPTS = 5
DEVICE_AUTH_RATE_LIMIT_WINDOW_SECONDS = 300  # 5 minutes
DEVICE_AUTH_MAX_FAILED_ATTEMPTS = 10
SCAN_RATE_LIMIT_WINDOW_SECONDS = 60  # 1 minute
SCAN_RATE_LIMIT_MAX_REQUESTS = 120


def hash_password(password: str) -> str:
    """Hashes a password using Werkzeug's secure hashing algorithm."""
    try:
        return generate_password_hash(password, method="scrypt")
    except Exception:
        # Fallback to pbkdf2 if scrypt is unavailable on older environments
        return generate_password_hash(password, method="pbkdf2:sha256")


def verify_password(password_hash: str, password: str) -> bool:
    """Verifies a plaintext password against a stored password hash."""
    if not password_hash or not password:
        return False
    return check_password_hash(password_hash, password)


def validate_password_strength(password: str) -> tuple[bool, str]:
    """
    Validates that a password satisfies minimum security requirements:
    - At least 8 characters long
    - Contains at least one digit or special symbol
    """
    if len(password) < 8:
        return False, "Password must be at least 8 characters long."
    if not re.search(r"[0-9!@#$%^&*()_+\-=\[\]{};':\",./<>?]", password):
        return False, "Password must contain at least one digit or special symbol."
    return True, ""


def get_client_identifier() -> str:
    """
    Retrieves an IP-based client identifier for rate-limiting.
    Uses request.remote_addr directly to prevent header spoofing.
    X-Forwarded-For is strictly rejected unless the immediate peer is an explicitly trusted proxy.
    """
    peer_ip = request.remote_addr or "127.0.0.1"
    trusted_proxies = current_app.config.get("TRUSTED_PROXIES", [])
    if trusted_proxies and peer_ip in trusted_proxies:
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return peer_ip


def check_login_rate_limit(identifier: str) -> tuple[bool, str]:
    """
    Checks if the client has exceeded the maximum number of failed login attempts.
    Thread-safe implementation protected by _rate_limit_lock.
    Returns (allowed: bool, message: str).
    """
    now = time.time()
    cutoff = now - RATE_LIMIT_WINDOW_SECONDS

    with _rate_limit_lock:
        attempts = _failed_attempts.get(identifier, [])
        # Filter attempts within current window
        recent_attempts = [t for t in attempts if t > cutoff]
        if recent_attempts:
            _failed_attempts[identifier] = recent_attempts
        else:
            _failed_attempts.pop(identifier, None)

        if len(recent_attempts) >= MAX_FAILED_ATTEMPTS:
            remaining = int((recent_attempts[0] + RATE_LIMIT_WINDOW_SECONDS) - now)
            wait_min = max(1, (remaining + 59) // 60)
            return False, f"Too many failed login attempts. Please wait {wait_min} minute(s) before trying again."

    return True, ""


def record_failed_login(identifier: str) -> None:
    """Records a failed login attempt timestamp for the client identifier (thread-safe)."""
    now = time.time()
    with _rate_limit_lock:
        if identifier not in _failed_attempts:
            _failed_attempts[identifier] = []
        _failed_attempts[identifier].append(now)


def reset_failed_logins(identifier: str) -> None:
    """Clears failed login attempt records upon successful login (thread-safe)."""
    with _rate_limit_lock:
        _failed_attempts.pop(identifier, None)


def clear_all_rate_limits() -> None:
    """Resets all rate limiting records across all identifiers (thread-safe, used in tests)."""
    with _rate_limit_lock:
        _failed_attempts.clear()
        _failed_device_attempts.clear()
        _scan_requests.clear()


def _scope_rate_limit_key(identifier: str) -> str:
    """
    Scopes a rate-limit bucket key to the active application database path when
    inside a Flask app context so isolated tests do not share rate-limit state.
    """
    if has_app_context():
        db_scope = str(current_app.config.get("DATABASE_PATH", ""))
        return f"{db_scope}::{identifier}"
    return identifier


def _get_rate_limit_int(config_key: str, default_value: int) -> int:
    if has_app_context():
        val = current_app.config.get(config_key, default_value)
        try:
            return max(1, int(val))
        except (TypeError, ValueError):
            return default_value
    return default_value


def check_device_auth_rate_limit(identifier: str) -> tuple[bool, str, int]:
    """
    Checks if the client IP has exceeded maximum failed device authentication attempts.
    Returns (allowed: bool, message: str, retry_after_seconds: int).
    """
    window = _get_rate_limit_int("DEVICE_AUTH_RATE_LIMIT_WINDOW_SECONDS", DEVICE_AUTH_RATE_LIMIT_WINDOW_SECONDS)
    max_attempts = _get_rate_limit_int("DEVICE_AUTH_MAX_FAILED_ATTEMPTS", DEVICE_AUTH_MAX_FAILED_ATTEMPTS)
    scoped_key = _scope_rate_limit_key(f"dev_auth:{identifier}")
    now = time.time()
    cutoff = now - window

    with _rate_limit_lock:
        attempts = _failed_device_attempts.get(scoped_key, [])
        recent_attempts = [t for t in attempts if t > cutoff]
        if recent_attempts:
            _failed_device_attempts[scoped_key] = recent_attempts
        else:
            _failed_device_attempts.pop(scoped_key, None)

        if len(recent_attempts) >= max_attempts:
            retry_after = max(1, int((recent_attempts[0] + window) - now))
            wait_min = max(1, (retry_after + 59) // 60)
            return (
                False,
                f"Too many failed device authentication attempts. Please wait {wait_min} minute(s) before trying again.",
                retry_after,
            )

    return True, "", 0


def record_failed_device_auth(identifier: str) -> None:
    """Records a failed hardware device authentication attempt (thread-safe)."""
    scoped_key = _scope_rate_limit_key(f"dev_auth:{identifier}")
    now = time.time()
    with _rate_limit_lock:
        _failed_device_attempts.setdefault(scoped_key, []).append(now)


def reset_failed_device_auth(identifier: str) -> None:
    """Clears failed device authentication records upon valid authentication (thread-safe)."""
    scoped_key = _scope_rate_limit_key(f"dev_auth:{identifier}")
    with _rate_limit_lock:
        _failed_device_attempts.pop(scoped_key, None)


def check_and_record_scan_rate_limit(identifier: str) -> tuple[bool, str, int]:
    """
    Sliding-window rate limiter for authenticated POST /api/scans and device status requests.
    Designed to allow normal consecutive classroom scans while blocking request floods.
    Returns (allowed: bool, message: str, retry_after_seconds: int).
    """
    window = _get_rate_limit_int("SCAN_RATE_LIMIT_WINDOW_SECONDS", SCAN_RATE_LIMIT_WINDOW_SECONDS)
    max_requests = _get_rate_limit_int("SCAN_RATE_LIMIT_MAX_REQUESTS", SCAN_RATE_LIMIT_MAX_REQUESTS)
    scoped_key = _scope_rate_limit_key(f"scan:{identifier}")
    now = time.time()
    cutoff = now - window

    with _rate_limit_lock:
        timestamps = _scan_requests.get(scoped_key, [])
        recent = [t for t in timestamps if t > cutoff]
        if len(recent) >= max_requests:
            _scan_requests[scoped_key] = recent
            retry_after = max(1, int((recent[0] + window) - now))
            return (
                False,
                f"Too many scan requests. Please wait {retry_after} second(s) before trying again.",
                retry_after,
            )
        recent.append(now)
        _scan_requests[scoped_key] = recent

    return True, "", 0


def is_safe_url(target: str) -> bool:
    """
    Ensures a redirect target is an internal relative path on this host to prevent open redirects.
    """
    if not target:
        return False
    # Ensure target starts with / and not // or /\ to avoid open redirect vulnerabilities
    if not target.startswith("/") or target.startswith("//") or target.startswith("/\\"):
        return False
    if "\\" in target:
        return False
    ref_url = urlsplit(request.host_url)
    test_url = urlsplit(target)
    return test_url.scheme in ("",) and test_url.netloc in ("", ref_url.netloc)


def get_csrf_token() -> str:
    """Retrieves or creates a cryptographically secure CSRF token in the session."""
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_hex(32)
    return session["csrf_token"]


def validate_csrf_token(token: str) -> bool:
    """Validates a submitted CSRF token against the session CSRF token."""
    expected = session.get("csrf_token")
    if not expected or not token:
        return False
    return hmac.compare_digest(str(expected), str(token))


def is_authenticated() -> bool:
    """Returns True if an administrator is currently logged in."""
    return bool(session.get("admin_id") and session.get("admin_username"))


def get_current_admin() -> dict | None:
    """Returns dict of current logged-in administrator or None."""
    if not is_authenticated():
        return None
    return {
        "id": session.get("admin_id"),
        "username": session.get("admin_username"),
        "role": session.get("admin_role", "admin"),
    }


def validate_device_credentials(device_id: str, api_key: str) -> tuple[bool, str]:
    """
    Validates hardware device credentials against configured DEVICE_API_KEYS.
    - Constant-time comparison using hmac.compare_digest
    - Rejects empty, missing, or unknown device credentials
    """
    if not device_id or not api_key:
        return False, "Device ID and API key cannot be empty."

    configured_keys = current_app.config.get("DEVICE_API_KEYS", {})
    if not configured_keys or not isinstance(configured_keys, dict):
        return False, "Hardware device authentication is not configured on the server."

    if device_id not in configured_keys:
        return False, f"Unknown device identifier: '{device_id}'."

    expected_key = configured_keys[device_id]
    if not hmac.compare_digest(str(expected_key), str(api_key)):
        return False, "Invalid device API key."

    return True, ""


DEVICE_ALLOWED_ENDPOINTS = {
    ("/api/scans", "POST"),
    ("/api/device/status", "GET"),
}


def authenticate_device_request():
    """
    Shared hardware device authentication pipeline for allowed device endpoints.
    Enforces device auth rate limiting, header presence/non-emptiness, and
    constant-time API key verification. Sets g.authenticated_device and
    g.is_device_authenticated on success.

    Returns None on success, or a Flask (response, status_code) tuple on failure.
    """
    client_id = get_client_identifier()
    allowed, rate_msg, retry_after = check_device_auth_rate_limit(client_id)
    if not allowed:
        resp = jsonify({
            "success": False,
            "error": "Too Many Requests",
            "message": rate_msg,
            "scan_result": "RATE_LIMITED",
        })
        resp.headers["Retry-After"] = str(retry_after)
        return resp, 429

    has_device_id = "X-Device-Id" in request.headers
    has_api_key = "X-API-Key" in request.headers

    if not has_device_id or not has_api_key:
        record_failed_device_auth(client_id)
        return jsonify({
            "success": False,
            "error": "Unauthorized",
            "message": "Incomplete device credentials: both X-Device-Id and X-API-Key are required.",
        }), 401

    dev_id = request.headers.get("X-Device-Id", "").strip()
    dev_key = request.headers.get("X-API-Key", "").strip()
    if not dev_id or not dev_key:
        record_failed_device_auth(client_id)
        return jsonify({
            "success": False,
            "error": "Unauthorized",
            "message": "Device credentials cannot be empty or whitespace-only.",
        }), 401

    is_valid, err_msg = validate_device_credentials(dev_id, dev_key)
    if not is_valid:
        record_failed_device_auth(client_id)
        return jsonify({
            "success": False,
            "error": "Unauthorized",
            "message": err_msg,
        }), 401

    reset_failed_device_auth(client_id)
    g.authenticated_device = dev_id
    g.is_device_authenticated = True
    return None


def device_auth_required(view_func):
    """
    Strict hardware-device-only authentication decorator (e.g. GET /api/device/status).
    Never accepts browser administrator sessions, CSRF bypasses, or LOGIN_DISABLED.
    """
    @wraps(view_func)
    def decorated_view(*args, **kwargs):
        if getattr(g, "is_device_authenticated", False) and getattr(g, "authenticated_device", None):
            return view_func(*args, **kwargs)

        err_response = authenticate_device_request()
        if err_response is not None:
            return err_response

        return view_func(*args, **kwargs)

    return decorated_view


def scan_auth_required(view_func):
    """
    Authentication decorator specifically for POST /api/scans.
    Supports either:
    1. Authenticated hardware device verified in before_request (g.is_device_authenticated == True).
    2. Authenticated administrator session (is_authenticated() == True).

    Security rules:
    - If device headers were supplied, they MUST have passed device validation.
      They will NEVER fall back to administrator session authentication.
    - If device headers were NOT supplied:
      - If LOGIN_DISABLED is True in application config (e.g. testing), bypasses check.
      - Else requires active administrator session (is_authenticated()).
    """
    @wraps(view_func)
    def decorated_view(*args, **kwargs):
        # 1. Device authentication path (verified during before_request)
        if getattr(g, "is_device_authenticated", False):
            return view_func(*args, **kwargs)

        # 2. Strict guard: If device headers were present, they must be authenticated
        has_dev_headers = "X-Device-Id" in request.headers or "X-API-Key" in request.headers
        if has_dev_headers:
            return jsonify({
                "success": False,
                "error": "Unauthorized",
                "message": "Valid device credentials required."
            }), 401

        # 3. Dashboard / browser session path without device headers
        if current_app.config.get("LOGIN_DISABLED", False):
            return view_func(*args, **kwargs)

        if is_authenticated():
            return view_func(*args, **kwargs)

        return jsonify({
            "success": False,
            "error": "Unauthorized",
            "message": "Administrator authentication or valid device credentials required."
        }), 401

    return decorated_view


def login_required(view_func):
    """
    Decorator to protect administrative views and API endpoints.
    - If LOGIN_DISABLED is True in application config (e.g. testing), bypasses check.
    - If unauthenticated API/JSON request: returns HTTP 401 JSON.
    - If unauthenticated HTML request: redirects to /login with safe 'next' param.
    """
    @wraps(view_func)
    def decorated_view(*args, **kwargs):
        if current_app.config.get("LOGIN_DISABLED", False):
            return view_func(*args, **kwargs)

        if not is_authenticated():
            # Check if this is an API or JSON request
            is_api = (
                request.path.startswith("/api/")
                or request.is_json
                or request.headers.get("Accept") == "application/json"
            )
            if is_api:
                return jsonify({
                    "success": False,
                    "error": "Unauthorized",
                    "message": "Administrator authentication is required to access this endpoint."
                }), 401
            
            # HTML page request - redirect to login
            safe_next = request.full_path if request.query_string else request.path
            return redirect(url_for("auth.login_view", next=safe_next))

        return view_func(*args, **kwargs)

    return decorated_view


def init_security_extensions(app: Flask) -> None:
    """
    Initializes security extensions, template globals, CSRF middleware, and cache headers.
    """
    # 1. Template context processor for csrf_token and current_admin
    @app.context_processor
    def inject_security_context():
        return {
            "csrf_token": get_csrf_token,
            "current_admin": get_current_admin(),
            "is_authenticated": is_authenticated(),
        }

    # 2. Before-request hardware device authentication and CSRF protection middleware
    @app.before_request
    def verify_device_and_csrf():
        # Check for hardware device authentication headers
        has_device_id = "X-Device-Id" in request.headers
        has_api_key = "X-API-Key" in request.headers

        if has_device_id or has_api_key:
            # Device authentication attempted: enforce strict endpoint and method restriction
            if (request.path, request.method) not in DEVICE_ALLOWED_ENDPOINTS:
                return jsonify({
                    "success": False,
                    "error": "Forbidden",
                    "message": "Device authentication is strictly restricted to POST /api/scans and GET /api/device/status."
                }), 403

            # Validate credentials and exempt authenticated device requests from CSRF
            return authenticate_device_request()

        # Safe HTTP methods without device headers do not require CSRF verification
        if request.method in ("GET", "HEAD", "OPTIONS", "TRACE"):
            return None

        # ----------------------------------------------------------------------
        # No device headers present: Standard dashboard / browser CSRF protection
        # ----------------------------------------------------------------------
        csrf_enabled = app.config.get("CSRF_ENABLED", True) and app.config.get("WTF_CSRF_ENABLED", True)
        if not csrf_enabled:
            return None

        # Allow testing bypass if configured
        if app.config.get("TESTING") and not app.config.get("CSRF_ENABLED", False):
            return None

        # Extract token from header, form, or JSON body
        token = request.headers.get("X-CSRF-Token")
        if not token and request.form:
            token = request.form.get("csrf_token")
        if not token and request.is_json:
            body = request.get_json(silent=True)
            if isinstance(body, dict):
                token = body.get("csrf_token")

        if not token or not validate_csrf_token(token):
            if (
                request.path.startswith("/api/")
                or request.is_json
                or request.headers.get("Accept") == "application/json"
            ):
                return jsonify({
                    "success": False,
                    "error": "Forbidden",
                    "message": "CSRF verification failed: missing or invalid CSRF token."
                }), 403
            
            # For HTML forms, render login with an error message
            from flask import render_template
            return render_template(
                "login.html",
                error="Security verification failed. Please try submitting again.",
                active_page="login"
            ), 403

        return None

    # 3. After-request cache-control headers to prevent post-logout back-button caching
    @app.after_request
    def apply_security_headers(response):
        if is_authenticated() or request.path in ("/login", "/logout") or request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response
