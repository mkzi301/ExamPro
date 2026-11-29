import re
from datetime import datetime, timezone

import pytest

from app import create_app
from app.extensions import db
from app.models import ActivityLog, Course, Semester, Subject, SystemSetting, User


@pytest.fixture
def app_ctx():
    app = create_app("testing")
    with app.app_context():
        db.create_all()

        course = Course(name="Master of Computer Applications", code="MCA")
        db.session.add(course)
        db.session.flush()

        sem = Semester(course_id=course.id, number=1, name="Semester 1")
        db.session.add(sem)

        admin = User(full_name="Admin User", email="admin@test.local", role="admin", status="active")
        admin.set_password("Admin@123")

        teacher = User(full_name="Teacher User", email="teacher@test.local", role="teacher", status="active")
        teacher.set_password("Teacher@123")

        student = User(
            full_name="Active Student",
            email="student@test.local",
            role="student",
            status="active",
            course_id=course.id,
            semester_id=sem.id,
        )
        student.set_password("Student@123")

        db.session.add_all([admin, teacher, student])
        db.session.add(SystemSetting(key="session_timeout_minutes", value="30"))
        db.session.add(SystemSetting(key="default_exam_instructions", value="Read carefully."))
        db.session.commit()

        yield app, app.test_client(), course.id, sem.id

        db.session.remove()
        db.drop_all()


def login_as(client, email, password):
    return client.post(
        "/auth/login",
        data={"email": email, "password": password},
        follow_redirects=True,
    )


def test_student_registration_validation_and_approval_flow(app_ctx):
    _app, client, course_id, sem_id = app_ctx

    # Weak password rejected
    res = client.post(
        "/auth/register",
        data={
            "full_name": "New Student",
            "email": "new@test.local",
            "course_id": course_id,
            "semester_id": sem_id,
            "password": "weak",
            "confirm_password": "weak",
        },
        follow_redirects=True,
    )
    assert b"at least 8 characters" in res.data
    assert User.query.filter_by(email="new@test.local").first() is None

    # Valid registration creates pending student
    res = client.post(
        "/auth/register",
        data={
            "full_name": "New Student",
            "email": "new@test.local",
            "enrollment_no": "MCA002",
            "course_id": course_id,
            "semester_id": sem_id,
            "password": "Strong@123",
            "confirm_password": "Strong@123",
        },
        follow_redirects=True,
    )
    assert b"pending admin approval" in res.data
    new_user = User.query.filter_by(email="new@test.local").first()
    assert new_user is not None
    assert new_user.status == "pending"

    # Pending student cannot login
    res = login_as(client, "new@test.local", "Strong@123")
    assert b"pending admin approval" in res.data

    # Admin approves student
    login_as(client, "admin@test.local", "Admin@123")
    res = client.post(f"/admin/approvals/{new_user.id}/approve", follow_redirects=True)
    assert b"Approved student" in res.data
    client.post("/auth/logout", follow_redirects=True)

    # Now student can login
    res = login_as(client, "new@test.local", "Strong@123")
    assert b"Student Dashboard" in res.data


def test_role_based_access_control(app_ctx):
    _app, client, _cid, _sid = app_ctx

    # Unauthenticated redirected to login
    res = client.get("/admin/dashboard")
    assert res.status_code == 302
    assert "/auth/login" in res.headers["Location"]

    # Student cannot access admin or teacher
    login_as(client, "student@test.local", "Student@123")
    assert client.get("/admin/dashboard").status_code == 403
    assert client.get("/teacher/dashboard").status_code == 403
    assert client.get("/student/dashboard").status_code == 200
    client.post("/auth/logout")

    # Teacher cannot access admin or student
    login_as(client, "teacher@test.local", "Teacher@123")
    assert client.get("/admin/dashboard").status_code == 403
    assert client.get("/student/dashboard").status_code == 403
    assert client.get("/teacher/dashboard").status_code == 200


def test_blocked_account_cannot_login_or_stay_logged_in(app_ctx):
    _app, client, _cid, _sid = app_ctx
    student = User.query.filter_by(email="student@test.local").first()

    login_as(client, "student@test.local", "Student@123")
    # Admin blocks student in DB
    student.status = "blocked"
    db.session.commit()

    # Existing session is immediately rejected on protected route and redirected to Sign In
    res = client.get("/student/dashboard", follow_redirects=True)
    assert b"Sign In" in res.data
    assert b"Student Dashboard" not in res.data

    # Fresh login is rejected
    res = login_as(client, "student@test.local", "Student@123")
    assert b"blocked" in res.data


def test_session_inactivity_timeout(app_ctx):
    _app, client, _cid, _sid = app_ctx
    login_as(client, "student@test.local", "Student@123")

    with client.session_transaction() as sess:
        sess["last_activity_ts"] = datetime.now(timezone.utc).timestamp() - (31 * 60)

    res = client.get("/student/dashboard", follow_redirects=True)
    assert b"expired due to inactivity" in res.data


def test_password_reset_flow(app_ctx):
    _app, client, _cid, _sid = app_ctx
    res = client.post(
        "/auth/forgot-password",
        data={"email": "student@test.local"},
        follow_redirects=True,
    )
    match = re.search(r"/auth/reset-password/([A-Za-z0-9_-]+)", res.data.decode("utf-8"))
    assert match is not None
    token = match.group(1)

    res = client.post(
        f"/auth/reset-password/{token}",
        data={"password": "NewPass@123", "confirm_password": "NewPass@123"},
        follow_redirects=True,
    )
    assert b"password has been reset" in res.data

    res = login_as(client, "student@test.local", "NewPass@123")
    assert b"Student Dashboard" in res.data


def test_admin_operations_users_academics_settings_logs(app_ctx):
    _app, client, course_id, sem_id = app_ctx
    login_as(client, "admin@test.local", "Admin@123")

    # Create teacher
    res = client.post(
        "/admin/users/create",
        data={
            "full_name": "Dr. Meera",
            "email": "meera@test.local",
            "role": "teacher",
            "password": "Teach@1234",
        },
        follow_redirects=True,
    )
    assert b"Teacher account created" in res.data
    meera = User.query.filter_by(email="meera@test.local").first()
    assert meera is not None

    # Create subject
    res = client.post(
        "/admin/subjects/create",
        data={
            "code": "MCA105",
            "name": "Operating Systems",
            "course_id": course_id,
            "semester_id": sem_id,
            "teacher_id": meera.id,
        },
        follow_redirects=True,
    )
    assert b"Subject added" in res.data
    assert Subject.query.filter_by(code="MCA105").first() is not None

    # Update settings
    res = client.post(
        "/admin/settings",
        data={"session_timeout_minutes": "45", "default_exam_instructions": "No phones allowed."},
        follow_redirects=True,
    )
    assert b"System settings saved" in res.data
    assert SystemSetting.query.filter_by(key="session_timeout_minutes").first().value == "45"

    # Activity logs populated
    res = client.get("/admin/logs")
    assert res.status_code == 200
    assert ActivityLog.query.count() > 0

