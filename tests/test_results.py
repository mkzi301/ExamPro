from datetime import timedelta

import pytest

from app import create_app
from app.extensions import db
from app.grading import grade_attempt
from app.models import (
    Course,
    ExamAttempt,
    Question,
    Result,
    Semester,
    StudentAnswer,
    Subject,
    Test,
    TestQuestion,
    User,
    utc_now,
)


@pytest.fixture
def grading_ctx():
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

        subj = Subject(name="Python", code="MCA101", course_id=course.id, semester_id=sem.id, teacher_id=t1.id)
        db.session.add(subj)
        db.session.flush()

        q1 = Question(subject_id=subj.id, created_by=t1.id, question_text="Q1", option_a="a", option_b="b", option_c="c", option_d="d", correct_option="A", marks=2.5, difficulty="easy")
        q2 = Question(subject_id=subj.id, created_by=t1.id, question_text="Q2", option_a="a", option_b="b", option_c="c", option_d="d", correct_option="B", marks=2.5, difficulty="medium")
        q3 = Question(subject_id=subj.id, created_by=t1.id, question_text="Q3", option_a="a", option_b="b", option_c="c", option_d="d", correct_option="C", marks=2.5, difficulty="hard")
        db.session.add_all([q1, q2, q3])
        db.session.flush()

        now = utc_now()
        test = Test(
            title="Grading Test",
            subject_id=subj.id,
            created_by=t1.id,
            duration_minutes=30,
            total_marks=7.5,
            negative_marking_enabled=True,
            negative_marks_per_wrong=0.5,
            start_time=now - timedelta(minutes=10),
            end_time=now + timedelta(hours=1),
            status="published",
            results_published=False,
        )
        db.session.add(test)
        db.session.flush()

        tqs = []
        for idx, q in enumerate([q1, q2, q3], start=1):
            tq = TestQuestion(
                test_id=test.id,
                question_id=q.id,
                order_index=idx,
                question_text_snapshot=q.question_text,
                option_a_snapshot=q.option_a,
                option_b_snapshot=q.option_b,
                option_c_snapshot=q.option_c,
                option_d_snapshot=q.option_d,
                correct_option_snapshot=q.correct_option,
                marks_snapshot=q.marks,
            )
            db.session.add(tq)
            tqs.append(tq)
        db.session.commit()

        yield app, app.test_client(), test, tqs, t1, t2, s1, s2

        db.session.remove()
        db.drop_all()


def test_grading_correct_incorrect_unanswered_percentage_and_idempotency(grading_ctx):
    _app, _client, test, tqs, _t1, _t2, s1, _s2 = grading_ctx

    now = utc_now()
    attempt = ExamAttempt(
        test_id=test.id,
        student_id=s1.id,
        started_at=now - timedelta(minutes=5),
        expires_at=now + timedelta(minutes=25),
        submitted_at=now,
        status="submitted",
    )
    db.session.add(attempt)
    db.session.flush()

    # Q1: correct (+2.5), Q2: incorrect (-0.5), Q3: unanswered (0)
    db.session.add(StudentAnswer(attempt_id=attempt.id, test_question_id=tqs[0].id, selected_option="A"))
    db.session.add(StudentAnswer(attempt_id=attempt.id, test_question_id=tqs[1].id, selected_option="D"))
    db.session.commit()

    res1 = grade_attempt(attempt)
    assert res1.correct_count == 1
    assert res1.incorrect_count == 1
    assert res1.unattempted_count == 1
    assert res1.raw_score == 2.5
    assert res1.negative_deduction == 0.5
    assert res1.final_score == 2.0
    assert res1.total_marks == 7.5
    assert res1.percentage == round((2.0 / 7.5) * 100.0, 2)

    # Repeated grading is idempotent and does not duplicate
    res2 = grade_attempt(attempt)
    assert res2.id == res1.id
    assert Result.query.filter_by(attempt_id=attempt.id).count() == 1


def test_score_cannot_exceed_total_marks(grading_ctx):
    _app, _client, test, tqs, _t1, _t2, s1, _s2 = grading_ctx

    # Simulate total_marks lower than sum of question marks
    test.total_marks = 4.0
    now = utc_now()
    attempt = ExamAttempt(
        test_id=test.id,
        student_id=s1.id,
        started_at=now - timedelta(minutes=5),
        expires_at=now + timedelta(minutes=25),
        submitted_at=now,
        status="submitted",
    )
    db.session.add(attempt)
    db.session.flush()
    for tq, opt in zip(tqs, ["A", "B", "C"]):
        db.session.add(StudentAnswer(attempt_id=attempt.id, test_question_id=tq.id, selected_option=opt))
    db.session.commit()

    res = grade_attempt(attempt)
    assert res.final_score == 4.0
    assert res.percentage == 100.0


def test_timed_out_attempt_graded_and_post_submit_edit_blocked(grading_ctx):
    _app, client, test, tqs, _t1, _t2, s1, _s2 = grading_ctx

    client.post("/auth/login", data={"email": "s1@test.local", "password": "Stud@123"})
    client.post(f"/student/tests/{test.id}/start", data={"confirm_start": "on"})
    attempt = ExamAttempt.query.filter_by(test_id=test.id, student_id=s1.id).first()

    # Save 1 correct answer then expire timer
    client.post(
        f"/student/attempts/{attempt.id}/autosave",
        json={"test_question_id": tqs[0].id, "selected_option": "A"},
    )
    attempt.expires_at = utc_now() - timedelta(seconds=2)
    db.session.commit()

    # Submit as timed_out
    client.post(f"/student/attempts/{attempt.id}/submit", data={"timed_out": "1"})
    db.session.refresh(attempt)
    assert attempt.status == "timed_out"
    assert attempt.result is not None
    assert attempt.result.final_score == 2.5

    # Cannot modify answers after submission
    edit_res = client.post(
        f"/student/attempts/{attempt.id}/autosave",
        json={"test_question_id": tqs[1].id, "selected_option": "B"},
    )
    assert edit_res.status_code == 400


def test_result_publishing_and_access_control(grading_ctx):
    _app, client, test, tqs, _t1, _t2, s1, s2 = grading_ctx

    # Student 1 submits attempt
    client.post("/auth/login", data={"email": "s1@test.local", "password": "Stud@123"})
    client.post(f"/student/tests/{test.id}/start", data={"confirm_start": "on"})
    attempt = ExamAttempt.query.filter_by(test_id=test.id, student_id=s1.id).first()
    client.post(
        f"/student/attempts/{attempt.id}/autosave",
        json={"test_question_id": tqs[0].id, "selected_option": "A"},
    )
    client.post(f"/student/attempts/{attempt.id}/submit")

    # Before publication: score and answer key hidden
    res_unpub = client.get(f"/student/attempts/{attempt.id}/result")
    assert res_unpub.status_code == 200
    assert b"Your result is being reviewed" in res_unpub.data
    assert b"2.5 / 7.5" not in res_unpub.data

    # Student 2 cannot view Student 1's result
    client.post("/auth/logout")
    client.post("/auth/login", data={"email": "s2@test.local", "password": "Stud@123"})
    assert client.get(f"/student/attempts/{attempt.id}/result").status_code == 403

    # Unauthorized student cannot publish results
    assert client.post(f"/teacher/tests/{test.id}/results/publish").status_code == 403

    # Teacher 2 (non-owner) cannot view or publish Teacher 1's test results
    client.post("/auth/logout")
    client.post("/auth/login", data={"email": "t2@test.local", "password": "Teach@123"})
    assert client.get(f"/teacher/tests/{test.id}/results").status_code == 403
    assert client.post(f"/teacher/tests/{test.id}/results/publish").status_code == 403
    assert client.get(f"/teacher/attempts/{attempt.id}/review").status_code == 403

    # Teacher 1 reviews and publishes results
    client.post("/auth/logout")
    client.post("/auth/login", data={"email": "t1@test.local", "password": "Teach@123"})
    rev_res = client.get(f"/teacher/attempts/{attempt.id}/review")
    assert rev_res.status_code == 200
    assert b"2.5 / 7.5" in rev_res.data

    pub_res = client.post(f"/teacher/tests/{test.id}/results/publish", follow_redirects=True)
    assert b"Results published" in pub_res.data

    # Student 1 can now see published result
    client.post("/auth/logout")
    client.post("/auth/login", data={"email": "s1@test.local", "password": "Stud@123"})
    res_pub = client.get(f"/student/attempts/{attempt.id}/result")
    assert res_pub.status_code == 200
    assert b"2.5 / 7.5" in res_pub.data
    assert b"Question-Wise Feedback" in res_pub.data

