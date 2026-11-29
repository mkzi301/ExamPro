from datetime import datetime, time
from sqlalchemy import func

from app.extensions import db
from app.models import ExamAttempt, Result, StudentAnswer, Subject, Test, TestQuestion, User


def parse_date_range(start_str: str, end_str: str) -> tuple[datetime | None, datetime | None, str | None]:
    """Parse YYYY-MM-DD start/end strings into UTC datetime bounds."""
    start_dt = None
    end_dt = None
    try:
        if start_str:
            start_dt = datetime.combine(datetime.strptime(start_str.strip(), "%Y-%m-%d").date(), time.min)
        if end_str:
            end_dt = datetime.combine(datetime.strptime(end_str.strip(), "%Y-%m-%d").date(), time.max)
    except ValueError:
        return None, None, "Invalid date format. Please use YYYY-MM-DD."

    if start_dt and end_dt and start_dt > end_dt:
        return None, None, "Start date cannot be after End date."
    return start_dt, end_dt, None


def get_filtered_tests(teacher_id: int | None, subject_id: int | None, test_id: int | None, start_dt, end_dt):
    """Return tests matching role ownership and filters."""
    query = Test.query
    if teacher_id is not None:
        query = query.filter(Test.created_by == teacher_id)
    if subject_id:
        query = query.filter(Test.subject_id == subject_id)
    if test_id:
        query = query.filter(Test.id == test_id)
    if start_dt:
        query = query.filter(Test.start_time >= start_dt)
    if end_dt:
        query = query.filter(Test.start_time <= end_dt)
    return query.order_by(Test.start_time.desc()).all()


def compute_reports_data(tests: list[Test]):
    """Compute overview, test-wise, student-wise, and Chart.js data from real DB records."""
    test_ids = [t.id for t in tests]
    if not test_ids:
        return {
            "summary": {
                "total_tests": 0,
                "total_attempts": 0,
                "attempting_students": 0,
                "published_results": 0,
                "avg_score": None,
                "avg_percentage": None,
                "highest_score": None,
                "lowest_score": None,
            },
            "test_rows": [],
            "student_rows": [],
            "charts": {
                "score_bins": [0, 0, 0, 0, 0],
                "test_labels": [],
                "test_avg_pcts": [],
                "subject_labels": [],
                "subject_avg_pcts": [],
            },
        }

    # Aggregate published result stats at DB level
    pub_agg = (
        db.session.query(
            func.count(Result.id),
            func.avg(Result.final_score),
            func.avg(Result.percentage),
            func.max(Result.final_score),
            func.min(Result.final_score),
        )
        .filter(Result.test_id.in_(test_ids), Result.is_published.is_(True))
        .first()
    )

    total_attempts = (
        db.session.query(func.count(ExamAttempt.id))
        .filter(ExamAttempt.test_id.in_(test_ids), ExamAttempt.status.in_(["submitted", "timed_out"]))
        .scalar()
        or 0
    )
    attempting_students = (
        db.session.query(func.count(func.distinct(ExamAttempt.student_id)))
        .filter(ExamAttempt.test_id.in_(test_ids), ExamAttempt.status.in_(["submitted", "timed_out"]))
        .scalar()
        or 0
    )

    summary = {
        "total_tests": len(tests),
        "total_attempts": total_attempts,
        "attempting_students": attempting_students,
        "published_results": pub_agg[0] or 0,
        "avg_score": round(float(pub_agg[1]), 2) if pub_agg[1] is not None else None,
        "avg_percentage": round(float(pub_agg[2]), 2) if pub_agg[2] is not None else None,
        "highest_score": round(float(pub_agg[3]), 2) if pub_agg[3] is not None else None,
        "lowest_score": round(float(pub_agg[4]), 2) if pub_agg[4] is not None else None,
    }

    # Test-wise analytics
    test_rows = []
    test_labels = []
    test_avg_pcts = []
    subject_buckets = {}

    for t in tests:
        eligible = User.query.filter_by(
            role="student",
            status="active",
            course_id=t.subject.course_id,
            semester_id=t.subject.semester_id,
        ).count()

        attempts = ExamAttempt.query.filter(
            ExamAttempt.test_id == t.id,
            ExamAttempt.status.in_(["submitted", "timed_out"]),
        ).all()
        submitted_cnt = sum(1 for a in attempts if a.status == "submitted")
        timed_out_cnt = sum(1 for a in attempts if a.status == "timed_out")

        pub_results = Result.query.filter_by(test_id=t.id, is_published=True).all()
        pending_cnt = Result.query.filter_by(test_id=t.id, is_published=False).count()

        if pub_results:
            scores = [r.final_score for r in pub_results]
            pcts = [r.percentage for r in pub_results]
            avg_s = round(sum(scores) / len(scores), 2)
            avg_p = round(sum(pcts) / len(pcts), 2)
            hi_s = round(max(scores), 2)
            lo_s = round(min(scores), 2)

            test_labels.append(t.title[:22])
            test_avg_pcts.append(avg_p)
            subject_buckets.setdefault(t.subject.code, []).extend(pcts)
        else:
            avg_s = avg_p = hi_s = lo_s = None

        test_rows.append(
            {
                "test": t,
                "eligible_students": eligible,
                "total_attempts": len(attempts),
                "submitted_count": submitted_cnt,
                "timed_out_count": timed_out_cnt,
                "published_count": len(pub_results),
                "pending_count": pending_cnt,
                "avg_score": avg_s,
                "avg_percentage": avg_p,
                "highest_score": hi_s,
                "lowest_score": lo_s,
            }
        )

    # Score distribution bins over published results
    all_pub_results = (
        Result.query.filter(Result.test_id.in_(test_ids), Result.is_published.is_(True))
        .join(User, Result.student_id == User.id)
        .order_by(Result.graded_at.desc())
        .all()
    )
    bins = [0, 0, 0, 0, 0]  # 0-20, 20-40, 40-60, 60-80, 80-100
    student_map = {}
    for r in all_pub_results:
        p = max(0.0, min(100.0, r.percentage))
        idx = min(4, int(p // 20))
        bins[idx] += 1

        s_entry = student_map.setdefault(
            r.student_id,
            {
                "student": r.student,
                "published_tests": 0,
                "total_score": 0.0,
                "total_max": 0.0,
                "pcts": [],
            },
        )
        s_entry["published_tests"] += 1
        s_entry["total_score"] += r.final_score
        s_entry["total_max"] += r.total_marks
        s_entry["pcts"].append(r.percentage)

    student_rows = []
    for entry in student_map.values():
        avg_pct = round(sum(entry["pcts"]) / len(entry["pcts"]), 2)
        student_rows.append(
            {
                "student": entry["student"],
                "published_tests": entry["published_tests"],
                "total_score": round(entry["total_score"], 2),
                "total_max": round(entry["total_max"], 2),
                "avg_percentage": avg_pct,
            }
        )
    student_rows.sort(key=lambda x: x["avg_percentage"], reverse=True)

    subject_labels = list(subject_buckets.keys())
    subject_avg_pcts = [round(sum(v) / len(v), 2) for v in subject_buckets.values()]

    return {
        "summary": summary,
        "test_rows": test_rows,
        "student_rows": student_rows,
        "charts": {
            "score_bins": bins,
            "test_labels": test_labels,
            "test_avg_pcts": test_avg_pcts,
            "subject_labels": subject_labels,
            "subject_avg_pcts": subject_avg_pcts,
        },
    }


def compute_test_detail_analytics(test: Test):
    """Compute question-wise accuracy and topper/rank list with tie handling for a single test."""
    attempts = ExamAttempt.query.filter(
        ExamAttempt.test_id == test.id,
        ExamAttempt.status.in_(["submitted", "timed_out"]),
    ).all()
    attempt_ids = [a.id for a in attempts]
    total_attempts = len(attempts)

    # Question-wise accuracy
    answers = StudentAnswer.query.filter(StudentAnswer.attempt_id.in_(attempt_ids)).all() if attempt_ids else []
    ans_by_tq = {}
    for a in answers:
        ans_by_tq.setdefault(a.test_question_id, []).append(a.selected_option)

    question_stats = []
    for idx, tq in enumerate(test.test_questions, start=1):
        selections = ans_by_tq.get(tq.id, [])
        correct_cnt = sum(1 for opt in selections if opt == tq.correct_option_snapshot)
        incorrect_cnt = sum(1 for opt in selections if opt and opt != tq.correct_option_snapshot)
        unanswered_cnt = max(0, total_attempts - correct_cnt - incorrect_cnt)
        accuracy = round((correct_cnt / total_attempts) * 100.0, 2) if total_attempts > 0 else 0.0
        question_stats.append(
            {
                "number": idx,
                "question_text": tq.question_text_snapshot,
                "correct_count": correct_cnt,
                "incorrect_count": incorrect_cnt,
                "unanswered_count": unanswered_cnt,
                "accuracy": accuracy,
            }
        )

    # Topper / rank list over published results with standard competition ranking (1, 1, 3)
    pub_results = (
        Result.query.filter_by(test_id=test.id, is_published=True)
        .order_by(Result.final_score.desc(), Result.graded_at.asc())
        .all()
    )
    ranked_results = []
    prev_score = None
    current_rank = 0
    for pos, r in enumerate(pub_results, start=1):
        if prev_score is None or r.final_score != prev_score:
            current_rank = pos
            prev_score = r.final_score
        ranked_results.append({"rank": current_rank, "result": r})

    return {
        "total_attempts": total_attempts,
        "question_stats": question_stats,
        "ranked_results": ranked_results,
    }

