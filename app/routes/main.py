from flask import Blueprint, render_template
from app.extensions import db
from app.models import Course, Question, Subject, Test, User

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    """Portal home page showing system readiness and role overview."""
    stats = {
        "courses": db.session.query(Course).count(),
        "subjects": db.session.query(Subject).count(),
        "questions": db.session.query(Question).filter_by(is_active=True).count(),
        "tests": db.session.query(Test).count(),
        "users": db.session.query(User).count(),
    }
    return render_template("index.html", stats=stats)

