import io
from datetime import datetime, timedelta

import pytest

from app import create_app
from app.extensions import db
from app.models import Course, Question, Semester, Subject, SystemSetting, Test, TestQuestion, User


@pytest.fixture
def teacher_ctx():
    app = create_app("testing")
    with app.app_context():
        db.create_all()

        course = Course(name="MCA", code="MCA")
        db.session.add(course)
        db.session.flush()
        sem = Semester(course_id=course.id, number=1, name="Semester 1")
        db.session.add(sem)

        t1 = User(full_name="Teacher One", email="t1@test.local", role="teacher", status="active")
        t1.set_password("Teach@123")
        t2 = User(full_name="Teacher Two", email="t2@test.local", role="teacher", status="active")
        t2.set_password("Teach@123")
        db.session.add_all([t1, t2])
        db.session.flush()

        s1 = Subject(name="Python", code="MCA101", course_id=course.id, semester_id=sem.id, teacher_id=t1.id)
        s2 = Subject(name="Java", code="MCA102", course_id=course.id, semester_id=sem.id, teacher_id=t2.id)
        db.session.add_all([s1, s2])
        db.session.add(SystemSetting(key="default_exam_instructions", value="Follow exam rules."))
        db.session.commit()

        client = app.test_client()
        client.post("/auth/login", data={"email": "t1@test.local", "password": "Teach@123"})
        yield app, client, t1.id, t2.id, s1.id, s2.id

        db.session.remove()
        db.drop_all()


def test_question_crud_and_permissions(teacher_ctx):
    _app, client, _t1, t2_id, s1_id, s2_id = teacher_ctx

    # Cannot add question to unassigned subject s2
    res = client.post(
        "/teacher/questions/add",
        data={
            "subject_id": s2_id,
            "question_text": "Unauthorized",
            "option_a": "1",
            "option_b": "2",
            "option_c": "3",
            "option_d": "4",
            "correct_option": "A",
            "marks": "2",
            "difficulty": "easy",
        },
        follow_redirects=True,
    )
    assert b"assigned subject" in res.data

    # Add question to assigned subject s1
    res = client.post(
        "/teacher/questions/add",
        data={
            "subject_id": s1_id,
            "question_text": "What is 2+2?",
            "option_a": "3",
            "option_b": "4",
            "option_c": "5",
            "option_d": "6",
            "correct_option": "B",
            "marks": "2",
            "difficulty": "easy",
        },
        follow_redirects=True,
    )
    assert b"Question added" in res.data
    q = Question.query.filter_by(question_text="What is 2+2?").first()
    assert q is not None

    # Edit and deactivate
    res = client.post(
        f"/teacher/questions/{q.id}/edit",
        data={
            "subject_id": s1_id,
            "question_text": "What is 2+2 in Python?",
            "option_a": "3",
            "option_b": "4",
            "option_c": "5",
            "option_d": "6",
            "correct_option": "B",
            "marks": "2",
            "difficulty": "medium",
        },
        follow_redirects=True,
    )
    assert b"Question updated" in res.data
    assert Question.query.get(q.id).difficulty == "medium"

    client.post(f"/teacher/questions/{q.id}/toggle", follow_redirects=True)
    assert Question.query.get(q.id).is_active is False

    # Other teacher cannot edit t1's question
    other_q = Question(
        subject_id=s2_id,
        created_by=t2_id,
        question_text="Java Q",
        option_a="A",
        option_b="B",
        option_c="C",
        option_d="D",
        correct_option="A",
        marks=1.0,
        difficulty="easy",
    )
    db.session.add(other_q)
    db.session.commit()
    assert client.get(f"/teacher/questions/{other_q.id}/edit").status_code == 403


def test_csv_sample_and_bulk_import_validation(teacher_ctx):
    _app, client, _t1, _t2, s1_id, _s2 = teacher_ctx

    sample_res = client.get("/teacher/questions/sample-csv")
    assert sample_res.status_code == 200
    assert b"subject_code,question_text" in sample_res.data

    # Invalid CSV (bad correct_option & unassigned subject)
    bad_csv = (
        "subject_code,question_text,option_a,option_b,option_c,option_d,correct_option,marks,difficulty\n"
        "MCA101,Q1,A,B,C,D,Z,2,easy\n"
        "MCA102,Q2,A,B,C,D,A,2,easy\n"
    )
    res = client.post(
        "/teacher/questions/import",
        data={"csv_file": (io.BytesIO(bad_csv.encode("utf-8")), "bad.csv")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"validation error" in res.data
    assert Question.query.filter_by(subject_id=s1_id).count() == 0

    # Valid CSV
    good_csv = (
        "subject_code,question_text,option_a,option_b,option_c,option_d,correct_option,marks,difficulty\n"
        "MCA101,CSV Q1,A,B,C,D,A,2,easy\n"
        "MCA101,CSV Q2,A,B,C,D,C,3,hard\n"
    )
    res = client.post(
        "/teacher/questions/import",
        data={"csv_file": (io.BytesIO(good_csv.encode("utf-8")), "good.csv")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert b"Successfully imported 2 question" in res.data
    assert Question.query.filter_by(subject_id=s1_id).count() == 2


def test_test_creation_scheduling_random_selection_marks_and_snapshots(teacher_ctx):
    _app, client, t1_id, _t2, s1_id, _s2 = teacher_ctx

    # Seed 3 questions (2 easy, 1 medium, 2 marks each)
    qs = [
        Question(subject_id=s1_id, created_by=t1_id, question_text="Easy 1", option_a="a", option_b="b", option_c="c", option_d="d", correct_option="A", marks=2.0, difficulty="easy"),
        Question(subject_id=s1_id, created_by=t1_id, question_text="Easy 2", option_a="a", option_b="b", option_c="c", option_d="d", correct_option="B", marks=2.0, difficulty="easy"),
        Question(subject_id=s1_id, created_by=t1_id, question_text="Med 1", option_a="a", option_b="b", option_c="c", option_d="d", correct_option="C", marks=2.0, difficulty="medium"),
    ]
    db.session.add_all(qs)
    db.session.commit()

    now = datetime.utcnow()
    # Invalid schedule (end <= start)
    res = client.post(
        "/teacher/tests/create",
        data={
            "title": "Bad Schedule",
            "subject_id": s1_id,
            "duration_minutes": "20",
            "total_marks": "4",
            "start_time": now.strftime("%Y-%m-%dT%H:%M"),
            "end_time": (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M"),
        },
        follow_redirects=True,
    )
    assert b"End Time is after Start Time" in res.data

    # Valid test creation (total_marks=4)
    res = client.post(
        "/teacher/tests/create",
        data={
            "title": "Python Mid-Term",
            "subject_id": s1_id,
            "duration_minutes": "20",
            "total_marks": "4",
            "negative_marking_enabled": "on",
            "negative_marks_per_wrong": "0.5",
            "start_time": now.strftime("%Y-%m-%dT%H:%M"),
            "end_time": (now + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M"),
        },
        follow_redirects=True,
    )
    assert b"Test created as Draft" in res.data
    test = Test.query.filter_by(title="Python Mid-Term").first()
    assert test is not None

    # Random selection requesting too many medium questions fails
    res = client.post(
        f"/teacher/tests/{test.id}/questions",
        data={"mode": "random", "easy_count": "1", "medium_count": "5", "hard_count": "0"},
        follow_redirects=True,
    )
    assert b"Not enough active medium questions" in res.data

    # Select 1 easy (2m) -> publish fails because 2 != 4
    client.post(
        f"/teacher/tests/{test.id}/questions",
        data={"mode": "random", "easy_count": "1", "medium_count": "0", "hard_count": "0"},
        follow_redirects=True,
    )
    res = client.post(f"/teacher/tests/{test.id}/publish", follow_redirects=True)
    assert b"must equal configured Total Marks" in res.data

    # Add 1 medium (2m) -> total 4m -> publish succeeds
    client.post(
        f"/teacher/tests/{test.id}/questions",
        data={"mode": "random", "easy_count": "0", "medium_count": "1", "hard_count": "0"},
        follow_redirects=True,
    )
    res = client.post(f"/teacher/tests/{test.id}/publish", follow_redirects=True)
    assert b"is now Published" in res.data
    assert Test.query.get(test.id).status == "published"

    # Snapshot immutability: editing/deactivating original question does not alter TestQuestion
    tq = TestQuestion.query.filter_by(test_id=test.id).first()
    orig_text = tq.question_text_snapshot
    orig_q = Question.query.get(tq.question_id)
    orig_q.question_text = "MODIFIED IN BANK"
    orig_q.is_active = False
    db.session.commit()

    db.session.refresh(tq)
    assert tq.question_text_snapshot == orig_text

