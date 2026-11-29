from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import ExamAttempt, Result, utc_now


def grade_attempt(attempt: ExamAttempt) -> Result:
    """
    Grade a submitted or timed-out ExamAttempt on the server against TestQuestion snapshots.
    Idempotent: if a Result already exists for this attempt, returns it without duplicating or overwriting.
    """
    existing = Result.query.filter_by(attempt_id=attempt.id).first()
    if existing:
        return existing

    if attempt.status not in {"submitted", "timed_out"}:
        raise ValueError("Cannot grade an attempt that has not been submitted.")

    test = attempt.test
    test_questions = test.test_questions
    answers_by_tq = {a.test_question_id: a for a in attempt.answers}

    total_questions = len(test_questions)
    correct_count = 0
    incorrect_count = 0
    unattempted_count = 0
    raw_score = 0.0
    negative_deduction = 0.0

    for tq in test_questions:
        ans = answers_by_tq.get(tq.id)
        selected = ans.selected_option if ans else None

        if not selected:
            unattempted_count += 1
        elif selected == tq.correct_option_snapshot:
            correct_count += 1
            raw_score += float(tq.marks_snapshot)
        else:
            incorrect_count += 1
            if test.negative_marking_enabled:
                negative_deduction += float(test.negative_marks_per_wrong)

    attempted_count = correct_count + incorrect_count
    raw_score = round(raw_score, 2)
    negative_deduction = round(negative_deduction, 2)
    final_score = round(min(float(test.total_marks), raw_score - negative_deduction), 2)
    total_marks = float(test.total_marks)
    percentage = round((final_score / total_marks) * 100.0, 2) if total_marks > 0 else 0.0

    result = Result(
        attempt_id=attempt.id,
        test_id=test.id,
        student_id=attempt.student_id,
        total_questions=total_questions,
        attempted_count=attempted_count,
        correct_count=correct_count,
        incorrect_count=incorrect_count,
        unattempted_count=unattempted_count,
        raw_score=raw_score,
        negative_deduction=negative_deduction,
        final_score=final_score,
        total_marks=total_marks,
        percentage=percentage,
        is_published=bool(test.results_published),
        graded_at=utc_now(),
    )

    try:
        db.session.add(result)
        db.session.commit()
        return result
    except IntegrityError:
        db.session.rollback()
        return Result.query.filter_by(attempt_id=attempt.id).first()

