import os
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user

from app.extensions import db
from app.models import Course, Semester, User, utc_now
from app.utils import (
    dashboard_url_for_role,
    hash_token,
    is_valid_email,
    log_activity,
    validate_password_strength,
)

auth_bp = Blueprint("auth", __name__, url_prefix="/auth")


def _is_safe_redirect(target: str | None) -> bool:
    if not target:
        return False
    parsed = urlparse(target)
    return parsed.scheme == "" and parsed.netloc == "" and target.startswith("/")


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(dashboard_url_for_role(current_user.role))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not is_valid_email(email) or not password:
            flash("Please enter a valid email and password.", "danger")
            return render_template("auth/login.html", email=email)

        user = User.query.filter_by(email=email).first()
        if not user or not user.check_password(password):
            flash("Invalid email or password.", "danger")
            return render_template("auth/login.html", email=email)

        if user.status == "pending":
            flash("Your student registration is pending admin approval.", "warning")
            return render_template("auth/login.html", email=email)

        if user.status == "blocked":
            flash("Your account has been blocked. Please contact the administrator.", "danger")
            return render_template("auth/login.html", email=email)

        login_user(user)
        session["last_activity_ts"] = datetime.now(timezone.utc).timestamp()
        log_activity("LOGIN", f"User {user.email} signed in.", user_id=user.id)

        next_url = request.args.get("next")
        if _is_safe_redirect(next_url):
            return redirect(next_url)
        return redirect(dashboard_url_for_role(user.role))

    return render_template("auth/login.html")


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(dashboard_url_for_role(current_user.role))

    courses = Course.query.order_by(Course.name).all()
    semesters = Semester.query.order_by(Semester.course_id, Semester.number).all()

    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        enrollment_no = request.form.get("enrollment_no", "").strip()
        course_id = request.form.get("course_id", type=int)
        semester_id = request.form.get("semester_id", type=int)
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        form_data = {
            "full_name": full_name,
            "email": email,
            "enrollment_no": enrollment_no,
            "course_id": course_id,
            "semester_id": semester_id,
        }

        if len(full_name) < 2:
            flash("Full name must be at least 2 characters.", "danger")
            return render_template("auth/register.html", courses=courses, semesters=semesters, form_data=form_data)

        if not is_valid_email(email):
            flash("Please enter a valid email address.", "danger")
            return render_template("auth/register.html", courses=courses, semesters=semesters, form_data=form_data)

        if User.query.filter_by(email=email).first():
            flash("An account with this email already exists.", "danger")
            return render_template("auth/register.html", courses=courses, semesters=semesters, form_data=form_data)

        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return render_template("auth/register.html", courses=courses, semesters=semesters, form_data=form_data)

        strong, msg = validate_password_strength(password)
        if not strong:
            flash(msg, "danger")
            return render_template("auth/register.html", courses=courses, semesters=semesters, form_data=form_data)

        semester = db.session.get(Semester, semester_id) if semester_id else None
        if not course_id or not semester or semester.course_id != course_id:
            flash("Please select a valid course and semester.", "danger")
            return render_template("auth/register.html", courses=courses, semesters=semesters, form_data=form_data)

        student = User(
            full_name=full_name,
            email=email,
            role="student",
            status="pending",
            enrollment_no=enrollment_no or None,
            course_id=course_id,
            semester_id=semester_id,
        )
        student.set_password(password)
        db.session.add(student)
        db.session.commit()

        log_activity("STUDENT_REGISTERED", f"Student {email} registered (pending approval).", user_id=student.id)
        flash("Registration successful! Your account is pending admin approval before you can sign in.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/register.html", courses=courses, semesters=semesters, form_data={})


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    email = current_user.email
    uid = current_user.id
    logout_user()
    session.clear()
    log_activity("LOGOUT", f"User {email} signed out.", user_id=uid)
    flash("You have been signed out.", "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if current_user.is_authenticated:
        return redirect(dashboard_url_for_role(current_user.role))

    demo_reset_link = None
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        if not is_valid_email(email):
            flash("Please enter a valid email address.", "danger")
            return render_template("auth/forgot_password.html")

        user = User.query.filter_by(email=email).first()
        if user and user.status == "active":
            raw_token = secrets.token_urlsafe(32)
            user.reset_token_hash = hash_token(raw_token)
            user.reset_token_expires_at = utc_now() + timedelta(minutes=30)
            db.session.commit()
            log_activity("PASSWORD_RESET_REQUESTED", f"Reset requested for {email}.", user_id=user.id)

            reset_url = url_for("auth.reset_password", token=raw_token, _external=True)
            is_local_dev = current_app.debug or current_app.testing or os.getenv("FLASK_ENV", "development") != "production"
            if is_local_dev:
                demo_reset_link = reset_url
                print(f"[ExamPro Local Password Reset] {email} -> {reset_url}")

        flash("If an active account matches that email, a password reset link has been generated.", "info")

    return render_template("auth/forgot_password.html", demo_reset_link=demo_reset_link)


@auth_bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    if current_user.is_authenticated:
        return redirect(dashboard_url_for_role(current_user.role))

    token_hash = hash_token(token)
    user = User.query.filter_by(reset_token_hash=token_hash).first()

    if not user or not user.reset_token_expires_at or user.reset_token_expires_at < utc_now():
        flash("This password reset link is invalid or has expired.", "danger")
        return redirect(url_for("auth.forgot_password"))

    if request.method == "POST":
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return render_template("auth/reset_password.html", token=token)

        strong, msg = validate_password_strength(password)
        if not strong:
            flash(msg, "danger")
            return render_template("auth/reset_password.html", token=token)

        user.set_password(password)
        user.reset_token_hash = None
        user.reset_token_expires_at = None
        db.session.commit()

        log_activity("PASSWORD_RESET", f"Password reset completed for {user.email}.", user_id=user.id)
        flash("Your password has been reset. Please sign in.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/reset_password.html", token=token)

