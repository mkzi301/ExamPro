import json
import random
from datetime import timedelta

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy.exc import IntegrityError

from app.decorators import role_required
from app.extensions import db
from app.grading import grade_attempt
from app.models import ExamAttempt, Result, StudentAnswer, Subject, Test, TestQuestion, utc_now
from app.utils import log_activity

student_bp = Blueprint("student", __name__, url_prefix="/student")


@student_bp.after_request
def add_no_cache_headers(response):
    """Prevent browser caching of student exam pages and question payloads."""
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


def _student_eligible_tests_query():
    """Return published/closed tests matching student's course and semester (if assigned)."""
    query = Test.query.join(Subject).filter(Test.status.in_(["published", "closed"]))
    if current_user.course_id and current_user.semester_id:
        query = query.filter(
            Subject.course_id == current_user.course_id,
            Subject.semester_id == current_user.semester_id,
        )
    return query.order_by(Test.start_time.asc())


def _finalize_attempt(attempt: ExamAttempt, timed_out: bool = False) -> bool:
    """Safely mark an in-progress attempt as submitted/timed_out and grade it on the server."""
    if attempt.status != "in_progress":
        return False
    now = utc_now()
    attempt.status = "timed_out" if (timed_out or now > attempt.expires_at) else "submitted"
    attempt.submitted_at = now
    db.session.commit()
    grade_attempt(attempt)
    log_activity(
        "EXAM_SUBMITTED",
        f"Attempt id={attempt.id} for test_id={attempt.test_id} marked {attempt.status}.",
        user_id=attempt.student_id,
    )
    return True


def _remaining_seconds(attempt: ExamAttempt) -> int:
    """Compute remaining seconds strictly from server UTC time."""
    return max(0, int((attempt.expires_at - utc_now()).total_seconds()))


@student_bp.route("/dashboard")
@login_required
@role_required("student")
def dashboard():
    now = utc_now()
    all_tests = _student_eligible_tests_query().all()
    attempts_by_test = {
        a.test_id: a for a in ExamAttempt.query.filter_by(student_id=current_user.id).all()
    }

    upcoming_tests = []
    live_tests = []
    completed_tests = []

    for test in all_tests:
        attempt = attempts_by_test.get(test.id)

        # Auto-finalize expired in-progress attempt when student visits dashboard
        if attempt and attempt.status == "in_progress" and now > attempt.expires_at:
            _finalize_attempt(attempt, timed_out=True)

        if attempt and attempt.status in {"submitted", "timed_out"}:
            completed_tests.append((test, attempt))
        elif test.status == "closed" or test.end_time < now:
            completed_tests.append((test, attempt))
        elif test.start_time > now:
            upcoming_tests.append((test, attempt))
        else:
            live_tests.append((test, attempt))

    stats = {
        "live": len(live_tests),
        "upcoming": len(upcoming_tests),
        "completed": len(completed_tests),
        "published_results": Result.query.filter_by(student_id=current_user.id, is_published=True).count(),
    }
    return render_template(
        "student/dashboard.html",
        stats=stats,
        live_tests=live_tests,
        upcoming_tests=upcoming_tests,
        completed_tests=completed_tests,
    )


@student_bp.route("/tests/<int:test_id>/instructions")
@login_required
@role_required("student")
def instructions(test_id):
    test = db.get_or_404(Test, test_id)
    if current_user.course_id and current_user.semester_id:
        if test.subject.course_id != current_user.course_id or test.subject.semester_id != current_user.semester_id:
            abort(403)

    now = utc_now()
    existing_attempt = ExamAttempt.query.filter_by(test_id=test.id, student_id=current_user.id).first()
    if existing_attempt:
        if existing_attempt.status == "in_progress":
            if now <= existing_attempt.expires_at:
                return redirect(url_for("student.take_exam", attempt_id=existing_attempt.id))
            _finalize_attempt(existing_attempt, timed_out=True)
        flash("You have already completed this exam.", "info")
        return redirect(url_for("student.dashboard"))

    if test.status != "published" or now < test.start_time or now > test.end_time:
        flash("This exam is not currently open for starting.", "warning")
        return redirect(url_for("student.dashboard"))

    return render_template("student/instructions.html", test=test, question_count=len(test.test_questions))


@student_bp.route("/tests/<int:test_id>/start", methods=["POST"])
@login_required
@role_required("student")
def start_exam(test_id):
    test = db.get_or_404(Test, test_id)
    if current_user.course_id and current_user.semester_id:
        if test.subject.course_id != current_user.course_id or test.subject.semester_id != current_user.semester_id:
            abort(403)

    if request.form.get("confirm_start") != "on":
        flash("Please confirm that you have read the exam instructions before starting.", "warning")
        return redirect(url_for("student.instructions", test_id=test.id))

    now = utc_now()
    existing = ExamAttempt.query.filter_by(test_id=test.id, student_id=current_user.id).first()
    if existing:
        if existing.status == "in_progress" and now <= existing.expires_at:
            return redirect(url_for("student.take_exam", attempt_id=existing.id))
        if existing.status == "in_progress":
            _finalize_attempt(existing, timed_out=True)
        flash("Only one attempt is allowed per test.", "warning")
        return redirect(url_for("student.dashboard"))

    if test.status != "published" or now < test.start_time or now > test.end_time:
        flash("Cannot start exam outside its scheduled window.", "danger")
        return redirect(url_for("student.dashboard"))

    if not test.test_questions:
        flash("This test has no questions configured.", "danger")
        return redirect(url_for("student.dashboard"))

    # Shuffle question order and per-question option order for this attempt
    q_ids = [tq.id for tq in test.test_questions]
    random.shuffle(q_ids)

    option_orders = {}
    for q_id in q_ids:
        opts = ["A", "B", "C", "D"]
        random.shuffle(opts)
        option_orders[str(q_id)] = opts

    expires_at = min(now + timedelta(minutes=test.duration_minutes), test.end_time)

    attempt = ExamAttempt(
        test_id=test.id,
        student_id=current_user.id,
        started_at=now,
        expires_at=expires_at,
        status="in_progress",
        question_order_json=json.dumps(q_ids),
        option_orders_json=json.dumps(option_orders),
    )

    try:
        db.session.add(attempt)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        existing = ExamAttempt.query.filter_by(test_id=test.id, student_id=current_user.id).first()
        if existing and existing.status == "in_progress":
            return redirect(url_for("student.take_exam", attempt_id=existing.id))
        flash("Only one attempt is allowed per test.", "warning")
        return redirect(url_for("student.dashboard"))

    log_activity("EXAM_STARTED", f"Started attempt id={attempt.id} for test_id={test.id}")
    return redirect(url_for("student.take_exam", attempt_id=attempt.id))


@student_bp.route("/attempts/<int:attempt_id>/exam")
@login_required
@role_required("student")
def take_exam(attempt_id):
    attempt = db.get_or_404(ExamAttempt, attempt_id)
    if attempt.student_id != current_user.id:
        abort(403)

    if attempt.status != "in_progress":
        flash("This exam attempt has already been submitted.", "info")
        return redirect(url_for("student.dashboard"))

    remaining = _remaining_seconds(attempt)
    if remaining <= 0:
        _finalize_attempt(attempt, timed_out=True)
        flash("Exam time has expired. Your attempt was automatically submitted.", "warning")
        return redirect(url_for("student.dashboard"))

    # Build ordered questions WITHOUT exposing correct_option_snapshot
    q_order = json.loads(attempt.question_order_json or "[]")
    opt_orders = json.loads(attempt.option_orders_json or "{}")
    tq_map = {tq.id: tq for tq in attempt.test.test_questions}
    saved_map = {ans.test_question_id: ans for ans in attempt.answers}

    questions_payload = []
    for idx, tq_id in enumerate(q_order, start=1):
        tq = tq_map.get(tq_id)
        if not tq:
            continue
        raw_opts = {
            "A": tq.option_a_snapshot,
            "B": tq.option_b_snapshot,
            "C": tq.option_c_snapshot,
            "D": tq.option_d_snapshot,
        }
        order_for_q = opt_orders.get(str(tq_id), ["A", "B", "C", "D"])
        shuffled_options = [{"key": k, "text": raw_opts[k]} for k in order_for_q]
        saved = saved_map.get(tq_id)
        questions_payload.append(
            {
                "id": tq.id,
                "number": idx,
                "text": tq.question_text_snapshot,
                "marks": tq.marks_snapshot,
                "options": shuffled_options,
                "selected_option": saved.selected_option if saved else None,
                "marked_for_review": saved.is_marked_for_review if saved else False,
            }
        )

    return render_template(
        "student/exam.html",
        attempt=attempt,
        test=attempt.test,
        questions_payload=questions_payload,
        remaining_seconds=remaining,
    )


@student_bp.route("/attempts/<int:attempt_id>/autosave", methods=["POST"])
@login_required
@role_required("student")
def autosave_answer(attempt_id):
    attempt = db.get_or_404(ExamAttempt, attempt_id)
    if attempt.student_id != current_user.id:
        abort(403)

    if attempt.status != "in_progress":
        return jsonify({"ok": False, "expired": True, "redirect_url": url_for("student.dashboard")}), 400

    remaining = _remaining_seconds(attempt)
    if remaining <= 0:
        _finalize_attempt(attempt, timed_out=True)
        return jsonify({"ok": False, "expired": True, "redirect_url": url_for("student.dashboard")}), 400

    data = request.get_json(silent=True) or {}
    tq_id = data.get("test_question_id")
    selected = data.get("selected_option")
    marked = bool(data.get("marked_for_review", False))

    if selected in ("", None):
        selected = None
    elif selected not in {"A", "B", "C", "D"}:
        return jsonify({"ok": False, "error": "Invalid option."}), 400

    tq = TestQuestion.query.filter_by(id=tq_id, test_id=attempt.test_id).first()
    if not tq:
        return jsonify({"ok": False, "error": "Invalid question for this test."}), 400

    ans = StudentAnswer.query.filter_by(attempt_id=attempt.id, test_question_id=tq.id).first()
    if not ans:
        ans = StudentAnswer(
            attempt_id=attempt.id,
            test_question_id=tq.id,
            selected_option=selected,
            is_marked_for_review=marked,
        )
        db.session.add(ans)
    else:
        ans.selected_option = selected
        ans.is_marked_for_review = marked
    db.session.commit()

    return jsonify({"ok": True, "remaining_seconds": _remaining_seconds(attempt)})


@student_bp.route("/attempts/<int:attempt_id>/tab-switch", methods=["POST"])
@login_required
@role_required("student")
def record_tab_switch(attempt_id):
    attempt = db.get_or_404(ExamAttempt, attempt_id)
    if attempt.student_id != current_user.id:
        abort(403)

    if attempt.status == "in_progress":
        attempt.tab_switch_count += 1
        db.session.commit()

    return jsonify({"ok": True, "tab_switch_count": attempt.tab_switch_count})


@student_bp.route("/attempts/<int:attempt_id>/submit", methods=["POST"])
@login_required
@role_required("student")
def submit_exam(attempt_id):
    attempt = db.get_or_404(ExamAttempt, attempt_id)
    if attempt.student_id != current_user.id:
        abort(403)

    if attempt.status != "in_progress":
        flash("This exam has already been submitted.", "info")
        return redirect(url_for("student.dashboard"))

    timed_out = request.form.get("timed_out") == "1"
    _finalize_attempt(attempt, timed_out=timed_out)

    if attempt.status == "timed_out":
        flash("Time expired. Your exam was automatically submitted.", "warning")
    else:
        flash("Exam submitted successfully!", "success")
    return redirect(url_for("student.dashboard"))


@student_bp.route("/attempts/<int:attempt_id>/result")
@login_required
@role_required("student")
def view_result(attempt_id):
    attempt = db.get_or_404(ExamAttempt, attempt_id)
    if attempt.student_id != current_user.id:
        abort(403)

    if attempt.status == "in_progress":
        flash("Please submit your exam before viewing the result.", "warning")
        return redirect(url_for("student.take_exam", attempt_id=attempt.id))

    result = attempt.result or grade_attempt(attempt)
    is_published = bool(result.is_published or attempt.test.results_published)

    if not is_published:
        return render_template("student/result.html", attempt=attempt, test=attempt.test, result=None, is_published=False, breakdown=[])

    answers_by_tq = {a.test_question_id: a for a in attempt.answers}
    breakdown = []
    for idx, tq in enumerate(attempt.test.test_questions, start=1):
        ans = answers_by_tq.get(tq.id)
        selected = ans.selected_option if ans else None
        if not selected:
            q_marks = 0.0
            outcome = "unanswered"
        elif selected == tq.correct_option_snapshot:
            q_marks = float(tq.marks_snapshot)
            outcome = "correct"
        else:
            q_marks = -float(attempt.test.negative_marks_per_wrong) if attempt.test.negative_marking_enabled else 0.0
            outcome = "incorrect"

        breakdown.append(
            {
                "number": idx,
                "question_text": tq.question_text_snapshot,
                "options": {
                    "A": tq.option_a_snapshot,
                    "B": tq.option_b_snapshot,
                    "C": tq.option_c_snapshot,
                    "D": tq.option_d_snapshot,
                },
                "selected": selected,
                "correct": tq.correct_option_snapshot,
                "marks": q_marks,
                "max_marks": tq.marks_snapshot,
                "outcome": outcome,
            }
        )

    return render_template(
        "student/result.html",
        attempt=attempt,
        test=attempt.test,
        result=result,
        is_published=True,
        breakdown=breakdown,
    )
