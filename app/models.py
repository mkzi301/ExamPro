from datetime import datetime, timezone
from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from app.extensions import db


def utc_now():
    """Return current UTC datetime (naive UTC for consistent SQLite/MySQL storage)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, index=True)  # admin, teacher, student
    status = db.Column(db.String(20), nullable=False, default="active")  # pending, active, blocked
    enrollment_no = db.Column(db.String(50), nullable=True)

    course_id = db.Column(db.Integer, db.ForeignKey("courses.id"), nullable=True)
    semester_id = db.Column(db.Integer, db.ForeignKey("semesters.id"), nullable=True)

    reset_token_hash = db.Column(db.String(255), nullable=True)
    reset_token_expires_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    course = db.relationship("Course", back_populates="students")
    semester = db.relationship("Semester", back_populates="students")
    taught_subjects = db.relationship("Subject", back_populates="teacher", foreign_keys="Subject.teacher_id")
    attempts = db.relationship("ExamAttempt", back_populates="student", cascade="all, delete-orphan")
    results = db.relationship("Result", back_populates="student", cascade="all, delete-orphan")

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    @property
    def is_active(self) -> bool:
        return self.status == "active"

    def __repr__(self) -> str:
        return f"<User {self.email} ({self.role})>"


class Course(db.Model):
    __tablename__ = "courses"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    code = db.Column(db.String(30), unique=True, nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    semesters = db.relationship("Semester", back_populates="course", cascade="all, delete-orphan")
    subjects = db.relationship("Subject", back_populates="course", cascade="all, delete-orphan")
    students = db.relationship("User", back_populates="course")


class Semester(db.Model):
    __tablename__ = "semesters"
    __table_args__ = (
        db.UniqueConstraint("course_id", "number", name="uq_semester_course_number"),
    )

    id = db.Column(db.Integer, primary_key=True)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.id"), nullable=False, index=True)
    number = db.Column(db.Integer, nullable=False)
    name = db.Column(db.String(60), nullable=False)

    course = db.relationship("Course", back_populates="semesters")
    subjects = db.relationship("Subject", back_populates="semester", cascade="all, delete-orphan")
    students = db.relationship("User", back_populates="semester")


class Subject(db.Model):
    __tablename__ = "subjects"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    code = db.Column(db.String(30), unique=True, nullable=False, index=True)
    course_id = db.Column(db.Integer, db.ForeignKey("courses.id"), nullable=False, index=True)
    semester_id = db.Column(db.Integer, db.ForeignKey("semesters.id"), nullable=False, index=True)
    teacher_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    course = db.relationship("Course", back_populates="subjects")
    semester = db.relationship("Semester", back_populates="subjects")
    teacher = db.relationship("User", back_populates="taught_subjects", foreign_keys=[teacher_id])
    questions = db.relationship("Question", back_populates="subject", cascade="all, delete-orphan")
    tests = db.relationship("Test", back_populates="subject", cascade="all, delete-orphan")


class Question(db.Model):
    __tablename__ = "questions"

    id = db.Column(db.Integer, primary_key=True)
    subject_id = db.Column(db.Integer, db.ForeignKey("subjects.id"), nullable=False, index=True)
    created_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    question_text = db.Column(db.Text, nullable=False)
    option_a = db.Column(db.String(500), nullable=False)
    option_b = db.Column(db.String(500), nullable=False)
    option_c = db.Column(db.String(500), nullable=False)
    option_d = db.Column(db.String(500), nullable=False)
    correct_option = db.Column(db.String(1), nullable=False)  # A, B, C, D
    marks = db.Column(db.Float, nullable=False, default=1.0)
    difficulty = db.Column(db.String(20), nullable=False, default="medium", index=True)  # easy, medium, hard
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    subject = db.relationship("Subject", back_populates="questions")
    author = db.relationship("User", foreign_keys=[created_by])


class Test(db.Model):
    __tablename__ = "tests"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    subject_id = db.Column(db.Integer, db.ForeignKey("subjects.id"), nullable=False, index=True)
    created_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    duration_minutes = db.Column(db.Integer, nullable=False)
    total_marks = db.Column(db.Float, nullable=False, default=0.0)
    negative_marking_enabled = db.Column(db.Boolean, nullable=False, default=False)
    negative_marks_per_wrong = db.Column(db.Float, nullable=False, default=0.0)
    start_time = db.Column(db.DateTime, nullable=False, index=True)
    end_time = db.Column(db.DateTime, nullable=False, index=True)
    instructions = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(20), nullable=False, default="draft", index=True)  # draft, published, closed
    results_published = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    subject = db.relationship("Subject", back_populates="tests")
    creator = db.relationship("User", foreign_keys=[created_by])
    test_questions = db.relationship(
        "TestQuestion", back_populates="test", cascade="all, delete-orphan", order_by="TestQuestion.order_index"
    )
    attempts = db.relationship("ExamAttempt", back_populates="test", cascade="all, delete-orphan")
    results = db.relationship("Result", back_populates="test", cascade="all, delete-orphan")


class TestQuestion(db.Model):
    """Snapshot of a question attached to a test so edits to Question Bank never alter conducted tests."""

    __tablename__ = "test_questions"

    id = db.Column(db.Integer, primary_key=True)
    test_id = db.Column(db.Integer, db.ForeignKey("tests.id"), nullable=False, index=True)
    question_id = db.Column(db.Integer, db.ForeignKey("questions.id", ondelete="SET NULL"), nullable=True)
    order_index = db.Column(db.Integer, nullable=False, default=1)

    question_text_snapshot = db.Column(db.Text, nullable=False)
    option_a_snapshot = db.Column(db.String(500), nullable=False)
    option_b_snapshot = db.Column(db.String(500), nullable=False)
    option_c_snapshot = db.Column(db.String(500), nullable=False)
    option_d_snapshot = db.Column(db.String(500), nullable=False)
    correct_option_snapshot = db.Column(db.String(1), nullable=False)
    marks_snapshot = db.Column(db.Float, nullable=False, default=1.0)

    test = db.relationship("Test", back_populates="test_questions")
    source_question = db.relationship("Question", foreign_keys=[question_id])


class ExamAttempt(db.Model):
    __tablename__ = "exam_attempts"
    __table_args__ = (
        db.UniqueConstraint("test_id", "student_id", name="uq_attempt_test_student"),
    )

    id = db.Column(db.Integer, primary_key=True)
    test_id = db.Column(db.Integer, db.ForeignKey("tests.id"), nullable=False, index=True)
    student_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    started_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    expires_at = db.Column(db.DateTime, nullable=False)
    submitted_at = db.Column(db.DateTime, nullable=True)
    status = db.Column(db.String(20), nullable=False, default="in_progress", index=True)  # in_progress, submitted, timed_out
    question_order_json = db.Column(db.Text, nullable=False, default="[]")
    option_orders_json = db.Column(db.Text, nullable=False, default="{}")
    tab_switch_count = db.Column(db.Integer, nullable=False, default=0)

    test = db.relationship("Test", back_populates="attempts")
    student = db.relationship("User", back_populates="attempts")
    answers = db.relationship("StudentAnswer", back_populates="attempt", cascade="all, delete-orphan")
    result = db.relationship("Result", back_populates="attempt", uselist=False, cascade="all, delete-orphan")


class StudentAnswer(db.Model):
    __tablename__ = "student_answers"
    __table_args__ = (
        db.UniqueConstraint("attempt_id", "test_question_id", name="uq_answer_attempt_question"),
    )

    id = db.Column(db.Integer, primary_key=True)
    attempt_id = db.Column(db.Integer, db.ForeignKey("exam_attempts.id"), nullable=False, index=True)
    test_question_id = db.Column(db.Integer, db.ForeignKey("test_questions.id"), nullable=False, index=True)
    selected_option = db.Column(db.String(1), nullable=True)  # A, B, C, D or None
    is_marked_for_review = db.Column(db.Boolean, nullable=False, default=False)
    saved_at = db.Column(db.DateTime, default=utc_now, onupdate=utc_now, nullable=False)

    attempt = db.relationship("ExamAttempt", back_populates="answers")
    test_question = db.relationship("TestQuestion")


class Result(db.Model):
    __tablename__ = "results"

    id = db.Column(db.Integer, primary_key=True)
    attempt_id = db.Column(db.Integer, db.ForeignKey("exam_attempts.id"), unique=True, nullable=False, index=True)
    test_id = db.Column(db.Integer, db.ForeignKey("tests.id"), nullable=False, index=True)
    student_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)

    total_questions = db.Column(db.Integer, nullable=False)
    attempted_count = db.Column(db.Integer, nullable=False)
    correct_count = db.Column(db.Integer, nullable=False)
    incorrect_count = db.Column(db.Integer, nullable=False)
    unattempted_count = db.Column(db.Integer, nullable=False)

    raw_score = db.Column(db.Float, nullable=False)
    negative_deduction = db.Column(db.Float, nullable=False, default=0.0)
    final_score = db.Column(db.Float, nullable=False)
    total_marks = db.Column(db.Float, nullable=False)
    percentage = db.Column(db.Float, nullable=False)
    is_published = db.Column(db.Boolean, nullable=False, default=False, index=True)
    graded_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    attempt = db.relationship("ExamAttempt", back_populates="result")
    test = db.relationship("Test", back_populates="results")
    student = db.relationship("User", back_populates="results")


class SystemSetting(db.Model):
    __tablename__ = "system_settings"

    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(80), unique=True, nullable=False, index=True)
    value = db.Column(db.Text, nullable=False)
    updated_at = db.Column(db.DateTime, default=utc_now, onupdate=utc_now, nullable=False)


class ActivityLog(db.Model):
    __tablename__ = "activity_logs"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    action = db.Column(db.String(100), nullable=False)
    details = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False, index=True)

    user = db.relationship("User")

