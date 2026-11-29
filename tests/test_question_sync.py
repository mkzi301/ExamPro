from datetime import timedelta

import pytest

from app import create_app
from app.extensions import db
from app.models import (
    Course,
    ExamAttempt,
    Question,
    Semester,
    Subject,
    Test,
    TestQuestion,
    User,
    utc_now,
)


@pytest.fixture
def sync_ctx():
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
        s1 = User(
            full_name="Student One",
            email="s1@test.local",
            role="student",
            status="active",
            course_id=course.id,
            semester_id=sem.id,
        )
        s1.set_password("Stud@123")
        s2 = User(
            full_name="Student Two",
            email="s2@test.local",
            role="student",
            status="active",
            course_id=course.id,
            semester_id=sem.id,
        )
        s2.set_password("Stud@123")
        db.session.add_all([t1, t2, s1, s2])
        db.session.flush()

        sub1 = Subject(name="Python", code="MCA101", course_id=course.id, semester_id=sem.id, teacher_id=t1.id)
        sub2 = Subject(name="Java", code="MCA102", course_id=course.id, semester_id=sem.id, teacher_id=t2.id)
        db.session.add_all([sub1, sub2])
        db.session.flush()

        q1 = Question(
            subject_id=sub1.id,
            created_by=t1.id,
            question_text="Original Q1",
            option_a="A1",
            option_b="B1",
            option_c="C1",
            option_d="D1",
            correct_option="A",
            marks=2.0,
            difficulty="easy",
        )
        q_java = Question(
            subject_id=sub2.id,
            created_by=t2.id,
            question_text="Java Q",
            option_a="JA",
            option_b="JB",
            option_c="JC",
            option_d="JD",
            correct_option="A",
            marks=2.0,
            difficulty="easy",
        )
        db.session.add_all([q1, q_java])
        db.session.flush()

        now = utc_now()
        test = Test(
            title="Sync Test",
            subject_id=sub1.id,
            created_by=t1.id,
            duration_minutes=20,
            total_marks=2.0,
            start_time=now - timedelta(minutes=10),
            end_time=now + timedelta(hours=2),
            status="published",
        )
        db.session.add(test)
        db.session.flush()
        db.session.add(
            TestQuestion(
                test_id=test.id,
                question_id=q1.id,
                order_index=1,
                question_text_snapshot=q1.question_text,
                option_a_snapshot=q1.option_a,
                option_b_snapshot=q1.option_b,
                option_c_snapshot=q1.option_c,
                option_d_snapshot=q1.option_d,
                correct_option_snapshot=q1.correct_option,
                marks_snapshot=q1.marks,
            )
        )
        db.session.commit()

        yield app, app.test_client(), test, q1, q_java, sub1, sub2, t1, t2, s1, s2

        db.session.remove()
        db.drop_all()


def test_sync_add_edit_delete_when_no_attempts_and_no_cache(sync_ctx):
    _app, client, test, q1, q_java, sub1, _sub2, _t1, _t2, _s1, _s2 = sync_ctx

    # 1. Teacher edits q1 -> unattempted published test syncs immediately
    client.post("/auth/login", data={"email": "t1@test.local", "password": "Teach@123"})
    client.post(
        f"/teacher/questions/{q1.id}/edit",
        data={
            "subject_id": sub1.id,
            "question_text": "Updated Q1 Text",
            "option_a": "A_new",
            "option_b": "B_new",
            "option_c": "C_new",
            "option_d": "D_new",
            "correct_option": "B",
            "marks": "3",
            "difficulty": "medium",
        },
    )

    # 2. Teacher adds a new question q2 and attaches it to the unattempted published test
    client.post(
        "/teacher/questions/add",
        data={
            "subject_id": sub1.id,
            "question_text": "Brand New Q2",
            "option_a": "N1",
            "option_b": "N2",
            "option_c": "N3",
            "option_d": "N4",
            "correct_option": "C",
            "marks": "2",
            "difficulty": "easy",
        },
    )
    q2 = Question.query.filter_by(question_text="Brand New Q2").first()
    assert q2 is not None

    # Cannot attach another subject's question (q_java)
    client.post(
        f"/teacher/tests/{test.id}/questions",
        data={"mode": "manual", "question_ids": [str(q2.id), str(q_java.id)]},
    )
    attached_texts = [tq.question_text_snapshot for tq in TestQuestion.query.filter_by(test_id=test.id).all()]
    assert "Updated Q1 Text" in attached_texts
    assert "Brand New Q2" in attached_texts
    assert "Java Q" not in attached_texts

    # 3. Teacher deletes q1 -> removed from unattempted test, q2 remains
    client.post(f"/teacher/questions/{q1.id}/delete")
    assert db.session.get(Question, q1.id) is None

    # 4. Student starts exam -> sees Brand New Q2 (not deleted Q1) and receives no-store headers
    client.post("/auth/logout")
    client.post("/auth/login", data={"email": "s1@test.local", "password": "Stud@123"})
    res = client.post(f"/student/tests/{test.id}/start", data={"confirm_start": "on"}, follow_redirects=True)
    assert res.status_code == 200
    assert "no-store" in res.headers.get("Cache-Control", "")
    assert b"Brand New Q2" in res.data
    assert b"Updated Q1 Text" not in res.data


def test_attempts_preserve_historical_and_in_progress_snapshots_and_permissions(sync_ctx):
    _app, client, test, q1, q_java, sub1, _sub2, _t1, _t2, s1, _s2 = sync_ctx

    # Student 1 starts an attempt (in-progress)
    client.post("/auth/login", data={"email": "s1@test.local", "password": "Stud@123"})
    client.post(f"/student/tests/{test.id}/start", data={"confirm_start": "on"})
    attempt = ExamAttempt.query.filter_by(test_id=test.id, student_id=s1.id).first()
    assert attempt is not None
    client.post("/auth/logout")

    # Unauthorized teacher t2 cannot edit/toggle/delete t1's question
    client.post("/auth/login", data={"email": "t2@test.local", "password": "Teach@123"})
    assert client.post(f"/teacher/questions/{q1.id}/toggle").status_code == 403
    assert client.post(f"/teacher/questions/{q1.id}/delete").status_code == 403
    client.post("/auth/logout")

    # Teacher t1 edits and then deletes q1 while attempt exists -> test snapshot MUST NOT change
    client.post("/auth/login", data={"email": "t1@test.local", "password": "Teach@123"})
    client.post(
        f"/teacher/questions/{q1.id}/edit",
        data={
            "subject_id": sub1.id,
            "question_text": "Corrupting Edit",
            "option_a": "X",
            "option_b": "Y",
            "option_c": "Z",
            "option_d": "W",
            "correct_option": "D",
            "marks": "5",
            "difficulty": "hard",
        },
    )
    tq = TestQuestion.query.filter_by(test_id=test.id).first()
    assert tq.question_text_snapshot == "Original Q1"

    client.post(f"/teacher/questions/{q1.id}/delete")
    tq_after = TestQuestion.query.filter_by(test_id=test.id).first()
    assert tq_after is not None
    assert tq_after.question_text_snapshot == "Original Q1"
    client.post("/auth/logout")

    # Student 1 still sees Original Q1 in-progress and can submit cleanly
    client.post("/auth/login", data={"email": "s1@test.local", "password": "Stud@123"})
    exam_res = client.get(f"/student/attempts/{attempt.id}/exam")
    assert b"Original Q1" in exam_res.data
    sub_res = client.post(f"/student/attempts/{attempt.id}/submit", follow_redirects=True)
    assert b"Exam submitted successfully" in sub_res.data
