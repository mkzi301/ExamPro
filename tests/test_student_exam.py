from datetime import timedelta

import pytest

from app import create_app
from app.extensions import db
from app.models import (
    Course,
    ExamAttempt,
    Question,
    Semester,
    StudentAnswer,
    Subject,
    Test,
    TestQuestion,
    User,
    utc_now,
)


@pytest.fixture
def exam_ctx():
    app = create_app("testing")
    with app.app_context():
        db.create_all()

        course = Course(name="MCA", code="MCA")
        db.session.add(course)
        db.session.flush()
        sem = Semester(course_id=course.id, number=1, name="Semester 1")
        db.session.add(sem)

        teacher = User(full_name="Teacher", email="t@test.local", role="teacher", status="active")
        teacher.set_password("Teach@123")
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
        db.session.add_all([teacher, s1, s2])
        db.session.flush()

        subj = Subject(name="Python", code="MCA101", course_id=course.id, semester_id=sem.id, teacher_id=teacher.id)
        db.session.add(subj)
        db.session.flush()

        q1 = Question(
            subject_id=subj.id,
            created_by=teacher.id,
            question_text="Python Q1",
            option_a="OptA",
            option_b="OptB",
            option_c="OptC",
            option_d="OptD",
            correct_option="B",
            marks=2.0,
            difficulty="easy",
        )
        q2 = Question(
            subject_id=subj.id,
            created_by=teacher.id,
            question_text="Python Q2",
            option_a="X1",
            option_b="X2",
            option_c="X3",
            option_d="X4",
            correct_option="D",
            marks=2.0,
            difficulty="medium",
        )
        db.session.add_all([q1, q2])
        db.session.flush()

        now = utc_now()
        live_test = Test(
            title="Live Quiz",
            subject_id=subj.id,
            created_by=teacher.id,
            duration_minutes=20,
            total_marks=4.0,
            start_time=now - timedelta(minutes=10),
            end_time=now + timedelta(hours=1),
            instructions="Read carefully.",
            status="published",
        )
        upcoming_test = Test(
            title="Upcoming Quiz",
            subject_id=subj.id,
            created_by=teacher.id,
            duration_minutes=20,
            total_marks=4.0,
            start_time=now + timedelta(hours=2),
            end_time=now + timedelta(hours=4),
            status="published",
        )
        expired_test = Test(
            title="Expired Quiz",
            subject_id=subj.id,
            created_by=teacher.id,
            duration_minutes=20,
            total_marks=4.0,
            start_time=now - timedelta(hours=4),
            end_time=now - timedelta(hours=2),
            status="published",
        )
        db.session.add_all([live_test, upcoming_test, expired_test])
        db.session.flush()

        for t in (live_test, upcoming_test, expired_test):
            db.session.add(
                TestQuestion(
                    test_id=t.id,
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
            db.session.add(
                TestQuestion(
                    test_id=t.id,
                    question_id=q2.id,
                    order_index=2,
                    question_text_snapshot=q2.question_text,
                    option_a_snapshot=q2.option_a,
                    option_b_snapshot=q2.option_b,
                    option_c_snapshot=q2.option_c,
                    option_d_snapshot=q2.option_d,
                    correct_option_snapshot=q2.correct_option,
                    marks_snapshot=q2.marks,
                )
            )
        db.session.commit()

        client = app.test_client()
        client.post("/auth/login", data={"email": "s1@test.local", "password": "Stud@123"})
        yield app, client, live_test.id, upcoming_test.id, expired_test.id, s1.id, s2.id

        db.session.remove()
        db.drop_all()


def test_dashboard_visibility_and_schedule_guards(exam_ctx):
    _app, client, live_id, upcoming_id, expired_id, _s1, _s2 = exam_ctx

    res = client.get("/student/dashboard")
    assert res.status_code == 200
    assert b"Live Quiz" in res.data
    assert b"Upcoming Quiz" in res.data
    assert b"Expired Quiz" in res.data

    # Cannot start upcoming or expired exam
    res_up = client.post(f"/student/tests/{upcoming_id}/start", data={"confirm_start": "on"}, follow_redirects=True)
    assert b"outside its scheduled window" in res_up.data

    res_exp = client.post(f"/student/tests/{expired_id}/start", data={"confirm_start": "on"}, follow_redirects=True)
    assert b"outside its scheduled window" in res_exp.data

    # Must confirm instructions before starting
    res_noconf = client.post(f"/student/tests/{live_id}/start", data={}, follow_redirects=True)
    assert b"confirm that you have read" in res_noconf.data


def test_exam_flow_autosave_recovery_key_protection_and_single_attempt(exam_ctx):
    _app, client, live_id, _up, _exp, s1_id, _s2 = exam_ctx

    # Start live exam
    res = client.post(f"/student/tests/{live_id}/start", data={"confirm_start": "on"}, follow_redirects=True)
    assert res.status_code == 200
    assert b"Python Q1" in res.data
    # Answer key must NEVER be exposed in exam page
    assert b"correct_option" not in res.data

    attempt = ExamAttempt.query.filter_by(test_id=live_id, student_id=s1_id).first()
    assert attempt is not None
    tq = TestQuestion.query.filter_by(test_id=live_id).first()

    # Autosave answer + mark for review
    save_res = client.post(
        f"/student/attempts/{attempt.id}/autosave",
        json={"test_question_id": tq.id, "selected_option": "B", "marked_for_review": True},
    )
    assert save_res.status_code == 200
    assert save_res.get_json()["ok"] is True

    # Tab switch tracking
    tab_res = client.post(f"/student/attempts/{attempt.id}/tab-switch")
    assert tab_res.get_json()["tab_switch_count"] == 1

    # Refresh / reconnect restores same attempt and saved answer
    res_refresh = client.post(f"/student/tests/{live_id}/start", data={"confirm_start": "on"}, follow_redirects=True)
    assert res_refresh.status_code == 200
    assert ExamAttempt.query.filter_by(test_id=live_id, student_id=s1_id).count() == 1
    saved = StudentAnswer.query.filter_by(attempt_id=attempt.id, test_question_id=tq.id).first()
    assert saved.selected_option == "B"
    assert saved.is_marked_for_review is True

    # Submit exam
    sub_res = client.post(f"/student/attempts/{attempt.id}/submit", follow_redirects=True)
    assert b"Exam submitted successfully" in sub_res.data
    db.session.refresh(attempt)
    assert attempt.status == "submitted"

    # Duplicate submission prevented
    dup_sub = client.post(f"/student/attempts/{attempt.id}/submit", follow_redirects=True)
    assert b"already been submitted" in dup_sub.data

    # Second attempt prevented
    second_start = client.post(f"/student/tests/{live_id}/start", data={"confirm_start": "on"}, follow_redirects=True)
    assert b"Only one attempt is allowed" in second_start.data


def test_timer_expiration_auto_submit_and_unauthorized_access(exam_ctx):
    _app, client, live_id, _up, _exp, s1_id, _s2 = exam_ctx

    # Student 1 starts exam
    client.post(f"/student/tests/{live_id}/start", data={"confirm_start": "on"})
    attempt = ExamAttempt.query.filter_by(test_id=live_id, student_id=s1_id).first()

    # Student 2 cannot access Student 1's attempt
    client.post("/auth/logout")
    client.post("/auth/login", data={"email": "s2@test.local", "password": "Stud@123"})
    assert client.get(f"/student/attempts/{attempt.id}/exam").status_code == 403
    assert client.post(
        f"/student/attempts/{attempt.id}/autosave",
        json={"test_question_id": 1, "selected_option": "A"},
    ).status_code == 403
    assert client.post(f"/student/attempts/{attempt.id}/submit").status_code == 403

    # Log back in as Student 1 and simulate server timer expiration
    client.post("/auth/logout")
    client.post("/auth/login", data={"email": "s1@test.local", "password": "Stud@123"})
    attempt.expires_at = utc_now() - timedelta(seconds=5)
    db.session.commit()

    # Autosave after expiry auto-submits
    tq = TestQuestion.query.filter_by(test_id=live_id).first()
    exp_res = client.post(
        f"/student/attempts/{attempt.id}/autosave",
        json={"test_question_id": tq.id, "selected_option": "A"},
    )
    assert exp_res.status_code == 400
    assert exp_res.get_json()["expired"] is True
    db.session.refresh(attempt)
    assert attempt.status == "timed_out"

