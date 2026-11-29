import hashlib
import re
from email_validator import EmailNotValidError, validate_email
from flask import url_for
from flask_login import current_user

from app.extensions import db
from app.models import ActivityLog


def is_valid_email(email: str) -> bool:
    """Validate email syntax (allowing .local domains for local demo)."""
    if not email or len(email) > 150:
        return False
    email = email.strip().lower()
    if email.endswith(".local"):
        return bool(re.match(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.local$", email))
    try:
        validate_email(email, check_deliverability=False)
        return True
    except EmailNotValidError:
        return False


def validate_password_strength(password: str) -> tuple[bool, str]:
    """Enforce password policy: >=8 chars, upper, lower, digit, special char."""
    if not password or len(password) < 8:
        return False, "Password must be at least 8 characters long."
    if not re.search(r"[A-Z]", password):
        return False, "Password must contain at least one uppercase letter."
    if not re.search(r"[a-z]", password):
        return False, "Password must contain at least one lowercase letter."
    if not re.search(r"\d", password):
        return False, "Password must contain at least one digit."
    if not re.search(r"[^A-Za-z0-9]", password):
        return False, "Password must contain at least one special character."
    return True, ""


def hash_token(token: str) -> str:
    """Return SHA-256 hex digest of a reset token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def log_activity(action: str, details: str | None = None, user_id: int | None = None) -> None:
    """Record an audit entry in activity_logs."""
    uid = user_id
    if uid is None and current_user and current_user.is_authenticated:
        uid = current_user.id
    entry = ActivityLog(user_id=uid, action=action, details=details)
    db.session.add(entry)
    db.session.commit()


def dashboard_url_for_role(role: str) -> str:
    """Return the landing dashboard URL for a given user role."""
    if role == "admin":
        return url_for("admin.dashboard")
    if role == "teacher":
        return url_for("teacher.dashboard")
    return url_for("student.dashboard")

