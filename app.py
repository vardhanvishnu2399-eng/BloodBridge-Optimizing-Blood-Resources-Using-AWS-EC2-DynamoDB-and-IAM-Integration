"""
BloodBridge: Optimizing Blood Resources Using AWS EC2, DynamoDB, and IAM Integration
Single-file Flask backend supporting AWS Mode (DynamoDB + IAM + SNS) and Local Demo Mode.
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import re
import secrets
import threading
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from functools import wraps
from pathlib import Path
from typing import Any

import boto3
from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError, PartialCredentialsError
from dotenv import load_dotenv
from flask import (
    Flask,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

# ---------------------------------------------------------------------------
# Environment & Configuration
# ---------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
INSTANCE_DIR = BASE_DIR / "instance"
INSTANCE_DIR.mkdir(parents=True, exist_ok=True)

load_dotenv(BASE_DIR / ".env")

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("bloodbridge")

VALID_MODES = ("auto", "local", "aws")
BLOOD_GROUPS = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")
USER_ROLES = ("admin", "donor", "recipient")
PUBLIC_ROLES = ("donor", "recipient")
URGENCY_LEVELS = ("Normal", "Urgent", "Critical")
REQUEST_STATUSES = ("Pending", "Approved", "Fulfilled", "Rejected", "Cancelled")
DONATION_STATUSES = ("Scheduled", "Completed", "Cancelled")

# Compatible donor blood groups for each recipient blood group (exact match first)
BLOOD_COMPATIBILITY: dict[str, list[str]] = {
    "O-": ["O-"],
    "O+": ["O+", "O-"],
    "A-": ["A-", "O-"],
    "A+": ["A+", "A-", "O+", "O-"],
    "B-": ["B-", "O-"],
    "B+": ["B+", "B-", "O+", "O-"],
    "AB-": ["AB-", "A-", "B-", "O-"],
    "AB+": ["AB+", "AB-", "A+", "A-", "B+", "B-", "O+", "O-"],
}

BLOOD_CENTERS = [
    "Central BloodBridge Hub",
    "Metro Trauma Blood Center",
    "St. Jude Regional Bank",
    "Northside Donor Clinic",
]

EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
USERNAME_REGEX = re.compile(r"^[a-z0-9_.-]{3,40}$")
PHONE_REGEX = re.compile(r"^[0-9+\-\s()]{7,20}$")


def _load_or_create_secret_key() -> str:
    env_key = os.environ.get("FLASK_SECRET_KEY", "").strip()
    if env_key and env_key != "replace-with-a-long-random-secret-key":
        return env_key

    secret_file = INSTANCE_DIR / ".secret_key"
    if secret_file.exists():
        stored = secret_file.read_text(encoding="utf-8").strip()
        if stored:
            return stored

    generated = secrets.token_hex(32)
    secret_file.write_text(generated, encoding="utf-8")
    return generated


app = Flask(
    __name__,
    template_folder=str(BASE_DIR / "templates"),
    static_folder=str(BASE_DIR / "static"),
    instance_path=str(INSTANCE_DIR),
)
app.config["SECRET_KEY"] = _load_or_create_secret_key()
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("SESSION_COOKIE_SECURE", "false").lower() == "true"
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=12)

CONFIGURED_MODE = os.environ.get("BLOODBRIDGE_MODE", "auto").strip().lower()
if CONFIGURED_MODE not in VALID_MODES:
    raise RuntimeError(f"Invalid BLOODBRIDGE_MODE '{CONFIGURED_MODE}'. Must be one of {VALID_MODES}.")

AWS_REGION = os.environ.get("AWS_REGION", "us-east-1").strip()
USERS_TABLE = os.environ.get("DYNAMODB_USERS_TABLE", "BloodBridge_Users").strip()
INVENTORY_TABLE = os.environ.get("DYNAMODB_INVENTORY_TABLE", "BloodBridge_Inventory").strip()
REQUESTS_TABLE = os.environ.get("DYNAMODB_REQUESTS_TABLE", "BloodBridge_Requests").strip()
DONATIONS_TABLE = os.environ.get("DYNAMODB_DONATIONS_TABLE", "BloodBridge_Donations").strip()
NOTIFICATIONS_TABLE = os.environ.get("DYNAMODB_NOTIFICATIONS_TABLE", "BloodBridge_Notifications").strip()
SNS_TOPIC_ARN = os.environ.get("SNS_TOPIC_ARN", "").strip()

DEMO_DATA_PATH = INSTANCE_DIR / "demo_data.json"
ADMIN_SETUP_TOKEN_FILE = INSTANCE_DIR / ".admin_setup_token"
LOCAL_LOCK = threading.RLock()


class BackendServiceError(Exception):
    """Raised when an AWS service or backend storage operation fails."""

    def __init__(self, message: str, status_code: int = 503):
        super().__init__(message)
        self.status_code = status_code


class ValidationError(Exception):
    """Raised when user input fails validation."""


class ConflictError(Exception):
    """Raised on state/transaction conflicts (e.g., insufficient inventory)."""


# ---------------------------------------------------------------------------
# Utility Helpers
# ---------------------------------------------------------------------------


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def today_iso() -> str:
    return date.today().isoformat()


def compute_stock_status(units: int, min_threshold: int) -> str:
    if units <= 0 or units <= max(2, min_threshold // 2):
        return "Critical"
    if units <= min_threshold:
        return "Low"
    return "Healthy"


def compute_donor_eligibility(last_donation_date: str) -> tuple[bool, str]:
    """Whole-blood donation requires a standard 56-day interval between donations."""
    raw = str(last_donation_date or "").strip()
    if not raw:
        return True, "Eligible Now"
    try:
        last_dt = date.fromisoformat(raw[:10])
    except ValueError:
        return True, "Eligible Now"
    days_since = (date.today() - last_dt).days
    if days_since >= 56:
        return True, "Eligible Now"
    remaining = 56 - max(0, days_since)
    return False, f"Eligible in {remaining}d"


def compute_resource_insights(
    inventory: list[dict[str, Any]],
    requests_list: list[dict[str, Any]],
) -> dict[str, Any]:
    """Computes blood supply coverage and compatibility optimization recommendations."""
    inv_map = {item["blood_group"]: item for item in inventory}
    open_reqs = [r for r in requests_list if r.get("status") in ("Pending", "Approved")]
    total_units = sum(int(i.get("units_available", 0)) for i in inventory)
    open_units = sum(int(r.get("units_requested", 0)) for r in open_reqs)

    healthy_count = sum(1 for i in inventory if i.get("status") == "Healthy")
    low_count = sum(1 for i in inventory if i.get("status") == "Low")
    critical_count = sum(1 for i in inventory if i.get("status") == "Critical")

    recommendations: list[dict[str, Any]] = []
    for req_item in open_reqs:
        req_bg = req_item.get("blood_group", "")
        needed = int(req_item.get("units_requested", 0))
        exact_units = int(inv_map.get(req_bg, {}).get("units_available", 0))
        if exact_units < needed or inv_map.get(req_bg, {}).get("status") in ("Low", "Critical"):
            alt_options = [
                {
                    "blood_group": alt_bg,
                    "units_available": int(inv_map.get(alt_bg, {}).get("units_available", 0)),
                }
                for alt_bg in BLOOD_COMPATIBILITY.get(req_bg, [])
                if alt_bg != req_bg and int(inv_map.get(alt_bg, {}).get("units_available", 0)) >= needed
            ]
            recommendations.append(
                {
                    "request_id": req_item.get("request_id"),
                    "hospital_name": req_item.get("hospital_name"),
                    "blood_group": req_bg,
                    "units_requested": needed,
                    "exact_available": exact_units,
                    "urgency": req_item.get("urgency"),
                    "alternatives": alt_options,
                }
            )

    coverage_pct = 100 if open_units == 0 else min(100, round((total_units / open_units) * 100))
    return {
        "total_units": total_units,
        "open_units": open_units,
        "coverage_pct": coverage_pct,
        "healthy_count": healthy_count,
        "low_count": low_count,
        "critical_count": critical_count,
        "recommendations": recommendations[:4],
    }


def normalize_dynamodb(obj: Any) -> Any:
    """Recursively convert DynamoDB Decimal objects to int/float for JSON serialization."""
    if isinstance(obj, list):
        return [normalize_dynamodb(item) for item in obj]
    if isinstance(obj, dict):
        return {k: normalize_dynamodb(v) for k, v in obj.items()}
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    return obj


def sanitize_user(user: dict[str, Any] | None) -> dict[str, Any] | None:
    if not user:
        return None
    clean = dict(user)
    clean.pop("password_hash", None)
    return clean


def parse_positive_int(value: Any, field_name: str, minimum: int = 1, maximum: int = 5000) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        raise ValidationError(f"{field_name} must be a valid integer.")
    if parsed < minimum or parsed > maximum:
        raise ValidationError(f"{field_name} must be between {minimum} and {maximum}.")
    return parsed


def validate_blood_group(blood_group: Any) -> str:
    bg = str(blood_group or "").strip().upper()
    if bg not in BLOOD_GROUPS:
        raise ValidationError(f"Invalid blood group '{bg}'. Valid options: {', '.join(BLOOD_GROUPS)}.")
    return bg


def validate_email(email: Any) -> str:
    clean = str(email or "").strip().lower()
    if not clean or len(clean) > 120 or not EMAIL_REGEX.match(clean):
        raise ValidationError("Please provide a valid email address.")
    return clean


def validate_username(username: Any, fallback_email: str = "") -> str:
    raw = str(username or "").strip().lower()
    if not raw and fallback_email:
        prefix = re.sub(r"[^a-z0-9_.-]", "", fallback_email.split("@")[0].lower())
        raw = (prefix[:32] if len(prefix) >= 3 else f"user_{uuid.uuid4().hex[:6]}")
    if not raw or not USERNAME_REGEX.match(raw):
        raise ValidationError("Username must be 3-40 characters (letters, numbers, ., _, -).")
    return raw


def validate_password(password: Any) -> str:
    pw = str(password or "")
    if len(pw) < 8 or len(pw) > 128:
        raise ValidationError("Password must be between 8 and 128 characters.")
    return pw


def validate_text(value: Any, field_name: str, min_len: int = 2, max_len: int = 120) -> str:
    text = str(value or "").strip()
    if len(text) < min_len or len(text) > max_len:
        raise ValidationError(f"{field_name} must be between {min_len} and {max_len} characters.")
    return text


def validate_phone(phone: Any) -> str:
    clean = str(phone or "").strip()
    if not PHONE_REGEX.match(clean):
        raise ValidationError("Please provide a valid phone number (7-20 digits/characters).")
    return clean


def validate_future_or_today_date(date_str: Any) -> str:
    raw = str(date_str or "").strip()
    try:
        parsed = date.fromisoformat(raw)
    except ValueError:
        raise ValidationError("Scheduled date must be in YYYY-MM-DD format.")
    today = date.today()
    if parsed < today:
        raise ValidationError("Scheduled date cannot be in the past.")
    if parsed > today + timedelta(days=90):
        raise ValidationError("Scheduled date must be within the next 90 days.")
    return parsed.isoformat()


# ---------------------------------------------------------------------------
# Storage & SNS Engine (Strict AWS vs Persistent Local Demo Mode)
# ---------------------------------------------------------------------------


class BloodBridgeEngine:
    """Handles dual-mode persistence (AWS DynamoDB/SNS vs Local JSON) without silent fallback."""

    def __init__(self) -> None:
        self.mode: str = "local"
        self.startup_note: str = ""
        self.ddb_resource = None
        self.ddb_client = None
        self.sns_client = None
        self._resolve_mode()

    def _init_aws_clients(self) -> None:
        # Boto3 default credential provider chain (uses EC2 IAM Instance Profile on EC2).
        # Never hardcode AWS_ACCESS_KEY_ID or AWS_SECRET_ACCESS_KEY.
        self.ddb_resource = boto3.resource("dynamodb", region_name=AWS_REGION)
        self.ddb_client = boto3.client("dynamodb", region_name=AWS_REGION)
        self.sns_client = boto3.client("sns", region_name=AWS_REGION)

    def _resolve_mode(self) -> None:
        if CONFIGURED_MODE == "local":
            self.mode = "local"
            self.startup_note = "Local Demo Mode explicitly configured via BLOODBRIDGE_MODE=local."
            self._ensure_local_seed()
            logger.info(self.startup_note)
            return

        if CONFIGURED_MODE == "aws":
            self.mode = "aws"
            self._init_aws_clients()
            self.startup_note = (
                f"Strict AWS Mode enabled (Region: {AWS_REGION}, UsersTable: {USERS_TABLE}). "
                "Local fallback is disabled."
            )
            logger.info(self.startup_note)
            return

        # AUTO mode: probe AWS DynamoDB once at startup; if reachable, lock to AWS, else local.
        try:
            self._init_aws_clients()
            self.ddb_client.describe_table(TableName=USERS_TABLE)
            self.mode = "aws"
            self.startup_note = f"Auto-detected reachable AWS DynamoDB in {AWS_REGION}; running in AWS Mode."
            logger.info(self.startup_note)
        except (NoCredentialsError, PartialCredentialsError, ClientError, BotoCoreError) as exc:
            self.mode = "local"
            self.ddb_resource = None
            self.ddb_client = None
            self.sns_client = None
            self.startup_note = (
                f"AWS resources not active ({type(exc).__name__}); running in Local Demo Mode "
                f"with persistent storage at {DEMO_DATA_PATH.name}."
            )
            self._ensure_local_seed()
            logger.info(self.startup_note)

    # ---------------- Local Persistent Store Helpers ----------------

    def _build_initial_seed(self) -> dict[str, Any]:
        now = utc_now_iso()
        demo_pw_hash = generate_password_hash("BloodBridge@2026")
        today_str = date.today().isoformat()
        tomorrow_str = (date.today() + timedelta(days=1)).isoformat()
        next_week_str = (date.today() + timedelta(days=4)).isoformat()

        inventory_seed = [
            ("A+", 24, 10, "Central BloodBridge Hub"),
            ("A-", 6, 8, "Central BloodBridge Hub"),
            ("B+", 18, 10, "Metro Trauma Blood Center"),
            ("B-", 4, 6, "Metro Trauma Blood Center"),
            ("AB+", 12, 6, "St. Jude Regional Bank"),
            ("AB-", 2, 5, "St. Jude Regional Bank"),
            ("O+", 28, 12, "Central BloodBridge Hub"),
            ("O-", 3, 10, "Metro Trauma Blood Center"),
        ]

        return {
            "users": [
                {
                    "user_id": "usr-donor-001",
                    "username": "ananya",
                    "email": "ananya.donor@bloodbridge.org",
                    "full_name": "Ananya Rao",
                    "role": "donor",
                    "blood_group": "O-",
                    "phone": "+1-555-0142",
                    "city": "Seattle",
                    "password_hash": demo_pw_hash,
                    "is_available": True,
                    "last_donation_date": "2026-08-15",
                    "created_at": now,
                    "updated_at": now,
                },
                {
                    "user_id": "usr-donor-002",
                    "username": "rohan",
                    "email": "rohan.donor@bloodbridge.org",
                    "full_name": "Rohan Kulkarni",
                    "role": "donor",
                    "blood_group": "A+",
                    "phone": "+1-555-0188",
                    "city": "Bellevue",
                    "password_hash": demo_pw_hash,
                    "is_available": True,
                    "last_donation_date": "2026-09-02",
                    "created_at": now,
                    "updated_at": now,
                },
                {
                    "user_id": "usr-donor-003",
                    "username": "meera",
                    "email": "meera.donor@bloodbridge.org",
                    "full_name": "Meera Nair",
                    "role": "donor",
                    "blood_group": "B+",
                    "phone": "+1-555-0194",
                    "city": "Tacoma",
                    "password_hash": demo_pw_hash,
                    "is_available": False,
                    "last_donation_date": "2026-11-20",
                    "created_at": now,
                    "updated_at": now,
                },
                {
                    "user_id": "usr-recip-001",
                    "username": "cityhospital",
                    "email": "city.hospital@bloodbridge.org",
                    "full_name": "City General Hospital",
                    "role": "recipient",
                    "blood_group": "O-",
                    "phone": "+1-555-0110",
                    "city": "Seattle",
                    "password_hash": demo_pw_hash,
                    "is_available": False,
                    "last_donation_date": "",
                    "created_at": now,
                    "updated_at": now,
                },
                {
                    "user_id": "usr-recip-002",
                    "username": "stjude",
                    "email": "stjude.trauma@bloodbridge.org",
                    "full_name": "St. Jude Trauma Care",
                    "role": "recipient",
                    "blood_group": "A+",
                    "phone": "+1-555-0125",
                    "city": "Bellevue",
                    "password_hash": demo_pw_hash,
                    "is_available": False,
                    "last_donation_date": "",
                    "created_at": now,
                    "updated_at": now,
                },
            ],
            "inventory": [
                {
                    "blood_group": bg,
                    "units_available": units,
                    "min_threshold": threshold,
                    "storage_center": center,
                    "status": compute_stock_status(units, threshold),
                    "updated_by": "System Seed",
                    "updated_at": now,
                }
                for bg, units, threshold, center in inventory_seed
            ],
            "requests": [
                {
                    "request_id": "req-1001",
                    "recipient_id": "usr-recip-001",
                    "recipient_name": "City General Hospital",
                    "hospital_name": "City General Trauma ICU",
                    "blood_group": "O-",
                    "units_requested": 2,
                    "urgency": "Critical",
                    "status": "Pending",
                    "notes": "Emergency surgical trauma admission requiring universal O- packed RBCs.",
                    "created_at": now,
                    "updated_at": now,
                },
                {
                    "request_id": "req-1002",
                    "recipient_id": "usr-recip-002",
                    "recipient_name": "St. Jude Trauma Care",
                    "hospital_name": "St. Jude Cardiac Wing",
                    "blood_group": "A+",
                    "units_requested": 3,
                    "urgency": "Urgent",
                    "status": "Approved",
                    "notes": "Scheduled cardiothoracic surgery backup.",
                    "created_at": now,
                    "updated_at": now,
                },
                {
                    "request_id": "req-1003",
                    "recipient_id": "usr-recip-001",
                    "recipient_name": "City General Hospital",
                    "hospital_name": "City General Hematology",
                    "blood_group": "B+",
                    "units_requested": 2,
                    "urgency": "Normal",
                    "status": "Fulfilled",
                    "notes": "Routine transfusion ward allocation.",
                    "fulfilled_by": "System Seed",
                    "created_at": now,
                    "updated_at": now,
                },
            ],
            "donations": [
                {
                    "donation_id": "don-2001",
                    "donor_id": "usr-donor-001",
                    "donor_name": "Ananya Rao",
                    "blood_group": "O-",
                    "units": 1,
                    "scheduled_date": tomorrow_str,
                    "center_name": "Central BloodBridge Hub",
                    "status": "Scheduled",
                    "notes": "Responding to O- critical stock alert.",
                    "created_at": now,
                    "updated_at": now,
                },
                {
                    "donation_id": "don-2002",
                    "donor_id": "usr-donor-002",
                    "donor_name": "Rohan Kulkarni",
                    "blood_group": "A+",
                    "units": 1,
                    "scheduled_date": next_week_str,
                    "center_name": "Metro Trauma Blood Center",
                    "status": "Scheduled",
                    "notes": "Quarterly voluntary whole blood donation.",
                    "created_at": now,
                    "updated_at": now,
                },
                {
                    "donation_id": "don-2003",
                    "donor_id": "usr-donor-003",
                    "donor_name": "Meera Nair",
                    "blood_group": "B+",
                    "units": 1,
                    "scheduled_date": today_str,
                    "center_name": "Northside Donor Clinic",
                    "status": "Completed",
                    "notes": "Completed donation verified at clinic.",
                    "created_at": now,
                    "updated_at": now,
                },
            ],
            "notifications": [
                {
                    "notification_id": "notif-3001",
                    "event_type": "LOW_STOCK_ALERT",
                    "subject": "[BloodBridge] Critical Stock Alert: O- (3 units remaining)",
                    "message": "Blood group O- at Metro Trauma Blood Center is critically low (3 units vs threshold 10). Eligible O- donors are encouraged to schedule a donation.",
                    "blood_group": "O-",
                    "delivery_mode": "local_simulation",
                    "sns_message_id": "sim-sns-seed-0001",
                    "created_at": now,
                },
                {
                    "notification_id": "notif-3002",
                    "event_type": "EMERGENCY_BLOOD_REQUEST",
                    "subject": "[BloodBridge] CRITICAL Blood Request: 2 units of O-",
                    "message": "City General Trauma ICU submitted a Critical request (req-1001) for 2 units of O-.",
                    "blood_group": "O-",
                    "delivery_mode": "local_simulation",
                    "sns_message_id": "sim-sns-seed-0002",
                    "created_at": now,
                },
            ],
        }

    def _ensure_local_seed(self) -> None:
        with LOCAL_LOCK:
            if not DEMO_DATA_PATH.exists():
                seed = self._build_initial_seed()
                self._write_local_data(seed)

    def _read_local_data(self) -> dict[str, Any]:
        with LOCAL_LOCK:
            self._ensure_local_seed()
            raw = DEMO_DATA_PATH.read_text(encoding="utf-8")
            data = json.loads(raw)
            for key in ("users", "inventory", "requests", "donations", "notifications"):
                data.setdefault(key, [])
            return data

    def _write_local_data(self, data: dict[str, Any]) -> None:
        with LOCAL_LOCK:
            serialized = json.dumps(data, indent=2)
            tmp_path = DEMO_DATA_PATH.with_suffix(".tmp")
            tmp_path.write_text(serialized, encoding="utf-8")
            for attempt in range(5):
                try:
                    tmp_path.replace(DEMO_DATA_PATH)
                    return
                except PermissionError:
                    if attempt < 4:
                        time.sleep(0.03 * (attempt + 1))
                    else:
                        DEMO_DATA_PATH.write_text(serialized, encoding="utf-8")
                        try:
                            tmp_path.unlink(missing_ok=True)
                        except OSError:
                            pass

    # ---------------- AWS Error Wrapper ----------------

    def _handle_aws_error(self, action: str, exc: Exception) -> None:
        logger.error("AWS failure during %s: %s", action, exc)
        if isinstance(exc, (NoCredentialsError, PartialCredentialsError)):
            raise BackendServiceError(
                "AWS credentials not available. Attach an IAM Instance Profile to EC2 or configure AWS credentials.",
                status_code=503,
            )
        if isinstance(exc, ClientError):
            code = exc.response.get("Error", {}).get("Code", "ClientError")
            msg = exc.response.get("Error", {}).get("Message", str(exc))
            if code in ("AccessDeniedException", "UnauthorizedOperation"):
                raise BackendServiceError(
                    f"AWS IAM authorization failed during {action}: {code} ({msg}).",
                    status_code=403,
                )
            if code == "ResourceNotFoundException":
                raise BackendServiceError(
                    f"AWS DynamoDB resource not found during {action}: {msg}.",
                    status_code=503,
                )
            raise BackendServiceError(f"AWS service error during {action}: {code} - {msg}", status_code=502)
        raise BackendServiceError(f"AWS communication failure during {action}: {exc}", status_code=503)

    def _table(self, name: str):
        return self.ddb_resource.Table(name)

    def _scan_all(self, table_name: str) -> list[dict[str, Any]]:
        try:
            table = self._table(table_name)
            items: list[dict[str, Any]] = []
            resp = table.scan()
            items.extend(resp.get("Items", []))
            while "LastEvaluatedKey" in resp:
                resp = table.scan(ExclusiveStartKey=resp["LastEvaluatedKey"])
                items.extend(resp.get("Items", []))
            return [normalize_dynamodb(i) for i in items]
        except Exception as exc:
            self._handle_aws_error(f"scan({table_name})", exc)
            return []

    # ---------------- Admin Setup Token Helpers ----------------

    def get_or_create_local_setup_token(self) -> str:
        env_token = os.environ.get("ADMIN_SETUP_TOKEN", "").strip()
        if env_token and env_token != "replace-with-one-time-setup-token":
            return env_token
        if self.mode == "aws":
            return ""
        if ADMIN_SETUP_TOKEN_FILE.exists():
            stored = ADMIN_SETUP_TOKEN_FILE.read_text(encoding="utf-8").strip()
            if stored:
                return stored
        token = f"BB-INIT-{secrets.token_hex(8).upper()}"
        ADMIN_SETUP_TOKEN_FILE.write_text(token, encoding="utf-8")
        logger.warning(
            "No admin exists yet. One-time Local Demo Admin Setup Token created at %s: %s",
            ADMIN_SETUP_TOKEN_FILE,
            token,
        )
        return token

    def verify_setup_token(self, submitted_token: str) -> None:
        env_token = os.environ.get("ADMIN_SETUP_TOKEN", "").strip()
        if env_token == "replace-with-one-time-setup-token":
            env_token = ""

        if self.mode == "aws":
            if not env_token:
                raise BackendServiceError(
                    "ADMIN_SETUP_TOKEN environment variable must be configured on the server for initial AWS admin setup.",
                    status_code=503,
                )
            expected = env_token
        else:
            expected = self.get_or_create_local_setup_token()

        if not submitted_token or not hmac.compare_digest(submitted_token.strip(), expected):
            raise ValidationError("Invalid initial administrator setup token.")

    def clear_local_setup_token_file(self) -> None:
        if ADMIN_SETUP_TOKEN_FILE.exists():
            try:
                ADMIN_SETUP_TOKEN_FILE.unlink()
            except OSError:
                pass

    # ---------------- Users Operations ----------------

    def list_users(self) -> list[dict[str, Any]]:
        if self.mode == "local":
            return list(self._read_local_data()["users"])
        return self._scan_all(USERS_TABLE)

    def has_admin(self) -> bool:
        return any(u.get("role") == "admin" for u in self.list_users())

    def get_user_by_id(self, user_id: str) -> dict[str, Any] | None:
        if self.mode == "local":
            for user in self._read_local_data()["users"]:
                if user["user_id"] == user_id:
                    return dict(user)
            return None
        try:
            resp = self._table(USERS_TABLE).get_item(Key={"user_id": user_id})
            item = resp.get("Item")
            return normalize_dynamodb(item) if item else None
        except Exception as exc:
            self._handle_aws_error("get_user_by_id", exc)
            return None

    def get_user_by_email(self, email: str) -> dict[str, Any] | None:
        target = email.strip().lower()
        if self.mode == "local":
            for user in self._read_local_data()["users"]:
                if user["email"].lower() == target:
                    return dict(user)
            return None
        try:
            # Scan fallback works even if GSI is not yet created, or query GSI if available
            users = self._scan_all(USERS_TABLE)
            for user in users:
                if str(user.get("email", "")).lower() == target:
                    return user
            return None
        except BackendServiceError:
            raise
        except Exception as exc:
            self._handle_aws_error("get_user_by_email", exc)
            return None

    def get_user_by_identifier(self, identifier: str) -> dict[str, Any] | None:
        target = str(identifier or "").strip().lower()
        if not target:
            return None
        if self.mode == "local":
            for user in self._read_local_data()["users"]:
                if (
                    str(user.get("email", "")).lower() == target
                    or str(user.get("username", "")).lower() == target
                ):
                    return dict(user)
            return None
        try:
            users = self._scan_all(USERS_TABLE)
            for user in users:
                if (
                    str(user.get("email", "")).lower() == target
                    or str(user.get("username", "")).lower() == target
                ):
                    return user
            return None
        except BackendServiceError:
            raise
        except Exception as exc:
            self._handle_aws_error("get_user_by_identifier", exc)
            return None

    def create_user(self, payload: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        username = validate_username(payload.get("username"), payload["email"])
        user_item = {
            "user_id": f"usr-{uuid.uuid4().hex[:10]}",
            "username": username,
            "email": payload["email"],
            "full_name": payload["full_name"],
            "role": payload["role"],
            "blood_group": payload["blood_group"],
            "phone": payload["phone"],
            "city": payload["city"],
            "password_hash": generate_password_hash(payload["password"]),
            "is_available": payload["role"] == "donor",
            "last_donation_date": "",
            "created_at": now,
            "updated_at": now,
        }

        if self.mode == "local":
            with LOCAL_LOCK:
                data = self._read_local_data()
                if any(u["email"].lower() == user_item["email"].lower() for u in data["users"]):
                    raise ConflictError("An account with this email already exists.")
                if payload.get("username") and any(
                    str(u.get("username", "")).lower() == username for u in data["users"]
                ):
                    raise ConflictError("This username is already taken.")
                if user_item["role"] == "admin" and any(u["role"] == "admin" for u in data["users"]):
                    raise ConflictError("An administrator account already exists.")
                data["users"].append(user_item)
                self._write_local_data(data)
            return user_item

        if self.get_user_by_email(user_item["email"]):
            raise ConflictError("An account with this email already exists.")
        if payload.get("username") and self.get_user_by_identifier(username):
            raise ConflictError("This username is already taken.")
        if user_item["role"] == "admin" and self.has_admin():
            raise ConflictError("An administrator account already exists.")

        try:
            self._table(USERS_TABLE).put_item(
                Item=user_item,
                ConditionExpression="attribute_not_exists(user_id)",
            )
            return user_item
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                raise ConflictError("User ID collision occurred; please retry.")
            self._handle_aws_error("create_user", exc)
            return user_item
        except Exception as exc:
            self._handle_aws_error("create_user", exc)
            return user_item

    def update_donor_availability(self, user_id: str, is_available: bool) -> dict[str, Any]:
        now = utc_now_iso()
        if self.mode == "local":
            with LOCAL_LOCK:
                data = self._read_local_data()
                for user in data["users"]:
                    if user["user_id"] == user_id:
                        user["is_available"] = bool(is_available)
                        user["updated_at"] = now
                        self._write_local_data(data)
                        return dict(user)
                raise ValidationError("Donor account not found.")

        try:
            resp = self._table(USERS_TABLE).update_item(
                Key={"user_id": user_id},
                UpdateExpression="SET is_available = :avail, updated_at = :now",
                ExpressionAttributeValues={":avail": bool(is_available), ":now": now},
                ConditionExpression="attribute_exists(user_id)",
                ReturnValues="ALL_NEW",
            )
            return normalize_dynamodb(resp["Attributes"])
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                raise ValidationError("Donor account not found.")
            self._handle_aws_error("update_donor_availability", exc)
            return {}
        except Exception as exc:
            self._handle_aws_error("update_donor_availability", exc)
            return {}

    def update_user_profile(
        self,
        user_id: str,
        full_name: str,
        phone: str,
        city: str,
        blood_group: str,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        if self.mode == "local":
            with LOCAL_LOCK:
                data = self._read_local_data()
                for user in data["users"]:
                    if user["user_id"] == user_id:
                        user["full_name"] = full_name
                        user["phone"] = phone
                        user["city"] = city
                        user["blood_group"] = blood_group
                        user["updated_at"] = now
                        self._write_local_data(data)
                        return dict(user)
                raise ValidationError("User account not found.")

        try:
            resp = self._table(USERS_TABLE).update_item(
                Key={"user_id": user_id},
                UpdateExpression="SET full_name = :fn, phone = :ph, city = :ct, blood_group = :bg, updated_at = :now",
                ExpressionAttributeValues={
                    ":fn": full_name,
                    ":ph": phone,
                    ":ct": city,
                    ":bg": blood_group,
                    ":now": now,
                },
                ConditionExpression="attribute_exists(user_id)",
                ReturnValues="ALL_NEW",
            )
            return normalize_dynamodb(resp["Attributes"])
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                raise ValidationError("User account not found.")
            self._handle_aws_error("update_user_profile", exc)
            return {}
        except Exception as exc:
            self._handle_aws_error("update_user_profile", exc)
            return {}

    # ---------------- Inventory Operations ----------------

    def list_inventory(self) -> list[dict[str, Any]]:
        if self.mode == "local":
            items = list(self._read_local_data()["inventory"])
        else:
            items = self._scan_all(INVENTORY_TABLE)
            if not items:
                items = self._seed_aws_inventory_if_empty()

        order = {bg: idx for idx, bg in enumerate(BLOOD_GROUPS)}
        items.sort(key=lambda x: order.get(x.get("blood_group", ""), 99))
        return items

    def _seed_aws_inventory_if_empty(self) -> list[dict[str, Any]]:
        now = utc_now_iso()
        defaults = []
        for bg in BLOOD_GROUPS:
            item = {
                "blood_group": bg,
                "units_available": 10,
                "min_threshold": 6,
                "storage_center": "Central BloodBridge Hub",
                "status": "Healthy",
                "updated_by": "Initial AWS Seed",
                "updated_at": now,
            }
            try:
                self._table(INVENTORY_TABLE).put_item(
                    Item=item,
                    ConditionExpression="attribute_not_exists(blood_group)",
                )
            except ClientError:
                pass
            defaults.append(item)
        return defaults

    def get_inventory_item(self, blood_group: str) -> dict[str, Any] | None:
        if self.mode == "local":
            for item in self._read_local_data()["inventory"]:
                if item["blood_group"] == blood_group:
                    return dict(item)
            return None
        try:
            resp = self._table(INVENTORY_TABLE).get_item(Key={"blood_group": blood_group})
            item = resp.get("Item")
            return normalize_dynamodb(item) if item else None
        except Exception as exc:
            self._handle_aws_error("get_inventory_item", exc)
            return None

    def upsert_inventory(
        self,
        blood_group: str,
        units_available: int,
        min_threshold: int,
        storage_center: str,
        updated_by: str,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        status = compute_stock_status(units_available, min_threshold)
        updated_item = {
            "blood_group": blood_group,
            "units_available": units_available,
            "min_threshold": min_threshold,
            "storage_center": storage_center,
            "status": status,
            "updated_by": updated_by,
            "updated_at": now,
        }

        if self.mode == "local":
            with LOCAL_LOCK:
                data = self._read_local_data()
                replaced = False
                for idx, item in enumerate(data["inventory"]):
                    if item["blood_group"] == blood_group:
                        data["inventory"][idx] = updated_item
                        replaced = True
                        break
                if not replaced:
                    data["inventory"].append(updated_item)
                self._write_local_data(data)
        else:
            try:
                self._table(INVENTORY_TABLE).put_item(Item=updated_item)
            except Exception as exc:
                self._handle_aws_error("upsert_inventory", exc)

        if status in ("Low", "Critical"):
            self.publish_notification(
                event_type="LOW_STOCK_ALERT",
                subject=f"[BloodBridge] {status} Stock Alert: {blood_group} ({units_available} units)",
                message=(
                    f"Inventory for blood group {blood_group} at {storage_center} is now {status} "
                    f"with {units_available} unit(s) available (threshold: {min_threshold})."
                ),
                blood_group=blood_group,
            )

        return updated_item

    # ---------------- Blood Requests Operations ----------------

    def list_requests(self) -> list[dict[str, Any]]:
        if self.mode == "local":
            items = list(self._read_local_data()["requests"])
        else:
            items = self._scan_all(REQUESTS_TABLE)
        items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return items

    def get_request_by_id(self, request_id: str) -> dict[str, Any] | None:
        if self.mode == "local":
            for req in self._read_local_data()["requests"]:
                if req["request_id"] == request_id:
                    return dict(req)
            return None
        try:
            resp = self._table(REQUESTS_TABLE).get_item(Key={"request_id": request_id})
            item = resp.get("Item")
            return normalize_dynamodb(item) if item else None
        except Exception as exc:
            self._handle_aws_error("get_request_by_id", exc)
            return None

    def create_request(self, payload: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
        now = utc_now_iso()
        req_item = {
            "request_id": f"req-{uuid.uuid4().hex[:8]}",
            "recipient_id": payload["recipient_id"],
            "recipient_name": payload["recipient_name"],
            "hospital_name": payload["hospital_name"],
            "blood_group": payload["blood_group"],
            "units_requested": payload["units_requested"],
            "urgency": payload["urgency"],
            "status": "Pending",
            "notes": payload["notes"],
            "created_at": now,
            "updated_at": now,
        }

        if self.mode == "local":
            with LOCAL_LOCK:
                data = self._read_local_data()
                data["requests"].append(req_item)
                self._write_local_data(data)
        else:
            try:
                self._table(REQUESTS_TABLE).put_item(
                    Item=req_item,
                    ConditionExpression="attribute_not_exists(request_id)",
                )
            except Exception as exc:
                self._handle_aws_error("create_request", exc)

        notif = None
        if req_item["urgency"] in ("Urgent", "Critical"):
            notif = self.publish_notification(
                event_type="EMERGENCY_BLOOD_REQUEST",
                subject=f"[BloodBridge] {req_item['urgency'].upper()} Blood Request: {req_item['units_requested']}u {req_item['blood_group']}",
                message=(
                    f"{req_item['hospital_name']} submitted a {req_item['urgency']} request "
                    f"({req_item['request_id']}) for {req_item['units_requested']} unit(s) of {req_item['blood_group']}. "
                    f"Notes: {req_item['notes'] or 'None'}"
                ),
                blood_group=req_item["blood_group"],
            )
        return req_item, notif

    def transition_request_status(
        self,
        request_id: str,
        action: str,
        actor_name: str,
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        now = utc_now_iso()

        if action == "fulfill":
            return self._fulfill_request_atomic(request_id, actor_name, now)

        status_map = {
            "approve": ("Approved", ("Pending",)),
            "reject": ("Rejected", ("Pending", "Approved")),
            "cancel": ("Cancelled", ("Pending", "Approved")),
        }
        if action not in status_map:
            raise ValidationError("Invalid request action. Allowed: approve, fulfill, reject, cancel.")

        new_status, allowed_from = status_map[action]

        if self.mode == "local":
            with LOCAL_LOCK:
                data = self._read_local_data()
                target = None
                for req in data["requests"]:
                    if req["request_id"] == request_id:
                        target = req
                        break
                if not target:
                    raise ValidationError("Blood request not found.")
                if target["status"] not in allowed_from:
                    raise ConflictError(
                        f"Cannot {action} request in '{target['status']}' state."
                    )
                target["status"] = new_status
                target["updated_at"] = now
                target["reviewed_by"] = actor_name
                self._write_local_data(data)
                updated_req = dict(target)
        else:
            existing = self.get_request_by_id(request_id)
            if not existing:
                raise ValidationError("Blood request not found.")
            if existing["status"] not in allowed_from:
                raise ConflictError(f"Cannot {action} request in '{existing['status']}' state.")
            try:
                expr_values: dict[str, Any] = {
                    ":new_st": new_status,
                    ":now": now,
                    ":actor": actor_name,
                }
                cond_parts = []
                for idx, st in enumerate(allowed_from):
                    key = f":allowed{idx}"
                    expr_values[key] = st
                    cond_parts.append(f"#st = {key}")
                resp = self._table(REQUESTS_TABLE).update_item(
                    Key={"request_id": request_id},
                    UpdateExpression="SET #st = :new_st, updated_at = :now, reviewed_by = :actor",
                    ConditionExpression=" OR ".join(cond_parts),
                    ExpressionAttributeNames={"#st": "status"},
                    ExpressionAttributeValues=expr_values,
                    ReturnValues="ALL_NEW",
                )
                updated_req = normalize_dynamodb(resp["Attributes"])
            except ClientError as exc:
                if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                    raise ConflictError("Request status changed concurrently; please refresh.")
                self._handle_aws_error(f"transition_request_status({action})", exc)
                updated_req = {}

        notif = self.publish_notification(
            event_type="REQUEST_STATUS_UPDATED",
            subject=f"[BloodBridge] Request {request_id} {new_status}",
            message=(
                f"Blood request {request_id} for {updated_req['units_requested']}u of "
                f"{updated_req['blood_group']} ({updated_req['hospital_name']}) was marked {new_status} by {actor_name}."
            ),
            blood_group=updated_req["blood_group"],
        )
        return updated_req, notif

    def _fulfill_request_atomic(
        self, request_id: str, actor_name: str, now: str
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """Atomically decrements inventory and marks request Fulfilled (DynamoDB TransactWriteItems in AWS mode)."""
        if self.mode == "local":
            with LOCAL_LOCK:
                data = self._read_local_data()
                target_req = None
                for req in data["requests"]:
                    if req["request_id"] == request_id:
                        target_req = req
                        break
                if not target_req:
                    raise ValidationError("Blood request not found.")
                if target_req["status"] not in ("Pending", "Approved"):
                    raise ConflictError(f"Cannot fulfill request in '{target_req['status']}' state.")

                bg = target_req["blood_group"]
                qty = int(target_req["units_requested"])
                inv_item = None
                for item in data["inventory"]:
                    if item["blood_group"] == bg:
                        inv_item = item
                        break
                if not inv_item or int(inv_item["units_available"]) < qty:
                    avail = int(inv_item["units_available"]) if inv_item else 0
                    raise ConflictError(
                        f"Insufficient {bg} inventory to fulfill request ({avail} available, {qty} requested)."
                    )

                new_units = int(inv_item["units_available"]) - qty
                inv_item["units_available"] = new_units
                inv_item["status"] = compute_stock_status(new_units, int(inv_item["min_threshold"]))
                inv_item["updated_by"] = actor_name
                inv_item["updated_at"] = now

                target_req["status"] = "Fulfilled"
                target_req["fulfilled_by"] = actor_name
                target_req["updated_at"] = now
                self._write_local_data(data)
                updated_req = dict(target_req)
                inv_snapshot = dict(inv_item)
        else:
            existing_req = self.get_request_by_id(request_id)
            if not existing_req:
                raise ValidationError("Blood request not found.")
            if existing_req["status"] not in ("Pending", "Approved"):
                raise ConflictError(f"Cannot fulfill request in '{existing_req['status']}' state.")

            bg = existing_req["blood_group"]
            qty = int(existing_req["units_requested"])
            inv_item = self.get_inventory_item(bg)
            if not inv_item:
                raise ConflictError(f"Inventory record for {bg} does not exist.")

            projected_units = int(inv_item["units_available"]) - qty
            if projected_units < 0:
                raise ConflictError(
                    f"Insufficient {bg} inventory to fulfill request ({inv_item['units_available']} available, {qty} requested)."
                )
            new_inv_status = compute_stock_status(projected_units, int(inv_item["min_threshold"]))

            try:
                self.ddb_client.transact_write_items(
                    TransactItems=[
                        {
                            "Update": {
                                "TableName": INVENTORY_TABLE,
                                "Key": {"blood_group": {"S": bg}},
                                "UpdateExpression": "SET units_available = units_available - :qty, #st = :inv_st, updated_by = :actor, updated_at = :now",
                                "ConditionExpression": "units_available >= :qty",
                                "ExpressionAttributeNames": {"#st": "status"},
                                "ExpressionAttributeValues": {
                                    ":qty": {"N": str(qty)},
                                    ":inv_st": {"S": new_inv_status},
                                    ":actor": {"S": actor_name},
                                    ":now": {"S": now},
                                },
                            }
                        },
                        {
                            "Update": {
                                "TableName": REQUESTS_TABLE,
                                "Key": {"request_id": {"S": request_id}},
                                "UpdateExpression": "SET #st = :fulfilled, fulfilled_by = :actor, updated_at = :now",
                                "ConditionExpression": "#st IN (:pending, :approved)",
                                "ExpressionAttributeNames": {"#st": "status"},
                                "ExpressionAttributeValues": {
                                    ":fulfilled": {"S": "Fulfilled"},
                                    ":pending": {"S": "Pending"},
                                    ":approved": {"S": "Approved"},
                                    ":actor": {"S": actor_name},
                                    ":now": {"S": now},
                                },
                            }
                        },
                    ]
                )
            except ClientError as exc:
                code = exc.response.get("Error", {}).get("Code", "")
                if code == "TransactionCanceledException":
                    raise ConflictError(
                        f"Atomic fulfillment transaction failed: insufficient {bg} stock or request status changed."
                    )
                self._handle_aws_error("transact_write_items(fulfill_request)", exc)

            updated_req = self.get_request_by_id(request_id) or existing_req
            inv_snapshot = self.get_inventory_item(bg) or {
                "blood_group": bg,
                "units_available": projected_units,
                "min_threshold": inv_item["min_threshold"],
                "status": new_inv_status,
                "storage_center": inv_item.get("storage_center", "Central BloodBridge Hub"),
            }

        notif = self.publish_notification(
            event_type="REQUEST_STATUS_UPDATED",
            subject=f"[BloodBridge] Request {request_id} Fulfilled",
            message=(
                f"Blood request {request_id} for {updated_req['units_requested']}u of "
                f"{updated_req['blood_group']} ({updated_req['hospital_name']}) has been fulfilled by {actor_name}."
            ),
            blood_group=updated_req["blood_group"],
        )

        if inv_snapshot["status"] in ("Low", "Critical"):
            self.publish_notification(
                event_type="LOW_STOCK_ALERT",
                subject=f"[BloodBridge] {inv_snapshot['status']} Stock Alert: {inv_snapshot['blood_group']}",
                message=(
                    f"After fulfilling request {request_id}, {inv_snapshot['blood_group']} stock dropped to "
                    f"{inv_snapshot['units_available']} unit(s) (threshold: {inv_snapshot['min_threshold']})."
                ),
                blood_group=inv_snapshot["blood_group"],
            )

        return updated_req, notif

    def delete_request(self, request_id: str) -> None:
        if self.mode == "local":
            with LOCAL_LOCK:
                data = self._read_local_data()
                for idx, req in enumerate(data["requests"]):
                    if req["request_id"] == request_id:
                        if req["status"] == "Fulfilled":
                            raise ConflictError("Fulfilled requests are preserved for audit and cannot be deleted.")
                        data["requests"].pop(idx)
                        self._write_local_data(data)
                        return
                raise ValidationError("Blood request not found.")

        existing = self.get_request_by_id(request_id)
        if not existing:
            raise ValidationError("Blood request not found.")
        if existing["status"] == "Fulfilled":
            raise ConflictError("Fulfilled requests are preserved for audit and cannot be deleted.")
        try:
            self._table(REQUESTS_TABLE).delete_item(
                Key={"request_id": request_id},
                ConditionExpression="#st <> :fulfilled",
                ExpressionAttributeNames={"#st": "status"},
                ExpressionAttributeValues={":fulfilled": "Fulfilled"},
            )
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                raise ConflictError("Fulfilled requests cannot be deleted.")
            self._handle_aws_error("delete_request", exc)
        except Exception as exc:
            self._handle_aws_error("delete_request", exc)

    # ---------------- Donations Operations ----------------

    def list_donations(self) -> list[dict[str, Any]]:
        if self.mode == "local":
            items = list(self._read_local_data()["donations"])
        else:
            items = self._scan_all(DONATIONS_TABLE)
        items.sort(key=lambda x: x.get("scheduled_date", ""), reverse=True)
        return items

    def get_donation_by_id(self, donation_id: str) -> dict[str, Any] | None:
        if self.mode == "local":
            for don in self._read_local_data()["donations"]:
                if don["donation_id"] == donation_id:
                    return dict(don)
            return None
        try:
            resp = self._table(DONATIONS_TABLE).get_item(Key={"donation_id": donation_id})
            item = resp.get("Item")
            return normalize_dynamodb(item) if item else None
        except Exception as exc:
            self._handle_aws_error("get_donation_by_id", exc)
            return None

    def create_donation(self, payload: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
        now = utc_now_iso()
        don_item = {
            "donation_id": f"don-{uuid.uuid4().hex[:8]}",
            "donor_id": payload["donor_id"],
            "donor_name": payload["donor_name"],
            "blood_group": payload["blood_group"],
            "units": payload["units"],
            "scheduled_date": payload["scheduled_date"],
            "center_name": payload["center_name"],
            "status": "Scheduled",
            "notes": payload["notes"],
            "created_at": now,
            "updated_at": now,
        }

        if self.mode == "local":
            with LOCAL_LOCK:
                data = self._read_local_data()
                data["donations"].append(don_item)
                self._write_local_data(data)
        else:
            try:
                self._table(DONATIONS_TABLE).put_item(
                    Item=don_item,
                    ConditionExpression="attribute_not_exists(donation_id)",
                )
            except Exception as exc:
                self._handle_aws_error("create_donation", exc)

        notif = self.publish_notification(
            event_type="DONATION_SCHEDULED",
            subject=f"[BloodBridge] Donation Scheduled: {don_item['blood_group']} on {don_item['scheduled_date']}",
            message=(
                f"Donor {don_item['donor_name']} scheduled a {don_item['units']}u {don_item['blood_group']} "
                f"donation at {don_item['center_name']} for {don_item['scheduled_date']}."
            ),
            blood_group=don_item["blood_group"],
        )
        return don_item, notif

    def transition_donation_status(
        self,
        donation_id: str,
        action: str,
        actor_name: str,
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        now = utc_now_iso()
        today_str = today_iso()

        if action == "cancel":
            if self.mode == "local":
                with LOCAL_LOCK:
                    data = self._read_local_data()
                    for don in data["donations"]:
                        if don["donation_id"] == donation_id:
                            if don["status"] != "Scheduled":
                                raise ConflictError(f"Cannot cancel donation in '{don['status']}' state.")
                            don["status"] = "Cancelled"
                            don["updated_at"] = now
                            self._write_local_data(data)
                            updated = dict(don)
                            break
                    else:
                        raise ValidationError("Donation appointment not found.")
            else:
                existing = self.get_donation_by_id(donation_id)
                if not existing:
                    raise ValidationError("Donation appointment not found.")
                if existing["status"] != "Scheduled":
                    raise ConflictError(f"Cannot cancel donation in '{existing['status']}' state.")
                try:
                    resp = self._table(DONATIONS_TABLE).update_item(
                        Key={"donation_id": donation_id},
                        UpdateExpression="SET #st = :cancelled, updated_at = :now",
                        ConditionExpression="#st = :scheduled",
                        ExpressionAttributeNames={"#st": "status"},
                        ExpressionAttributeValues={":cancelled": "Cancelled", ":scheduled": "Scheduled", ":now": now},
                        ReturnValues="ALL_NEW",
                    )
                    updated = normalize_dynamodb(resp["Attributes"])
                except ClientError as exc:
                    if exc.response.get("Error", {}).get("Code") == "ConditionalCheckFailedException":
                        raise ConflictError("Donation status changed concurrently.")
                    self._handle_aws_error("cancel_donation", exc)
                    updated = {}

            notif = self.publish_notification(
                event_type="DONATION_CANCELLED",
                subject=f"[BloodBridge] Donation {donation_id} Cancelled",
                message=f"Donation appointment {donation_id} ({updated['blood_group']}) was cancelled by {actor_name}.",
                blood_group=updated["blood_group"],
            )
            return updated, notif

        if action != "complete":
            raise ValidationError("Invalid donation action. Allowed: complete, cancel.")

        # Complete donation atomically: increment inventory, mark donation Completed, update donor last_donation_date
        if self.mode == "local":
            with LOCAL_LOCK:
                data = self._read_local_data()
                target_don = None
                for don in data["donations"]:
                    if don["donation_id"] == donation_id:
                        target_don = don
                        break
                if not target_don:
                    raise ValidationError("Donation appointment not found.")
                if target_don["status"] != "Scheduled":
                    raise ConflictError(f"Cannot complete donation in '{target_don['status']}' state.")

                bg = target_don["blood_group"]
                qty = int(target_don["units"])
                inv_item = None
                for item in data["inventory"]:
                    if item["blood_group"] == bg:
                        inv_item = item
                        break
                if not inv_item:
                    inv_item = {
                        "blood_group": bg,
                        "units_available": 0,
                        "min_threshold": 8,
                        "storage_center": target_don["center_name"],
                        "status": "Critical",
                        "updated_by": actor_name,
                        "updated_at": now,
                    }
                    data["inventory"].append(inv_item)

                new_units = int(inv_item["units_available"]) + qty
                inv_item["units_available"] = new_units
                inv_item["status"] = compute_stock_status(new_units, int(inv_item["min_threshold"]))
                inv_item["updated_by"] = actor_name
                inv_item["updated_at"] = now

                target_don["status"] = "Completed"
                target_don["updated_at"] = now

                for user in data["users"]:
                    if user["user_id"] == target_don["donor_id"]:
                        user["last_donation_date"] = today_str
                        user["updated_at"] = now
                        break

                self._write_local_data(data)
                updated_don = dict(target_don)
        else:
            existing = self.get_donation_by_id(donation_id)
            if not existing:
                raise ValidationError("Donation appointment not found.")
            if existing["status"] != "Scheduled":
                raise ConflictError(f"Cannot complete donation in '{existing['status']}' state.")

            bg = existing["blood_group"]
            qty = int(existing["units"])
            inv_item = self.get_inventory_item(bg)
            if not inv_item:
                self._seed_aws_inventory_if_empty()
                inv_item = self.get_inventory_item(bg)
            projected_units = int(inv_item["units_available"]) + qty
            new_inv_status = compute_stock_status(projected_units, int(inv_item["min_threshold"]))

            try:
                self.ddb_client.transact_write_items(
                    TransactItems=[
                        {
                            "Update": {
                                "TableName": INVENTORY_TABLE,
                                "Key": {"blood_group": {"S": bg}},
                                "UpdateExpression": "SET units_available = units_available + :qty, #st = :inv_st, updated_by = :actor, updated_at = :now",
                                "ExpressionAttributeNames": {"#st": "status"},
                                "ExpressionAttributeValues": {
                                    ":qty": {"N": str(qty)},
                                    ":inv_st": {"S": new_inv_status},
                                    ":actor": {"S": actor_name},
                                    ":now": {"S": now},
                                },
                            }
                        },
                        {
                            "Update": {
                                "TableName": DONATIONS_TABLE,
                                "Key": {"donation_id": {"S": donation_id}},
                                "UpdateExpression": "SET #st = :completed, updated_at = :now",
                                "ConditionExpression": "#st = :scheduled",
                                "ExpressionAttributeNames": {"#st": "status"},
                                "ExpressionAttributeValues": {
                                    ":completed": {"S": "Completed"},
                                    ":scheduled": {"S": "Scheduled"},
                                    ":now": {"S": now},
                                },
                            }
                        },
                        {
                            "Update": {
                                "TableName": USERS_TABLE,
                                "Key": {"user_id": {"S": existing["donor_id"]}},
                                "UpdateExpression": "SET last_donation_date = :today, updated_at = :now",
                                "ExpressionAttributeValues": {
                                    ":today": {"S": today_str},
                                    ":now": {"S": now},
                                },
                            }
                        },
                    ]
                )
            except ClientError as exc:
                code = exc.response.get("Error", {}).get("Code", "")
                if code == "TransactionCanceledException":
                    raise ConflictError("Atomic donation completion failed: donation state changed concurrently.")
                self._handle_aws_error("transact_write_items(complete_donation)", exc)

            updated_don = self.get_donation_by_id(donation_id) or existing

        notif = self.publish_notification(
            event_type="DONATION_COMPLETED",
            subject=f"[BloodBridge] Donation Completed: +{updated_don['units']}u {updated_don['blood_group']}",
            message=(
                f"Donation {donation_id} by {updated_don['donor_name']} ({updated_don['units']}u {updated_don['blood_group']}) "
                f"was verified complete by {actor_name}. Blood inventory has been replenished."
            ),
            blood_group=updated_don["blood_group"],
        )
        return updated_don, notif

    # ---------------- Notifications & Amazon SNS ----------------

    def list_notifications(self) -> list[dict[str, Any]]:
        if self.mode == "local":
            items = list(self._read_local_data()["notifications"])
        else:
            items = self._scan_all(NOTIFICATIONS_TABLE)
        items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        return items

    def publish_notification(
        self,
        event_type: str,
        subject: str,
        message: str,
        blood_group: str = "ALL",
    ) -> dict[str, Any]:
        now = utc_now_iso()
        notif_id = f"notif-{uuid.uuid4().hex[:8]}"

        if self.mode == "local":
            sim_id = f"sim-sns-{uuid.uuid4().hex[:12]}"
            entry = {
                "notification_id": notif_id,
                "event_type": event_type,
                "subject": subject[:100],
                "message": message,
                "blood_group": blood_group,
                "delivery_mode": "local_simulation",
                "sns_message_id": sim_id,
                "created_at": now,
            }
            logger.info("[LOCAL SNS SIMULATION] (%s) %s -> %s", sim_id, subject, message)
            with LOCAL_LOCK:
                data = self._read_local_data()
                data["notifications"].append(entry)
                # Retain latest 200 notifications locally
                if len(data["notifications"]) > 200:
                    data["notifications"] = data["notifications"][-200:]
                self._write_local_data(data)
            return entry

        if not SNS_TOPIC_ARN:
            raise BackendServiceError(
                "SNS_TOPIC_ARN environment variable is required when running in AWS mode.",
                status_code=503,
            )

        try:
            sns_resp = self.sns_client.publish(
                TopicArn=SNS_TOPIC_ARN,
                Subject=subject[:100],
                Message=message,
                MessageAttributes={
                    "event_type": {"DataType": "String", "StringValue": event_type},
                    "blood_group": {"DataType": "String", "StringValue": blood_group},
                },
            )
            sns_message_id = sns_resp.get("MessageId", "")
        except Exception as exc:
            self._handle_aws_error("sns.publish", exc)
            sns_message_id = ""

        entry = {
            "notification_id": notif_id,
            "event_type": event_type,
            "subject": subject[:100],
            "message": message,
            "blood_group": blood_group,
            "delivery_mode": "aws_sns",
            "sns_message_id": sns_message_id,
            "created_at": now,
        }
        try:
            self._table(NOTIFICATIONS_TABLE).put_item(Item=entry)
        except Exception as exc:
            logger.warning("SNS published (%s), but failed to log notification audit item: %s", sns_message_id, exc)
        return entry


engine = BloodBridgeEngine()

# Ensure local setup token is generated at startup if in local mode and no admin exists yet
if engine.mode == "local" and not engine.has_admin():
    engine.get_or_create_local_setup_token()


# ---------------------------------------------------------------------------
# Auth Context, Decorators & Error Handlers
# ---------------------------------------------------------------------------


@app.before_request
def load_current_user() -> None:
    user_id = session.get("user_id")
    g.user = None
    if user_id:
        try:
            user = engine.get_user_by_id(user_id)
            if user:
                g.user = sanitize_user(user)
            else:
                session.clear()
        except BackendServiceError as exc:
            logger.error("Session lookup error: %s", exc)
            g.user = None


@app.context_processor
def inject_globals() -> dict[str, Any]:
    try:
        admin_exists = engine.has_admin()
    except BackendServiceError:
        admin_exists = True
    return {
        "current_user": g.user,
        "app_mode": engine.mode,
        "configured_mode": CONFIGURED_MODE,
        "aws_region": AWS_REGION,
        "blood_groups": BLOOD_GROUPS,
        "blood_centers": BLOOD_CENTERS,
        "admin_exists": admin_exists,
    }


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not g.user:
            if request.path.startswith("/api/"):
                return jsonify({"error": "Authentication required."}), 401
            flash("Please sign in to access that page.", "warning")
            return redirect(url_for("login_page", next=request.path))
        return fn(*args, **kwargs)

    return wrapper


def roles_required(*roles: str):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not g.user:
                if request.path.startswith("/api/"):
                    return jsonify({"error": "Authentication required."}), 401
                flash("Please sign in to continue.", "warning")
                return redirect(url_for("login_page", next=request.path))
            if g.user.get("role") not in roles:
                if request.path.startswith("/api/"):
                    return jsonify({"error": f"Forbidden: requires role {', '.join(roles)}."}), 403
                abort(403)
            return fn(*args, **kwargs)

        return wrapper

    return decorator


@app.errorhandler(ValidationError)
def handle_validation_error(exc: ValidationError):
    if request.path.startswith("/api/"):
        return jsonify({"error": str(exc)}), 400
    flash(str(exc), "error")
    return redirect(request.referrer or url_for("index"))


@app.errorhandler(ConflictError)
def handle_conflict_error(exc: ConflictError):
    if request.path.startswith("/api/"):
        return jsonify({"error": str(exc)}), 409
    flash(str(exc), "error")
    return redirect(request.referrer or url_for("index"))


@app.errorhandler(BackendServiceError)
def handle_backend_error(exc: BackendServiceError):
    if request.path.startswith("/api/"):
        return jsonify({"error": str(exc), "mode": engine.mode}), exc.status_code
    return render_template("error.html", code=exc.status_code, title="AWS / Storage Service Error", message=str(exc)), exc.status_code


@app.errorhandler(403)
def handle_403(_exc):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Forbidden: insufficient permissions."}), 403
    return render_template(
        "error.html",
        code=403,
        title="Access Denied",
        message="You do not have permission to view or modify this resource.",
    ), 403


@app.errorhandler(404)
def handle_404(_exc):
    if request.path.startswith("/api/"):
        return jsonify({"error": "Resource not found."}), 404
    return render_template(
        "error.html",
        code=404,
        title="Page Not Found",
        message="The requested BloodBridge page or endpoint does not exist.",
    ), 404


# ---------------------------------------------------------------------------
# HTML Page Routes
# ---------------------------------------------------------------------------


@app.route("/")
def index():
    inventory = engine.list_inventory()
    requests_list = engine.list_requests()
    donors = [u for u in engine.list_users() if u.get("role") == "donor"]
    notifications = engine.list_notifications()[:4]
    total_units = sum(int(i.get("units_available", 0)) for i in inventory)
    critical_groups = [i["blood_group"] for i in inventory if i.get("status") == "Critical"]
    open_requests = sum(1 for r in requests_list if r.get("status") in ("Pending", "Approved"))
    available_donors = sum(1 for d in donors if d.get("is_available"))
    insights = compute_resource_insights(inventory, requests_list)

    return render_template(
        "index.html",
        inventory=inventory,
        total_units=total_units,
        critical_groups=critical_groups,
        open_requests=open_requests,
        available_donors=available_donors,
        insights=insights,
        notifications=notifications,
        compatibility=BLOOD_COMPATIBILITY,
    )


@app.route("/login", methods=["GET", "POST"])
def login_page():
    if g.user:
        return redirect(url_for("dashboard_page"))

    if request.method == "POST":
        identifier = str(
            request.form.get("identifier") or request.form.get("email") or ""
        ).strip()
        password = str(request.form.get("password") or "")
        remember = request.form.get("remember") == "on"
        if not identifier:
            flash("Please enter your username or email.", "error")
            return render_template("login.html", identifier=identifier), 400

        user = engine.get_user_by_identifier(identifier)
        if not user or not check_password_hash(user.get("password_hash", ""), password):
            flash("Invalid username/email or password.", "error")
            return render_template("login.html", identifier=identifier), 401

        session.clear()
        session.permanent = remember or True
        session["user_id"] = user["user_id"]
        session["role"] = user["role"]
        flash(f"Welcome back, {user['full_name']}!", "success")
        next_url = request.args.get("next", "")
        if next_url and next_url.startswith("/") and not next_url.startswith("//"):
            return redirect(next_url)
        return redirect(url_for("dashboard_page"))

    return render_template("login.html", identifier="")


@app.route("/register", methods=["GET", "POST"])
def register_page():
    if g.user:
        return redirect(url_for("dashboard_page"))

    if request.method == "POST":
        role = str(request.form.get("role") or "").strip().lower()
        if role not in PUBLIC_ROLES:
            flash("Public registration is restricted to Donors and Recipients. Administrators require protected initial setup.", "error")
            return render_template("register.html"), 403

        email = validate_email(request.form.get("email"))
        payload = {
            "username": validate_username(request.form.get("username"), email),
            "full_name": validate_text(request.form.get("full_name"), "Full name / Organization", 2, 100),
            "email": email,
            "password": validate_password(request.form.get("password")),
            "role": role,
            "blood_group": validate_blood_group(request.form.get("blood_group")),
            "phone": validate_phone(request.form.get("phone")),
            "city": validate_text(request.form.get("city"), "City", 2, 80),
        }
        try:
            user = engine.create_user(payload)
        except ConflictError as exc:
            flash(str(exc), "error")
            return render_template("register.html"), 409

        session.clear()
        session.permanent = True
        session["user_id"] = user["user_id"]
        session["role"] = user["role"]
        flash("Account created successfully! Welcome to BloodBridge.", "success")
        return redirect(url_for("dashboard_page"))

    return render_template("register.html")


@app.route("/setup-admin", methods=["GET", "POST"])
def setup_admin_page():
    if engine.has_admin():
        flash("Initial administrator setup is already complete.", "warning")
        return redirect(url_for("login_page"))

    token_hint = ""
    if engine.mode == "local":
        engine.get_or_create_local_setup_token()
        token_hint = f"Local Demo Mode: setup token is stored in {ADMIN_SETUP_TOKEN_FILE.name} (or ADMIN_SETUP_TOKEN env var)."

    if request.method == "POST":
        submitted_token = str(request.form.get("setup_token") or "")
        try:
            engine.verify_setup_token(submitted_token)
            payload = {
                "full_name": validate_text(request.form.get("full_name"), "Administrator name", 2, 100),
                "email": validate_email(request.form.get("email")),
                "password": validate_password(request.form.get("password")),
                "role": "admin",
                "blood_group": validate_blood_group(request.form.get("blood_group") or "O+"),
                "phone": validate_phone(request.form.get("phone")),
                "city": validate_text(request.form.get("city"), "City", 2, 80),
            }
            admin_user = engine.create_user(payload)
            engine.clear_local_setup_token_file()
        except (ValidationError, ConflictError) as exc:
            flash(str(exc), "error")
            return render_template("setup_admin.html", token_hint=token_hint), 400

        session.clear()
        session.permanent = True
        session["user_id"] = admin_user["user_id"]
        session["role"] = "admin"
        flash("Initial Administrator account created and activated.", "success")
        return redirect(url_for("dashboard_page"))

    return render_template("setup_admin.html", token_hint=token_hint)


@app.route("/logout", methods=["GET", "POST"])
def logout_page():
    session.clear()
    flash("You have been signed out securely.", "success")
    return redirect(url_for("index"))


@app.route("/dashboard")
@login_required
def dashboard_page():
    inventory = engine.list_inventory()
    all_requests = engine.list_requests()
    all_donations = engine.list_donations()
    all_users = engine.list_users()
    notifications = engine.list_notifications()[:6]

    role = g.user["role"]
    if role == "recipient":
        visible_requests = [r for r in all_requests if r.get("recipient_id") == g.user["user_id"]]
    else:
        visible_requests = all_requests

    if role == "donor":
        visible_donations = [d for d in all_donations if d.get("donor_id") == g.user["user_id"]]
    else:
        visible_donations = all_donations

    stats = {
        "total_units": sum(int(i.get("units_available", 0)) for i in inventory),
        "critical_count": sum(1 for i in inventory if i.get("status") in ("Critical", "Low")),
        "pending_requests": sum(1 for r in visible_requests if r.get("status") in ("Pending", "Approved")),
        "fulfilled_requests": sum(1 for r in visible_requests if r.get("status") == "Fulfilled"),
        "scheduled_donations": sum(1 for d in visible_donations if d.get("status") == "Scheduled"),
        "available_donors": sum(1 for u in all_users if u.get("role") == "donor" and u.get("is_available")),
    }

    low_stock_items = [i for i in inventory if i.get("status") in ("Critical", "Low")]
    insights = compute_resource_insights(inventory, visible_requests)

    return render_template(
        "dashboard.html",
        stats=stats,
        inventory=inventory,
        low_stock_items=low_stock_items,
        insights=insights,
        recent_requests=visible_requests[:6],
        recent_donations=visible_donations[:6],
        notifications=notifications,
        compatibility=BLOOD_COMPATIBILITY,
    )


@app.route("/inventory")
@login_required
def inventory_page():
    inventory = engine.list_inventory()
    return render_template(
        "inventory.html",
        inventory=inventory,
        compatibility=BLOOD_COMPATIBILITY,
    )


@app.route("/requests")
@login_required
def requests_page():
    all_requests = engine.list_requests()
    if g.user["role"] == "recipient":
        visible_requests = [r for r in all_requests if r.get("recipient_id") == g.user["user_id"]]
    else:
        visible_requests = all_requests
    inventory_map = {item["blood_group"]: item for item in engine.list_inventory()}
    return render_template(
        "requests.html",
        requests_list=visible_requests,
        inventory_map=inventory_map,
        urgency_levels=URGENCY_LEVELS,
    )


@app.route("/donors")
@login_required
def donors_page():
    all_users = engine.list_users()
    donors = []
    for u in all_users:
        if u.get("role") == "donor":
            d = sanitize_user(u)
            eligible_now, eligibility_label = compute_donor_eligibility(d.get("last_donation_date", ""))
            d["eligible_now"] = eligible_now
            d["eligibility_label"] = eligibility_label
            donors.append(d)
    all_donations = engine.list_donations()
    if g.user["role"] == "donor":
        visible_donations = [d for d in all_donations if d.get("donor_id") == g.user["user_id"]]
    elif g.user["role"] == "admin":
        visible_donations = all_donations
    else:
        visible_donations = []

    return render_template(
        "donors.html",
        donors=donors,
        donations=visible_donations,
        today=today_iso(),
    )


@app.route("/notifications")
@login_required
def notifications_page():
    notifications = engine.list_notifications()
    return render_template("notifications.html", notifications=notifications)


# ---------------------------------------------------------------------------
# REST API Endpoints
# ---------------------------------------------------------------------------


def _json_body() -> dict[str, Any]:
    data = request.get_json(silent=True)
    if data is None:
        raise ValidationError("Request body must be valid JSON.")
    if not isinstance(data, dict):
        raise ValidationError("JSON payload must be an object.")
    return data


@app.route("/api/health", methods=["GET"])
def api_health():
    inv = engine.list_inventory()
    return jsonify(
        {
            "status": "ok",
            "application": "BloodBridge",
            "mode": engine.mode,
            "configured_mode": CONFIGURED_MODE,
            "aws_region": AWS_REGION,
            "tables": {
                "users": USERS_TABLE,
                "inventory": INVENTORY_TABLE,
                "requests": REQUESTS_TABLE,
                "donations": DONATIONS_TABLE,
                "notifications": NOTIFICATIONS_TABLE,
            },
            "sns_configured": bool(SNS_TOPIC_ARN) if engine.mode == "aws" else True,
            "admin_initialized": engine.has_admin(),
            "total_blood_units": sum(int(i.get("units_available", 0)) for i in inv),
            "startup_note": engine.startup_note,
        }
    )


@app.route("/api/auth/setup-admin", methods=["POST"])
def api_setup_admin():
    if engine.has_admin():
        return jsonify({"error": "Initial administrator setup has already been completed."}), 403

    body = _json_body()
    engine.verify_setup_token(str(body.get("setup_token") or ""))
    payload = {
        "full_name": validate_text(body.get("full_name"), "Administrator name", 2, 100),
        "email": validate_email(body.get("email")),
        "password": validate_password(body.get("password")),
        "role": "admin",
        "blood_group": validate_blood_group(body.get("blood_group") or "O+"),
        "phone": validate_phone(body.get("phone")),
        "city": validate_text(body.get("city"), "City", 2, 80),
    }
    admin_user = engine.create_user(payload)
    engine.clear_local_setup_token_file()

    session.clear()
    session.permanent = True
    session["user_id"] = admin_user["user_id"]
    session["role"] = "admin"
    return jsonify({"message": "Initial administrator created.", "user": sanitize_user(admin_user)}), 201


@app.route("/api/auth/register", methods=["POST"])
def api_register():
    body = _json_body()
    role = str(body.get("role") or "").strip().lower()
    if role not in PUBLIC_ROLES:
        return (
            jsonify(
                {
                    "error": "Public registration only supports 'donor' or 'recipient'. Administrators must use protected initial setup."
                }
            ),
            403,
        )

    email = validate_email(body.get("email"))
    payload = {
        "username": validate_username(body.get("username"), email),
        "full_name": validate_text(body.get("full_name"), "Full name", 2, 100),
        "email": email,
        "password": validate_password(body.get("password")),
        "role": role,
        "blood_group": validate_blood_group(body.get("blood_group")),
        "phone": validate_phone(body.get("phone")),
        "city": validate_text(body.get("city"), "City", 2, 80),
    }
    user = engine.create_user(payload)

    session.clear()
    session.permanent = True
    session["user_id"] = user["user_id"]
    session["role"] = user["role"]
    return jsonify({"message": "Registration successful.", "user": sanitize_user(user)}), 201


@app.route("/api/auth/login", methods=["POST"])
def api_login():
    body = _json_body()
    identifier = str(
        body.get("identifier") or body.get("email") or body.get("username") or ""
    ).strip()
    if not identifier:
        raise ValidationError("Please provide a username or email address.")
    password = str(body.get("password") or "")
    user = engine.get_user_by_identifier(identifier)
    if not user or not check_password_hash(user.get("password_hash", ""), password):
        return jsonify({"error": "Invalid username/email or password."}), 401

    session.clear()
    session.permanent = True
    session["user_id"] = user["user_id"]
    session["role"] = user["role"]
    return jsonify({"message": "Login successful.", "user": sanitize_user(user)})


@app.route("/api/auth/logout", methods=["POST"])
def api_logout():
    session.clear()
    return jsonify({"message": "Logged out successfully."})


@app.route("/api/auth/me", methods=["GET"])
@login_required
def api_me():
    return jsonify({"user": g.user, "mode": engine.mode})


@app.route("/api/auth/profile", methods=["PATCH"])
@login_required
def api_update_profile():
    body = _json_body()
    full_name = validate_text(body.get("full_name"), "Full name", 2, 100)
    phone = validate_phone(body.get("phone"))
    city = validate_text(body.get("city"), "City", 2, 80)
    blood_group = validate_blood_group(body.get("blood_group"))
    updated = engine.update_user_profile(
        user_id=g.user["user_id"],
        full_name=full_name,
        phone=phone,
        city=city,
        blood_group=blood_group,
    )
    return jsonify({"message": "Profile updated successfully.", "user": sanitize_user(updated)})


@app.route("/api/inventory", methods=["GET"])
def api_list_inventory():
    return jsonify({"inventory": engine.list_inventory(), "mode": engine.mode})


@app.route("/api/inventory/<blood_group>", methods=["PUT"])
@roles_required("admin")
def api_update_inventory(blood_group: str):
    bg = validate_blood_group(blood_group)
    body = _json_body()
    units = parse_positive_int(body.get("units_available"), "units_available", minimum=0, maximum=5000)
    threshold = parse_positive_int(body.get("min_threshold", 8), "min_threshold", minimum=1, maximum=1000)
    center = validate_text(body.get("storage_center", "Central BloodBridge Hub"), "storage_center", 2, 120)

    updated = engine.upsert_inventory(
        blood_group=bg,
        units_available=units,
        min_threshold=threshold,
        storage_center=center,
        updated_by=g.user["full_name"],
    )
    return jsonify({"message": f"{bg} inventory updated.", "item": updated})


@app.route("/api/compatibility/<blood_group>", methods=["GET"])
def api_compatibility(blood_group: str):
    bg = validate_blood_group(blood_group)
    compatible_groups = BLOOD_COMPATIBILITY[bg]
    inv_map = {item["blood_group"]: item for item in engine.list_inventory()}
    options = [
        {
            "blood_group": donor_bg,
            "exact_match": donor_bg == bg,
            "units_available": int(inv_map.get(donor_bg, {}).get("units_available", 0)),
            "status": inv_map.get(donor_bg, {}).get("status", "Unknown"),
            "storage_center": inv_map.get(donor_bg, {}).get("storage_center", "Central BloodBridge Hub"),
        }
        for donor_bg in compatible_groups
    ]
    return jsonify({"recipient_blood_group": bg, "compatible_options": options})


@app.route("/api/requests", methods=["GET"])
@login_required
def api_list_requests():
    items = engine.list_requests()
    if g.user["role"] == "recipient":
        items = [r for r in items if r.get("recipient_id") == g.user["user_id"]]
    return jsonify({"requests": items})


@app.route("/api/requests", methods=["POST"])
@roles_required("recipient", "admin")
def api_create_request():
    body = _json_body()
    bg = validate_blood_group(body.get("blood_group"))
    units = parse_positive_int(body.get("units_requested"), "units_requested", minimum=1, maximum=50)
    urgency = str(body.get("urgency") or "Normal").strip().title()
    if urgency not in URGENCY_LEVELS:
        raise ValidationError(f"Urgency must be one of: {', '.join(URGENCY_LEVELS)}.")
    hospital_name = validate_text(body.get("hospital_name"), "Hospital / Clinic name", 2, 120)
    notes = str(body.get("notes") or "").strip()[:400]

    req_item, notif = engine.create_request(
        {
            "recipient_id": g.user["user_id"],
            "recipient_name": g.user["full_name"],
            "hospital_name": hospital_name,
            "blood_group": bg,
            "units_requested": units,
            "urgency": urgency,
            "notes": notes,
        }
    )
    return jsonify({"message": "Blood request submitted.", "request": req_item, "notification": notif}), 201


@app.route("/api/requests/<request_id>", methods=["PATCH"])
@login_required
def api_update_request(request_id: str):
    body = _json_body()
    action = str(body.get("action") or "").strip().lower()
    req_item = engine.get_request_by_id(request_id)
    if not req_item:
        raise ValidationError("Blood request not found.")

    role = g.user["role"]
    if action in ("approve", "reject", "fulfill"):
        if role != "admin":
            return jsonify({"error": "Only administrators can approve, fulfill, or reject blood requests."}), 403
    elif action == "cancel":
        if role == "recipient" and req_item.get("recipient_id") != g.user["user_id"]:
            return jsonify({"error": "You can only cancel your own blood requests."}), 403
        if role == "donor":
            return jsonify({"error": "Donors cannot modify blood requests."}), 403
    else:
        raise ValidationError("Invalid action. Use approve, fulfill, reject, or cancel.")

    updated, notif = engine.transition_request_status(request_id, action, g.user["full_name"])
    return jsonify({"message": f"Request {request_id} marked {updated['status']}.", "request": updated, "notification": notif})


@app.route("/api/requests/<request_id>", methods=["DELETE"])
@roles_required("admin", "recipient")
def api_delete_request(request_id: str):
    req_item = engine.get_request_by_id(request_id)
    if not req_item:
        raise ValidationError("Blood request not found.")
    if g.user["role"] == "recipient" and req_item.get("recipient_id") != g.user["user_id"]:
        return jsonify({"error": "You can only delete your own blood requests."}), 403
    engine.delete_request(request_id)
    return jsonify({"message": f"Request {request_id} deleted."})


@app.route("/api/donors", methods=["GET"])
@login_required
def api_list_donors():
    donors = []
    for u in engine.list_users():
        if u.get("role") == "donor":
            d = sanitize_user(u)
            eligible_now, eligibility_label = compute_donor_eligibility(d.get("last_donation_date", ""))
            d["eligible_now"] = eligible_now
            d["eligibility_label"] = eligibility_label
            donors.append(d)
    bg_filter = request.args.get("blood_group", "").strip().upper()
    if bg_filter:
        validate_blood_group(bg_filter)
        donors = [d for d in donors if d.get("blood_group") == bg_filter]
    return jsonify({"donors": donors})


@app.route("/api/donors/availability", methods=["PATCH"])
@roles_required("donor")
def api_toggle_donor_availability():
    body = _json_body()
    if "is_available" not in body or not isinstance(body["is_available"], bool):
        raise ValidationError("is_available must be a boolean.")
    updated = engine.update_donor_availability(g.user["user_id"], body["is_available"])
    return jsonify({"message": "Donor availability updated.", "donor": sanitize_user(updated)})


@app.route("/api/donations", methods=["GET"])
@login_required
def api_list_donations():
    donations = engine.list_donations()
    if g.user["role"] == "donor":
        donations = [d for d in donations if d.get("donor_id") == g.user["user_id"]]
    elif g.user["role"] == "recipient":
        return jsonify({"error": "Recipients cannot view private donor schedules."}), 403
    return jsonify({"donations": donations})


@app.route("/api/donations", methods=["POST"])
@roles_required("donor")
def api_create_donation():
    body = _json_body()
    bg = validate_blood_group(body.get("blood_group") or g.user.get("blood_group"))
    units = parse_positive_int(body.get("units", 1), "units", minimum=1, maximum=2)
    scheduled_date = validate_future_or_today_date(body.get("scheduled_date"))
    center_name = validate_text(body.get("center_name", "Central BloodBridge Hub"), "Donation center", 2, 120)
    notes = str(body.get("notes") or "").strip()[:300]

    donation, notif = engine.create_donation(
        {
            "donor_id": g.user["user_id"],
            "donor_name": g.user["full_name"],
            "blood_group": bg,
            "units": units,
            "scheduled_date": scheduled_date,
            "center_name": center_name,
            "notes": notes,
        }
    )
    return jsonify({"message": "Donation appointment scheduled.", "donation": donation, "notification": notif}), 201


@app.route("/api/donations/<donation_id>", methods=["PATCH"])
@roles_required("donor", "admin")
def api_update_donation(donation_id: str):
    body = _json_body()
    action = str(body.get("action") or "").strip().lower()
    existing = engine.get_donation_by_id(donation_id)
    if not existing:
        raise ValidationError("Donation appointment not found.")

    if action == "complete":
        if g.user["role"] != "admin":
            return jsonify({"error": "Only administrators can verify and complete a donation."}), 403
    elif action == "cancel":
        if g.user["role"] == "donor" and existing.get("donor_id") != g.user["user_id"]:
            return jsonify({"error": "You can only cancel your own donation appointments."}), 403
    else:
        raise ValidationError("Invalid donation action. Use complete or cancel.")

    updated, notif = engine.transition_donation_status(donation_id, action, g.user["full_name"])
    return jsonify({"message": f"Donation {donation_id} marked {updated['status']}.", "donation": updated, "notification": notif})


@app.route("/api/notifications", methods=["GET"])
@login_required
def api_list_notifications():
    return jsonify({"notifications": engine.list_notifications(), "mode": engine.mode})


@app.route("/api/notifications/broadcast", methods=["POST"])
@roles_required("admin")
def api_broadcast_notification():
    body = _json_body()
    bg_raw = str(body.get("blood_group") or "ALL").strip().upper()
    blood_group = "ALL" if bg_raw == "ALL" else validate_blood_group(bg_raw)
    subject = validate_text(body.get("subject"), "Alert subject", 4, 100)
    message = validate_text(body.get("message"), "Alert message", 10, 600)

    notif = engine.publish_notification(
        event_type="ADMIN_EMERGENCY_BROADCAST",
        subject=f"[BloodBridge] {subject}",
        message=message,
        blood_group=blood_group,
    )
    return jsonify({"message": "Emergency broadcast dispatched.", "notification": notif}), 201


if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    debug_flag = os.environ.get("FLASK_DEBUG", "false").lower() == "true"
    app.run(host=host, port=port, debug=debug_flag)
