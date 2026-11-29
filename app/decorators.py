from functools import wraps
from flask import abort, flash, redirect, session, url_for
from flask_login import current_user, logout_user


def role_required(*roles):
    """Ensure the user is authenticated, active, and has one of the allowed roles."""

    def decorator(view_func):
        @wraps(view_func)
        def wrapped(*args, **kwargs):
            if not current_user.is_authenticated:
                return redirect(url_for("auth.login"))

            if current_user.status != "active":
                status_label = current_user.status
                logout_user()
                session.clear()
                flash(f"Your account is currently {status_label}. Please contact the administrator.", "danger")
                return redirect(url_for("auth.login"))

            if current_user.role not in roles:
                abort(403)

            return view_func(*args, **kwargs)

        return wrapped

    return decorator

