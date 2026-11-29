import pytest
from app import create_app
from app.extensions import db
from app.models import Course, Question, Semester, Subject, Test, User


@pytest.fixture
def client():
    app = create_app("testing")
    with app.app_context():
        db.create_all()
        yield app.test_client()
        db.session.remove()
        db.drop_all()


def test_home_page_loads(client):
    res = client.get("/")
    assert res.status_code == 200
    assert b"ExamPro" in res.data


def test_404_page_does_not_leak_stack_trace(client):
    res = client.get("/nonexistent-route")
    assert res.status_code == 404
    assert b"Page Not Found" in res.data


def test_user_password_hashing_and_active_status(client):
    user = User(full_name="Test Student", email="s@test.local", role="student", status="pending")
    user.set_password("Secret@123")
    db.session.add(user)
    db.session.commit()

    assert user.password_hash != "Secret@123"
    assert user.check_password("Secret@123") is True
    assert user.is_active is False

    user.status = "active"
    assert user.is_active is True

