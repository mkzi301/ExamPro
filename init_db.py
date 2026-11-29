"""Initialize the ExamPro database and optionally seed development demo data."""
import argparse
import os
from datetime import timedelta

from app import create_app
from app.extensions import db
from app.models import (
    Course,
    Question,
    Semester,
    Subject,
    SystemSetting,
    Test,
    TestQuestion,
    User,
    utc_now,
)


def init_database(seed_demo: bool = False) -> None:
    app = create_app()
    with app.app_context():
        db.create_all()

        # Default system settings (idempotent)
        defaults = {
            "default_exam_instructions": (
                "1. Read each question carefully before selecting your answer.\n"
                "2. Do not refresh or close the browser unnecessarily during the exam.\n"
                "3. Your answers are saved automatically.\n"
                "4. The exam will auto-submit when the timer reaches zero."
            ),
            "session_timeout_minutes": str(app.config.get("DEFAULT_SESSION_TIMEOUT_MINUTES", 30)),
        }
        for key, value in defaults.items():
            if not SystemSetting.query.filter_by(key=key).first():
                db.session.add(SystemSetting(key=key, value=value))
        db.session.commit()
        print("Database tables and default settings initialized.")

        if not seed_demo:
            return

        if os.getenv("FLASK_ENV", "development").lower() == "production":
            print("Skipping demo seed in production mode.")
            return

        if User.query.first():
            print("Demo data already exists; skipping seed.")
            return

        # 1. Academic structure
        course = Course(name="Master of Computer Applications", code="MCA")
        db.session.add(course)
        db.session.flush()

        sem1 = Semester(course_id=course.id, number=1, name="Semester 1")
        sem2 = Semester(course_id=course.id, number=2, name="Semester 2")
        db.session.add_all([sem1, sem2])
        db.session.flush()

        # 2. Demo users (change passwords before any non-local use)
        admin = User(
            full_name="Portal Admin",
            email="admin@exampro.local",
            role="admin",
            status="active",
        )
        admin.set_password("Admin@123")

        teacher = User(
            full_name="Prof. Ananya Sharma",
            email="teacher@exampro.local",
            role="teacher",
            status="active",
        )
        teacher.set_password("Teacher@123")

        student = User(
            full_name="Rahul Verma",
            email="student@exampro.local",
            role="student",
            status="active",
            enrollment_no="MCA2026001",
            course_id=course.id,
            semester_id=sem1.id,
        )
        student.set_password("Student@123")

        db.session.add_all([admin, teacher, student])
        db.session.flush()

        # 3. Sample subjects
        subj_py = Subject(
            name="Python Programming",
            code="MCA101",
            course_id=course.id,
            semester_id=sem1.id,
            teacher_id=teacher.id,
        )
        subj_dbms = Subject(
            name="Database Management Systems",
            code="MCA102",
            course_id=course.id,
            semester_id=sem1.id,
            teacher_id=teacher.id,
        )
        db.session.add_all([subj_py, subj_dbms])
        db.session.flush()

        # 4. Sample questions
        sample_questions = [
            Question(
                subject_id=subj_py.id,
                created_by=teacher.id,
                question_text="Which keyword is used to define a function in Python?",
                option_a="func",
                option_b="def",
                option_c="function",
                option_d="define",
                correct_option="B",
                marks=2.0,
                difficulty="easy",
            ),
            Question(
                subject_id=subj_py.id,
                created_by=teacher.id,
                question_text="Which data structure in Python is immutable?",
                option_a="list",
                option_b="dict",
                option_c="tuple",
                option_d="set",
                correct_option="C",
                marks=2.0,
                difficulty="easy",
            ),
            Question(
                subject_id=subj_py.id,
                created_by=teacher.id,
                question_text="What is the output of len({'a': 1, 'b': 2})?",
                option_a="1",
                option_b="2",
                option_c="4",
                option_d="Error",
                correct_option="B",
                marks=2.0,
                difficulty="medium",
            ),
        ]
        db.session.add_all(sample_questions)
        db.session.flush()

        # 5. Sample live test with question snapshots
        now = utc_now()
        sample_test = Test(
            title="Python Basics Quiz",
            subject_id=subj_py.id,
            created_by=teacher.id,
            duration_minutes=15,
            total_marks=6.0,
            negative_marking_enabled=False,
            negative_marks_per_wrong=0.0,
            start_time=now - timedelta(hours=1),
            end_time=now + timedelta(days=7),
            instructions=defaults["default_exam_instructions"],
            status="published",
            results_published=False,
        )
        db.session.add(sample_test)
        db.session.flush()

        for idx, q in enumerate(sample_questions, start=1):
            db.session.add(
                TestQuestion(
                    test_id=sample_test.id,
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
            )

        db.session.commit()
        print("Development demo data seeded successfully.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Initialize ExamPro database.")
    parser.add_argument("--seed", action="store_true", help="Seed development demo data.")
    args = parser.parse_args()
    init_database(seed_demo=args.seed)

