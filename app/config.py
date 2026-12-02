"""
Configuration settings for the Smart Attendance Management System.
Manages database paths and environment settings using Python's pathlib.
"""

from pathlib import Path
from datetime import timedelta
import json
import os
import re
from typing import Optional
from dotenv import load_dotenv

# Root directory of the project (c:\Users\niraj\Downloads\Smart-Attendance-System)
BASE_DIR = Path(__file__).resolve().parent.parent

# Database storage folder
DATABASE_DIR = BASE_DIR / "database"
BACKUP_DIR = BASE_DIR / "backups"
CREDENTIALS_DIR = BASE_DIR / "credentials"


def load_environment_file(env_path: Optional[Path] = None, override: bool = False) -> bool:
    """
    Loads environment variables from a .env file if present.
    Uses override=False by default so explicit process environment variables
    always take precedence over .env file entries.

    :param env_path: Optional path to .env file (defaults to BASE_DIR / '.env').
    :param override: Whether to overwrite already-set environment variables.
    :return: True if a .env file was found and loaded, False otherwise.
    """
    target_path = Path(env_path) if env_path is not None else (BASE_DIR / ".env")
    if not target_path.is_file():
        return False
    return bool(load_dotenv(dotenv_path=target_path, override=override))


# Load local .env automatically on configuration import (never overrides OS env vars)
load_environment_file()


def validate_device_api_keys(keys_dict: dict) -> dict[str, str]:
    """
    Strictly validates a dictionary of device credentials:
    - Must be a dictionary of {device_id: api_key}
    - device_id: non-empty string, 3 to 50 chars, alphanumeric/dashes/underscores
    - api_key: non-empty string, minimum 32 characters, non-whitespace
    - Rejects empty, malformed, or partially invalid entries
    """
    if not isinstance(keys_dict, dict):
        raise ValueError("DEVICE_API_KEYS must be a dictionary mapping device_id to api_key.")

    validated: dict[str, str] = {}
    for dev_id, key in keys_dict.items():
        if not isinstance(dev_id, str):
            raise ValueError(f"Invalid device_id '{dev_id}': must be a string.")
        dev_id_clean = dev_id.strip()
        if not dev_id_clean:
            raise ValueError("DEVICE_API_KEYS contains an empty or whitespace-only device_id.")
        if len(dev_id_clean) < 3 or len(dev_id_clean) > 50:
            raise ValueError(f"device_id '{dev_id_clean}' must be between 3 and 50 characters.")
        if not re.match(r"^[A-Za-z0-9_-]+$", dev_id_clean):
            raise ValueError(f"device_id '{dev_id_clean}' contains invalid characters (allowed: alphanumeric, dashes, underscores).")

        if not isinstance(key, str):
            raise ValueError(f"API key for device '{dev_id_clean}' must be a string.")
        key_clean = key.strip()
        if not key_clean:
            raise ValueError(f"API key for device '{dev_id_clean}' cannot be empty or whitespace-only.")
        if len(key_clean) < 32:
            raise ValueError(f"API key for device '{dev_id_clean}' is too short (minimum 32 characters required).")

        validated[dev_id_clean] = key_clean

    return validated


def load_device_api_keys() -> dict[str, str]:
    """
    Loads and strictly validates DEVICE_API_KEYS from environment variable.
    - If DEVICE_API_KEYS is missing or empty: returns {} (fail closed).
    - If set: parses as JSON object with duplicate-key detection and strict validation.
    - Rejects malformed JSON, duplicate keys, empty keys, or invalid types.
    """
    raw_env = os.environ.get("DEVICE_API_KEYS", "").strip()
    if not raw_env:
        return {}

    def _check_duplicates(pairs):
        d = {}
        for k, v in pairs:
            if k in d:
                raise ValueError(f"Duplicate device_id '{k}' detected in DEVICE_API_KEYS configuration.")
            d[k] = v
        return d

    try:
        parsed = json.loads(raw_env, object_pairs_hook=_check_duplicates)
    except json.JSONDecodeError as err:
        raise ValueError(f"Malformed JSON in DEVICE_API_KEYS environment variable: {err}") from err

    return validate_device_api_keys(parsed)


def resolve_service_account_file() -> str:
    """
    Resolves the Google Cloud service account credential file path with documented precedence:
    1. Explicit GOOGLE_SERVICE_ACCOUNT_FILE environment variable (when non-empty)
    2. Standard GOOGLE_APPLICATION_CREDENTIALS environment variable (when non-empty)
    3. Safe default fallback: credentials/service_account.json (when neither is set)
    """
    explicit = os.environ.get("GOOGLE_SERVICE_ACCOUNT_FILE", "").strip()
    if explicit:
        return explicit

    gac = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
    if gac:
        return gac

    return str(CREDENTIALS_DIR / "service_account.json")


def resolve_development_database_path() -> Path:
    """
    Resolves the SQLite database path for the development environment.
    - If DATABASE_PATH environment variable is set (non-empty, non-whitespace):
      - Strips leading and trailing whitespace.
      - If path specifies a directory (ends with separator or is an existing directory),
        raises ValueError to prevent invalid database connections.
      - If path is absolute, resolves and returns it.
      - If path is relative, resolves it relative to BASE_DIR (project root), not CWD.
      - Fails clearly on invalid paths; never silently falls back to default.
    - If DATABASE_PATH is not set, empty, or whitespace-only:
      - Preserves default development database: BASE_DIR / "database" / "attendance.db".
    """
    raw_env = os.environ.get("DATABASE_PATH")
    if raw_env is None:
        return DATABASE_DIR / "attendance.db"

    cleaned = raw_env.strip()
    if not cleaned:
        return DATABASE_DIR / "attendance.db"

    if cleaned.endswith(("/", "\\")):
        raise ValueError(
            f"Invalid DATABASE_PATH '{cleaned}': path points to a directory, "
            "but a SQLite database file path is required."
        )

    override_path = Path(cleaned)
    if override_path.is_absolute():
        resolved = override_path.resolve()
    else:
        resolved = (BASE_DIR / override_path).resolve()

    if resolved.is_dir():
        raise ValueError(
            f"Invalid DATABASE_PATH '{cleaned}': resolved path '{resolved}' is an existing directory, "
            "but a SQLite database file path is required."
        )

    return resolved


class Config:
    """Base configuration settings."""
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-secret-key-smart-attendance-2026")
    DATABASE_PATH = DATABASE_DIR / "attendance.db"
    BACKUP_DIR = BACKUP_DIR
    CREDENTIALS_DIR = CREDENTIALS_DIR
    DEFAULT_TIMEZONE = os.environ.get("DEFAULT_TIMEZONE", "Asia/Kolkata")
    
    # Session & Cookie Security settings
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true"
    PERMANENT_SESSION_LIFETIME = timedelta(hours=2)
    
    # Authentication & CSRF defaults
    LOGIN_DISABLED = False
    CSRF_ENABLED = True
    WTF_CSRF_ENABLED = True

    # Hardware Device Authentication (Milestone 1)
    DEVICE_API_KEYS = load_device_api_keys()

    # Hardware Device Rate Limiting (Stage 1.1)
    DEVICE_AUTH_MAX_FAILED_ATTEMPTS = int(os.environ.get("DEVICE_AUTH_MAX_FAILED_ATTEMPTS", 10))
    DEVICE_AUTH_RATE_LIMIT_WINDOW_SECONDS = int(os.environ.get("DEVICE_AUTH_RATE_LIMIT_WINDOW_SECONDS", 300))
    SCAN_RATE_LIMIT_MAX_REQUESTS = int(os.environ.get("SCAN_RATE_LIMIT_MAX_REQUESTS", 120))
    SCAN_RATE_LIMIT_WINDOW_SECONDS = int(os.environ.get("SCAN_RATE_LIMIT_WINDOW_SECONDS", 60))

    # Google Sheets Integration (Phase 3)
    # Precedence: GOOGLE_SERVICE_ACCOUNT_FILE -> GOOGLE_APPLICATION_CREDENTIALS -> default
    GOOGLE_SERVICE_ACCOUNT_FILE = resolve_service_account_file()
    GOOGLE_SHEETS_SPREADSHEET_ID = os.environ.get("GOOGLE_SHEETS_SPREADSHEET_ID", "").strip()
    GOOGLE_SHEETS_SHEET_NAME = os.environ.get("GOOGLE_SHEETS_SHEET_NAME", "Attendance_Log").strip() or "Attendance_Log"
    GOOGLE_SHEETS_SCOPES = ("https://www.googleapis.com/auth/spreadsheets",)

    # Google Sheets Background Worker Configuration (Phase 3 Milestone 4)
    GOOGLE_SHEETS_SYNC_ENABLED = os.environ.get("GOOGLE_SHEETS_SYNC_ENABLED", "true").lower() == "true"
    GOOGLE_SHEETS_SYNC_POLL_INTERVAL = int(os.environ.get("GOOGLE_SHEETS_SYNC_POLL_INTERVAL", 10))
    GOOGLE_SHEETS_SYNC_BATCH_SIZE = int(os.environ.get("GOOGLE_SHEETS_SYNC_BATCH_SIZE", 20))
    GOOGLE_SHEETS_SYNC_LEASE_SECONDS = int(os.environ.get("GOOGLE_SHEETS_SYNC_LEASE_SECONDS", 60))

class DevelopmentConfig(Config):
    """Development environment configuration."""
    DEBUG = True
    DATABASE_PATH = resolve_development_database_path()
    SESSION_COOKIE_SECURE = False

class ProductionConfig(Config):
    """Production environment configuration with strict security requirements."""
    DEBUG = False
    TESTING = False
    DATABASE_PATH = DATABASE_DIR / "attendance.db"
    SESSION_COOKIE_SECURE = True
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SECRET_KEY = None

    def __init__(self):
        super().__init__()
        self.validate_production_secret()

    @classmethod
    def validate_production_secret(cls) -> str:
        """
        Validates that a non-empty, cryptographically random SECRET_KEY is set in the environment.
        Raises RuntimeError if missing, empty, or using the development fallback.
        """
        secret = os.environ.get("SECRET_KEY", "").strip()
        if not secret:
            raise RuntimeError(
                "FATAL: Production configuration error: SECRET_KEY environment variable is missing or empty! "
                "In production, SECRET_KEY must be set to a secure, random string."
            )
        if secret == "dev-secret-key-smart-attendance-2026":
            raise RuntimeError(
                "FATAL: Production configuration error: The development fallback SECRET_KEY is strictly forbidden in production! "
                "Please configure a unique, cryptographically random SECRET_KEY."
            )
        cls.SECRET_KEY = secret
        return secret

class TestingConfig(Config):
    """Testing environment configuration using an isolated test database."""
    TESTING = True
    DEBUG = True
    DATABASE_PATH = DATABASE_DIR / "test_attendance.db"
    # By standard Flask convention, disable login and CSRF by default for isolated regression tests;
    # tests in test_auth.py explicitly enable them to test security enforcement.
    LOGIN_DISABLED = True
    CSRF_ENABLED = False
    WTF_CSRF_ENABLED = False

# Mapping to look up configuration classes by environment name
CONFIG_MAP = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "testing": TestingConfig,
    "default": DevelopmentConfig,
}

def get_config(env_name=None):
    """
    Returns the appropriate configuration class based on the environment name
    or the FLASK_ENV / APP_ENV environment variable.
    """
    if not (isinstance(env_name, str) and env_name.lower() == "testing") and not os.environ.get("PYTEST_CURRENT_TEST"):
        load_environment_file()

    if env_name is None:
        env_name = (os.environ.get("FLASK_ENV") or os.environ.get("APP_ENV") or "development").lower()
    
    if isinstance(env_name, str) and env_name.lower() == "production":
        ProductionConfig.validate_production_secret()
        ProductionConfig.DEVICE_API_KEYS = load_device_api_keys()
        return ProductionConfig

    # Refresh DevelopmentConfig.DATABASE_PATH and DEVICE_API_KEYS from current environment at retrieval
    DevelopmentConfig.DATABASE_PATH = resolve_development_database_path()
    config_class = CONFIG_MAP.get(env_name, DevelopmentConfig)
    config_class.DEVICE_API_KEYS = load_device_api_keys()

    return config_class
