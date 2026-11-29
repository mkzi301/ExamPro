import io
from datetime import timedelta

import pytest
from openpyxl import load_workbook

from app import create_app
from app.extensions import db
from app.grading import grade_attempt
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
def reports_ctx():
    app = create_app("testing")
    with app.app_context():
        db.create_all()

        course = Course(name="MCA", code="MCA")
        db.session.add(course)
        db.session.flush()
        sem = Semester(course_id=course.id, number=1, name="Semester 1")
        db.session.add(sem)

        admin = User(full_name="Admin", email="admin@test.local", role="admin", status="active")
        admin.set_password("Admin@123")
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
        db.session.add_all([admin, t1, t2, s1, s2])
        db.session.flush()

        sub1 = Subject(name="Python", code="MCA101", course_id=course.id, semester_id=sem.id, teacher_id=t1.id)
        sub2 = Subject(name="Java", code="MCA102", course_id=course.id, semester_id=sem.id, teacher_id=t2.id)
        db.session.add_all([sub1, sub2])
        db.session.flush()

        now = utc_now()
        test1 = Test(
            title="Python Quiz 1",
            subject_id=sub1.id,
            created_by=t1.id,
            duration_minutes=20,
            total_marks=4.0,
            start_time=now - timedelta(days=1),
            end_time=now + timedelta(hours=2),
            status="published",
            results_published=True,
        )
        test1_unpub = Test(
            title="Python Quiz Unpub",
            subject_id=sub1.id,
            created_by=t1.id,
            duration_minutes=20,
            total_marks=4.0,
            start_time=now - timedelta(days=1),
            end_time=now + timedelta(hours=2),
            status="published",
            results_published=False,
        )
        test2 = Test(
            title="Java Quiz 2",
            subject_id=sub2.id,
            created_by=t2.id,
            duration_minutes=20,
            total_marks=4.0,
            start_time=now - timedelta(days=1),
            end_time=now + timedelta(hours=2),
            status="published",
            results_published=True,
        )
        db.session.add_all([test1, test1_unpub, test2])
        db.session.flush()

        # Attach 2 questions to test1 and 1 to test1_unpub and test2
        tq1 = TestQuestion(test_id=test1.id, order_index=1, question_text_snapshot="Q1", option_a_snapshot="a", option_b_snapshot="b", option_c_snapshot="c", option_d_snapshot="d", correct_option_snapshot="A", marks_snapshot=2.0)
        tq2 = TestQuestion(test_id=test1.id, order_index=2, question_text_snapshot="Q2", option_a_snapshot="a", option_b_snapshot="b", option_c_snapshot="c", option_d_snapshot="d", correct_option_snapshot="B", marks_snapshot=2.0)
        tq_unpub = TestQuestion(test_id=test1_unpub.id, order_index=1, question_text_snapshot="QU", option_a_snapshot="a", option_b_snapshot="b", option_c_snapshot="c", option_d_snapshot="d", correct_option_snapshot="A", marks_snapshot=4.0)
        tq_java = TestQuestion(test_id=test2.id, order_index=1, question_text_snapshot="QJ", option_a_snapshot="a", option_b_snapshot="b", option_c_snapshot="c", option_d_snapshot="d", correct_option_snapshot="A", marks_snapshot=4.0)
        db.session.add_all([tq1, tq2, tq_unpub, tq_java])
        db.session.flush()

        # s1 gets 4/4 on test1, s2 gets 2/4 on test1 (Q1 right, Q2 wrong) -> avg = 3.0 (75%)
        a1 = ExamAttempt(test_id=test1.id, student_id=s1.id, started_at=now, expires_at=now + timedelta(minutes=20), submitted_at=now, status="submitted")
        a2 = ExamAttempt(test_id=test1.id, student_id=s2.id, started_at=now, expires_at=now + timedelta(minutes=20), submitted_at=now, status="submitted")
        a_unpub = ExamAttempt(test_id=test1_unpub.id, student_id=s1.id, started_at=now, expires_at=now + timedelta(minutes=20), submitted_at=now, status="submitted")
        a_java = ExamAttempt(test_id=test2.id, student_id=s1.id, started_at=now, expires_at=now + timedelta(minutes=20), submitted_at=now, status="submitted")
        db.session.add_all([a1, a2, a_unpub, a_java])
        db.session.flush()

        db.session.add_all([
            StudentAnswer(attempt_id=a1.id, test_question_id=tq1.id, selected_option="A"),
            StudentAnswer(attempt_id=a1.id, test_question_id=tq2.id, selected_option="B"),
            StudentAnswer(attempt_id=a2.id, test_question_id=tq1.id, selected_option="A"),
            StudentAnswer(attempt_id=a2.id, test_question_id=tq2.id, selected_option="D"),
            StudentAnswer(attempt_id=a_unpub.id, test_question_id=tq_unpub.id, selected_option="A"),
            StudentAnswer(attempt_id=a_java.id, test_question_id=tq_java.id, selected_option="A"),
        ])
        db.session.commit()

        for att in (a1, a2, a_unpub, a_java):
            grade_attempt(att)

        yield app, app.test_client(), test1, test1_unpub, test2, sub1, sub2

        db.session.remove()
        db.drop_all()


def test_role_access_and_ownership_on_reports(reports_ctx):
    _app, client, test1, _unpub, test2, _sub1, sub2 = reports_ctx

    # Student blocked from teacher/admin reports and exports
    client.post("/auth/login", data={"email": "s1@test.local", "password": "Stud@123"})
    assert client.get("/reports/teacher").status_code == 403
    assert client.get("/reports/admin").status_code == 403
    assert client.get("/reports/export/pdf").status_code == 403
    assert client.get("/reports/export/excel").status_code == 403
    client.post("/auth/logout")

    # Teacher 1 sees own tests, cannot access Teacher 2's test/subject
    client.post("/auth/login", data={"email": "t1@test.local", "password": "Teach@123"})
    res = client.get("/reports/teacher")
    assert res.status_code == 200
    assert b"Python Quiz 1" in res.data
    assert b"Java Quiz 2" not in res.data

    assert client.get(f"/reports/teacher/test/{test2.id}").status_code == 403
    assert client.get(f"/reports/teacher?test_id={test2.id}").status_code == 403
    assert client.get(f"/reports/teacher?subject_id={sub2.id}").status_code == 403
    assert client.get(f"/reports/export/pdf?test_id={test2.id}").status_code == 403
    assert client.get("/reports/admin").status_code == 403
    client.post("/auth/logout")

    # Admin sees system-wide reports
    client.post("/auth/login", data={"email": "admin@test.local", "password": "Admin@123"})
    admin_res = client.get("/reports/admin")
    assert admin_res.status_code == 200
    assert b"Python Quiz 1" in admin_res.data
    assert b"Java Quiz 2" in admin_res.data


def test_averages_accuracy_unpublished_exclusion_and_filters(reports_ctx):
    _app, client, test1, test1_unpub, _test2, sub1, _sub2 = reports_ctx

    client.post("/auth/login", data={"email": "t1@test.local", "password": "Teach@123"})

    # Teacher 1 overall: test1 has 2 published (4.0, 2.0 -> avg 3.0, 75%); test1_unpub is unpublished so excluded
    res = client.get("/reports/teacher")
    assert b"3.0 (75.0%)" in res.data

    # Filter to unpublished test -> avg is '-' and charts not rendered
    res_unpub = client.get(f"/reports/teacher?test_id={test1_unpub.id}")
    assert res_unpub.status_code == 200
    assert b"No published results match" in res_unpub.data

    # Question-wise accuracy for test1: Q1 = 100%, Q2 = 50%
    detail_res = client.get(f"/reports/teacher/test/{test1.id}")
    assert detail_res.status_code == 200
    assert b"100.0%" in detail_res.data
    assert b"50.0%" in detail_res.data

    # Subject filter works
    subj_res = client.get(f"/reports/teacher?subject_id={sub1.id}")
    assert b"Python Quiz 1" in subj_res.data

    # Invalid date range rejected safely
    bad_date_res = client.get("/reports/teacher?start_date=2026-12-10&end_date=2026-12-01")
    assert bad_date_res.status_code == 200
    assert b"Start date cannot be after End date" in bad_date_res.data


def test_empty_dataset_renders_cleanly(reports_ctx):
    _app, client, _t1, _unpub, _t2, _sub1, _sub2 = reports_ctx
    client.post("/auth/login", data={"email": "t1@test.local", "password": "Teach@123"})
    res = client.get("/reports/teacher?start_date=2099-01-01&end_date=2099-01-31")
    assert res.status_code == 200
    assert b"No tests match the selected filters" in res.data


def test_pdf_and_excel_exports_validate_content_and_filters(reports_ctx):
    _app, client, test1, _unpub, _test2, _sub1, _sub2 = reports_ctx

    client.post("/auth/login", data={"email": "t1@test.local", "password": "Teach@123"})

    # PDF export returns valid PDF header
    pdf_res = client.get(f"/reports/export/pdf?test_id={test1.id}")
    assert pdf_res.status_code == 200
    assert pdf_res.mimetype == "application/pdf"
    assert pdf_res.data.startswith(b"%PDF")

    # Excel export returns valid workbook respecting ownership & active filter
    xlsx_res = client.get(f"/reports/export/excel?test_id={test1.id}")
    assert xlsx_res.status_code == 200
    wb = load_workbook(io.BytesIO(xlsx_res.data))
    assert "Summary" in wb.sheetnames
    assert "Test Analytics" in wb.sheetnames
    assert "Student Performance" in wb.sheetnames

    ws_tests = wb["Test Analytics"]
    titles = [row[0] for row in ws_tests.iter_rows(min_row=2, values_only=True)]
    assert titles == ["Python Quiz 1"]

