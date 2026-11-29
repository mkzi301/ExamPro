import os
from datetime import datetime, timezone
from flask import Flask, flash, redirect, render_template, session, url_for
from flask_login import current_user, logout_user
from werkzeug.middleware.proxy_fix import ProxyFix

from config import config_by_name
from app.extensions import csrf, db, login_manager
from app.models import SystemSetting, User


def create_app(config_name=None):
    """Application factory for ExamPro."""
    if config_name is None:
        if os.getenv("VERCEL") == "1" and not os.getenv("FLASK_ENV"):
            config_name = "production"
        else:
            config_name = os.getenv("FLASK_ENV", "development")

    static_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "public", "static"))
    app = Flask(__name__, static_folder=static_dir, static_url_path="/static")
    cfg_cls = config_by_name.get(config_name, config_by_name["development"])
    cfg = cfg_cls() if config_name == "production" else cfg_cls
    app.config.from_object(cfg)

    # Respect HTTPS proxy headers on Vercel
    app.wsgi_app = ProxyFix(app.wsgi_app, x_proto=1, x_host=1)

    # Ensure instance folder exists only when using local SQLite
    if app.config.get("SQLALCHEMY_DATABASE_URI", "").startswith("sqlite:///"):
        os.makedirs(app.instance_path, exist_ok=True)

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id))

    @app.before_request
    def enforce_session_inactivity_timeout():
        if not current_user.is_authenticated:
            return None

        if current_user.status != "active":
            status_label = current_user.status
            logout_user()
            session.clear()
            flash(f"Your account is currently {status_label}. Please contact the administrator.", "danger")
            return redirect(url_for("auth.login"))

        timeout_minutes = app.config.get("DEFAULT_SESSION_TIMEOUT_MINUTES", 30)
        try:
            setting = db.session.query(SystemSetting).filter_by(key="session_timeout_minutes").first()
            if setting and setting.value.isdigit():
                timeout_minutes = max(1, int(setting.value))
        except Exception:
            pass

        now_ts = datetime.now(timezone.utc).timestamp()
        last_seen = session.get("last_activity_ts")
        if last_seen is not None and (now_ts - last_seen) > (timeout_minutes * 60):
            logout_user()
            session.clear()
            flash("Your session expired due to inactivity. Please sign in again.", "warning")
            return redirect(url_for("auth.login"))

        session["last_activity_ts"] = now_ts
        return None

    # Register blueprints
    from app.routes.admin import admin_bp
    from app.routes.auth import auth_bp
    from app.routes.main import main_bp
    from app.routes.reports import reports_bp
    from app.routes.student import student_bp
    from app.routes.teacher import teacher_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(teacher_bp)
    app.register_blueprint(student_bp)
    app.register_blueprint(reports_bp)

    # Register friendly error pages (no stack traces exposed)
    @app.errorhandler(403)
    def forbidden(_err):
        return render_template("errors/error.html", code=403, title="Access Denied", message="You do not have permission to view this page."), 403

    @app.errorhandler(404)
    def not_found(_err):
        return render_template("errors/error.html", code=404, title="Page Not Found", message="The requested page could not be found."), 404

    @app.errorhandler(500)
    def server_error(_err):
        return render_template("errors/error.html", code=500, title="Server Error", message="An unexpected error occurred. Please try again."), 500

    return app

