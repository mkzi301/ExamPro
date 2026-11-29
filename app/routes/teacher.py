import csv
import io
import random
from datetime import datetime

from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.decorators import role_required
from app.extensions import db
from app.grading import grade_attempt
from app.models import ExamAttempt, Question, Result, Subject, SystemSetting, Test, TestQuestion, utc_now
from app.utils import log_activity


def _sync_question_to_unattempted_tests(question: Question) -> int:
    """Sync edits of a bank Question to draft/published tests that have ZERO student attempts."""
    updated_tests = 0
    tqs = TestQuestion.query.filter_by(question_id=question.id).all()
    touched_tests = set()
    for tq in tqs:
        test = tq.test
        if test.status in {"draft", "published"} and len(test.attempts) == 0:
            tq.question_text_snapshot = question.question_text
            tq.option_a_snapshot = question.option_a
            tq.option_b_snapshot = question.option_b
            tq.option_c_snapshot = question.option_c
            tq.option_d_snapshot = question.option_d
            tq.correct_option_snapshot = question.correct_option
            tq.marks_snapshot = question.marks
            touched_tests.add(test)
    for test in touched_tests:
        if test.status == "published":
            test.total_marks = sum(item.marks_snapshot for item in test.test_questions)
        updated_tests += 1
    return updated_tests


def _remove_question_from_unattempted_tests(question: Question) -> int:
    """Remove deactivated/deleted Question from tests with ZERO attempts; preserve historical tests."""
    removed_count = 0
    tqs = TestQuestion.query.filter_by(question_id=question.id).all()
    touched_tests = set()
    for tq in tqs:
        test = tq.test
        if test.status in {"draft", "published"} and len(test.attempts) == 0:
            db.session.delete(tq)
            touched_tests.add(test)
            removed_count += 1
        else:
            # Detach FK so historical snapshot remains intact even if bank question is deleted
            tq.question_id = None

    db.session.flush()
    for test in touched_tests:
        remaining = TestQuestion.query.filter_by(test_id=test.id).order_by(TestQuestion.order_index).all()
        for idx, item in enumerate(remaining, start=1):
            item.order_index = idx
        if test.status == "published":
            if not remaining:
                test.status = "draft"
            else:
                test.total_marks = sum(item.marks_snapshot for item in remaining)
    return removed_count

teacher_bp = Blueprint("teacher", __name__, url_prefix="/teacher")


def _teacher_subjects():
    """Return subjects assigned to the current teacher."""
    return Subject.query.filter_by(teacher_id=current_user.id).order_by(Subject.code).all()


def _require_assigned_subject(subject_id: int) -> Subject:
    subject = db.get_or_404(Subject, subject_id)
    if subject.teacher_id != current_user.id:
        abort(403)
    return subject


def _require_owned_question(question_id: int) -> Question:
    q = db.get_or_404(Question, question_id)
    if q.created_by != current_user.id or q.subject.teacher_id != current_user.id:
        abort(403)
    return q


def _require_owned_test(test_id: int) -> Test:
    test = db.get_or_404(Test, test_id)
    if test.created_by != current_user.id or test.subject.teacher_id != current_user.id:
        abort(403)
    return test


def _parse_datetime_local(value: str) -> datetime | None:
    if not value:
        return None
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(value.strip(), fmt)
        except ValueError:
            continue
    return None


@teacher_bp.route("/dashboard")
@login_required
@role_required("teacher")
def dashboard():
    subjects = _teacher_subjects()
    subject_ids = [s.id for s in subjects]
    active_questions = (
        Question.query.filter(Question.subject_id.in_(subject_ids), Question.is_active.is_(True)).count()
        if subject_ids
        else 0
    )
    tests = Test.query.filter_by(created_by=current_user.id).order_by(Test.created_at.desc()).all()
    stats = {
        "subjects": len(subjects),
        "questions": active_questions,
        "tests": len(tests),
        "published_tests": sum(1 for t in tests if t.status == "published"),
    }
    return render_template("teacher/dashboard.html", stats=stats, subjects=subjects, recent_tests=tests[:5])


# -------------------- QUESTION BANK --------------------

@teacher_bp.route("/questions")
@login_required
@role_required("teacher")
def questions():
    subjects = _teacher_subjects()
    subject_ids = [s.id for s in subjects]

    subject_filter = request.args.get("subject_id", type=int)
    difficulty_filter = request.args.get("difficulty", "").strip().lower()
    status_filter = request.args.get("status", "active").strip().lower()
    search = request.args.get("q", "").strip()

    query = Question.query.filter(
        Question.subject_id.in_(subject_ids) if subject_ids else False,
        Question.created_by == current_user.id,
    )
    if subject_filter and subject_filter in subject_ids:
        query = query.filter_by(subject_id=subject_filter)
    if difficulty_filter in {"easy", "medium", "hard"}:
        query = query.filter_by(difficulty=difficulty_filter)
    if status_filter == "active":
        query = query.filter_by(is_active=True)
    elif status_filter == "inactive":
        query = query.filter_by(is_active=False)
    if search:
        query = query.filter(Question.question_text.ilike(f"%{search}%"))

    question_list = query.order_by(Question.created_at.desc()).all()
    return render_template(
        "teacher/questions.html",
        questions=question_list,
        subjects=subjects,
        subject_filter=subject_filter,
        difficulty_filter=difficulty_filter,
        status_filter=status_filter,
        search=search,
    )


def _validate_question_form(form, subject_ids):
    subject_id = form.get("subject_id", type=int)
    question_text = form.get("question_text", "").strip()
    option_a = form.get("option_a", "").strip()
    option_b = form.get("option_b", "").strip()
    option_c = form.get("option_c", "").strip()
    option_d = form.get("option_d", "").strip()
    correct_option = form.get("correct_option", "").strip().upper()
    marks = form.get("marks", type=float)
    difficulty = form.get("difficulty", "").strip().lower()

    if not subject_id or subject_id not in subject_ids:
        return None, "Please select an assigned subject."
    if not question_text or not all([option_a, option_b, option_c, option_d]):
        return None, "Question text and all four options (A, B, C, D) are required."
    if correct_option not in {"A", "B", "C", "D"}:
        return None, "Correct option must be A, B, C, or D."
    if marks is None or marks <= 0:
        return None, "Marks must be greater than 0."
    if difficulty not in {"easy", "medium", "hard"}:
        return None, "Difficulty must be Easy, Medium, or Hard."

    return {
        "subject_id": subject_id,
        "question_text": question_text,
        "option_a": option_a,
        "option_b": option_b,
        "option_c": option_c,
        "option_d": option_d,
        "correct_option": correct_option,
        "marks": marks,
        "difficulty": difficulty,
    }, None


@teacher_bp.route("/questions/add", methods=["GET", "POST"])
@login_required
@role_required("teacher")
def add_question():
    subjects = _teacher_subjects()
    subject_ids = [s.id for s in subjects]

    if request.method == "POST":
        data, err = _validate_question_form(request.form, subject_ids)
        if err:
            flash(err, "danger")
            return render_template("teacher/question_form.html", subjects=subjects, question=None, form_data=request.form)

        q = Question(created_by=current_user.id, **data)
        db.session.add(q)
        db.session.commit()
        log_activity("QUESTION_CREATED", f"Added question id={q.id} to subject_id={q.subject_id}")
        flash("Question added to Question Bank.", "success")
        return redirect(url_for("teacher.questions"))

    return render_template("teacher/question_form.html", subjects=subjects, question=None, form_data={})


@teacher_bp.route("/questions/<int:question_id>/edit", methods=["GET", "POST"])
@login_required
@role_required("teacher")
def edit_question(question_id):
    q = _require_owned_question(question_id)
    subjects = _teacher_subjects()
    subject_ids = [s.id for s in subjects]

    if request.method == "POST":
        data, err = _validate_question_form(request.form, subject_ids)
        if err:
            flash(err, "danger")
            return render_template("teacher/question_form.html", subjects=subjects, question=q, form_data=request.form)

        for key, val in data.items():
            setattr(q, key, val)
        synced = _sync_question_to_unattempted_tests(q)
        db.session.commit()
        log_activity("QUESTION_UPDATED", f"Updated question id={q.id} (synced {synced} unattempted test(s))")
        flash("Question updated and synced to unattempted tests. Tests with existing attempts remain unchanged.", "success")
        return redirect(url_for("teacher.questions"))

    return render_template("teacher/question_form.html", subjects=subjects, question=q, form_data={})


@teacher_bp.route("/questions/<int:question_id>/toggle", methods=["POST"])
@login_required
@role_required("teacher")
def toggle_question(question_id):
    q = _require_owned_question(question_id)
    q.is_active = not q.is_active
    if not q.is_active:
        _remove_question_from_unattempted_tests(q)
    db.session.commit()
    state = "activated" if q.is_active else "deactivated"
    log_activity("QUESTION_TOGGLED", f"Question id={q.id} {state}")
    flash(f"Question {state}.", "info")
    return redirect(url_for("teacher.questions"))


@teacher_bp.route("/questions/<int:question_id>/delete", methods=["POST"])
@login_required
@role_required("teacher")
def delete_question(question_id):
    q = _require_owned_question(question_id)
    _remove_question_from_unattempted_tests(q)
    db.session.delete(q)
    db.session.commit()
    log_activity("QUESTION_DELETED", f"Deleted question id={question_id}")
    flash("Question deleted from Question Bank and removed from unattempted tests.", "info")
    return redirect(url_for("teacher.questions"))


@teacher_bp.route("/questions/sample-csv")
@login_required
@role_required("teacher")
def download_sample_csv():
    subjects = _teacher_subjects()
    sample_code = subjects[0].code if subjects else "MCA101"
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        ["subject_code", "question_text", "option_a", "option_b", "option_c", "option_d", "correct_option", "marks", "difficulty"]
    )
    writer.writerow(
        [sample_code, "Which keyword defines a function in Python?", "func", "def", "function", "lambda", "B", "2", "easy"]
    )
    writer.writerow(
        [sample_code, "Which SQL clause filters grouped rows?", "WHERE", "ORDER BY", "HAVING", "GROUP BY", "C", "2", "medium"]
    )
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=exampro_sample_questions.csv"},
    )


@teacher_bp.route("/questions/import", methods=["GET", "POST"])
@login_required
@role_required("teacher")
def import_questions_csv():
    subjects = _teacher_subjects()
    subject_by_code = {s.code.upper(): s for s in subjects}
    errors = []

    if request.method == "POST":
        file = request.files.get("csv_file")
        if not file or not file.filename.lower().endswith(".csv"):
            flash("Please upload a valid .csv file.", "danger")
            return render_template("teacher/import_csv.html", subjects=subjects, errors=errors)

        try:
            content = file.read().decode("utf-8-sig")
        except UnicodeDecodeError:
            flash("CSV file must be UTF-8 encoded.", "danger")
            return render_template("teacher/import_csv.html", subjects=subjects, errors=errors)

        reader = csv.DictReader(io.StringIO(content))
        expected_cols = {
            "subject_code",
            "question_text",
            "option_a",
            "option_b",
            "option_c",
            "option_d",
            "correct_option",
            "marks",
            "difficulty",
        }
        if not reader.fieldnames or not expected_cols.issubset({c.strip() for c in reader.fieldnames}):
            flash("CSV is missing required columns. Download the sample CSV for the exact format.", "danger")
            return render_template("teacher/import_csv.html", subjects=subjects, errors=errors)

        to_insert = []
        for row_num, row in enumerate(reader, start=2):
            subj_code = (row.get("subject_code") or "").strip().upper()
            q_text = (row.get("question_text") or "").strip()
            opt_a = (row.get("option_a") or "").strip()
            opt_b = (row.get("option_b") or "").strip()
            opt_c = (row.get("option_c") or "").strip()
            opt_d = (row.get("option_d") or "").strip()
            correct = (row.get("correct_option") or "").strip().upper()
            marks_raw = (row.get("marks") or "").strip()
            diff = (row.get("difficulty") or "").strip().lower()

            if subj_code not in subject_by_code:
                errors.append(f"Row {row_num}: Subject code '{subj_code}' is invalid or not assigned to you.")
                continue
            if not q_text or not all([opt_a, opt_b, opt_c, opt_d]):
                errors.append(f"Row {row_num}: Question text and all four options are required.")
                continue
            if correct not in {"A", "B", "C", "D"}:
                errors.append(f"Row {row_num}: correct_option must be A, B, C, or D.")
                continue
            try:
                marks = float(marks_raw)
                if marks <= 0:
                    raise ValueError
            except ValueError:
                errors.append(f"Row {row_num}: marks '{marks_raw}' must be a positive number.")
                continue
            if diff not in {"easy", "medium", "hard"}:
                errors.append(f"Row {row_num}: difficulty '{diff}' must be easy, medium, or hard.")
                continue

            to_insert.append(
                Question(
                    subject_id=subject_by_code[subj_code].id,
                    created_by=current_user.id,
                    question_text=q_text,
                    option_a=opt_a,
                    option_b=opt_b,
                    option_c=opt_c,
                    option_d=opt_d,
                    correct_option=correct,
                    marks=marks,
                    difficulty=diff,
                )
            )

        if errors:
            flash(f"Import aborted with {len(errors)} validation error(s). Please fix and re-upload.", "danger")
            return render_template("teacher/import_csv.html", subjects=subjects, errors=errors)

        if not to_insert:
            flash("No question rows found in the CSV file.", "warning")
            return render_template("teacher/import_csv.html", subjects=subjects, errors=errors)

        db.session.add_all(to_insert)
        db.session.commit()
        log_activity("QUESTIONS_CSV_IMPORTED", f"Imported {len(to_insert)} questions via CSV")
        flash(f"Successfully imported {len(to_insert)} question(s).", "success")
        return redirect(url_for("teacher.questions"))

    return render_template("teacher/import_csv.html", subjects=subjects, errors=errors)


# -------------------- TESTS & SCHEDULING --------------------

@teacher_bp.route("/tests")
@login_required
@role_required("teacher")
def tests():
    test_list = Test.query.filter_by(created_by=current_user.id).order_by(Test.created_at.desc()).all()
    now = utc_now()
    return render_template("teacher/tests.html", tests=test_list, now=now)


@teacher_bp.route("/tests/create", methods=["GET", "POST"])
@login_required
@role_required("teacher")
def create_test():
    subjects = _teacher_subjects()
    subject_ids = [s.id for s in subjects]
    default_instr_row = SystemSetting.query.filter_by(key="default_exam_instructions").first()
    default_instructions = default_instr_row.value if default_instr_row else ""

    if request.method == "POST":
        title = request.form.get("title", "").strip()
        subject_id = request.form.get("subject_id", type=int)
        duration_minutes = request.form.get("duration_minutes", type=int)
        total_marks = request.form.get("total_marks", type=float)
        negative_enabled = request.form.get("negative_marking_enabled") == "on"
        negative_marks = request.form.get("negative_marks_per_wrong", type=float) or 0.0
        start_time = _parse_datetime_local(request.form.get("start_time", ""))
        end_time = _parse_datetime_local(request.form.get("end_time", ""))
        instructions = request.form.get("instructions", "").strip()

        if not title or not subject_id or subject_id not in subject_ids:
            flash("Test title and an assigned subject are required.", "danger")
            return render_template("teacher/test_form.html", subjects=subjects, test=None, default_instructions=instructions)

        if not duration_minutes or duration_minutes <= 0:
            flash("Duration must be greater than 0 minutes.", "danger")
            return render_template("teacher/test_form.html", subjects=subjects, test=None, default_instructions=instructions)

        if total_marks is None or total_marks <= 0:
            flash("Total marks must be greater than 0.", "danger")
            return render_template("teacher/test_form.html", subjects=subjects, test=None, default_instructions=instructions)

        if negative_enabled and negative_marks <= 0:
            flash("Negative marks per wrong answer must be greater than 0 when negative marking is enabled.", "danger")
            return render_template("teacher/test_form.html", subjects=subjects, test=None, default_instructions=instructions)

        if not start_time or not end_time or end_time <= start_time:
            flash("Please provide a valid schedule where End Time is after Start Time.", "danger")
            return render_template("teacher/test_form.html", subjects=subjects, test=None, default_instructions=instructions)

        test = Test(
            title=title,
            subject_id=subject_id,
            created_by=current_user.id,
            duration_minutes=duration_minutes,
            total_marks=total_marks,
            negative_marking_enabled=negative_enabled,
            negative_marks_per_wrong=negative_marks if negative_enabled else 0.0,
            start_time=start_time,
            end_time=end_time,
            instructions=instructions or default_instructions,
            status="draft",
        )
        db.session.add(test)
        db.session.commit()
        log_activity("TEST_CREATED", f"Created test '{test.title}' (id={test.id})")
        flash("Test created as Draft. Now select questions to attach.", "success")
        return redirect(url_for("teacher.manage_test_questions", test_id=test.id))

    return render_template("teacher/test_form.html", subjects=subjects, test=None, default_instructions=default_instructions)


@teacher_bp.route("/tests/<int:test_id>/questions", methods=["GET", "POST"])
@login_required
@role_required("teacher")
def manage_test_questions(test_id):
    test = _require_owned_test(test_id)
    existing_tqs = test.test_questions
    attached_source_ids = {tq.question_id for tq in existing_tqs if tq.question_id is not None}

    available_questions = (
        Question.query.filter_by(subject_id=test.subject_id, created_by=current_user.id, is_active=True)
        .order_by(Question.difficulty, Question.id)
        .all()
    )
    unattached_questions = [q for q in available_questions if q.id not in attached_source_ids]

    if request.method == "POST":
        if test.status == "closed" or len(test.attempts) > 0:
            flash("Cannot modify questions on a closed test or a test that already has student attempts.", "warning")
            return redirect(url_for("teacher.manage_test_questions", test_id=test.id))

        mode = request.form.get("mode", "")
        next_index = len(existing_tqs) + 1

        if mode == "manual":
            selected_ids = request.form.getlist("question_ids", type=int)
            if not selected_ids:
                flash("Select at least one question to add.", "warning")
                return redirect(url_for("teacher.manage_test_questions", test_id=test.id))

            added = 0
            for q in unattached_questions:
                if q.id in selected_ids:
                    db.session.add(_snapshot_question(test.id, q, next_index))
                    next_index += 1
                    added += 1
            db.session.flush()
            if test.status == "published":
                test.total_marks = sum(tq.marks_snapshot for tq in test.test_questions)
            db.session.commit()
            flash(f"Added {added} question(s) to test.", "success")
            return redirect(url_for("teacher.manage_test_questions", test_id=test.id))

        if mode == "random":
            counts = {
                "easy": max(0, request.form.get("easy_count", type=int) or 0),
                "medium": max(0, request.form.get("medium_count", type=int) or 0),
                "hard": max(0, request.form.get("hard_count", type=int) or 0),
            }
            if sum(counts.values()) == 0:
                flash("Enter at least 1 question count for random selection.", "warning")
                return redirect(url_for("teacher.manage_test_questions", test_id=test.id))

            by_diff = {"easy": [], "medium": [], "hard": []}
            for q in unattached_questions:
                by_diff[q.difficulty].append(q)

            for diff, req_count in counts.items():
                if req_count > len(by_diff[diff]):
                    flash(
                        f"Not enough active {diff} questions available (requested {req_count}, available {len(by_diff[diff])}).",
                        "danger",
                    )
                    return redirect(url_for("teacher.manage_test_questions", test_id=test.id))

            picked = []
            for diff, req_count in counts.items():
                if req_count > 0:
                    picked.extend(random.sample(by_diff[diff], req_count))

            for q in picked:
                db.session.add(_snapshot_question(test.id, q, next_index))
                next_index += 1
            db.session.flush()
            if test.status == "published":
                test.total_marks = sum(tq.marks_snapshot for tq in test.test_questions)
            db.session.commit()
            flash(f"Randomly added {len(picked)} question(s) to test.", "success")
            return redirect(url_for("teacher.manage_test_questions", test_id=test.id))

    selected_marks_sum = sum(tq.marks_snapshot for tq in existing_tqs)
    return render_template(
        "teacher/test_questions.html",
        test=test,
        test_questions=existing_tqs,
        available_questions=unattached_questions,
        selected_marks_sum=selected_marks_sum,
    )


def _snapshot_question(test_id: int, q: Question, order_index: int) -> TestQuestion:
    return TestQuestion(
        test_id=test_id,
        question_id=q.id,
        order_index=order_index,
        question_text_snapshot=q.question_text,
        option_a_snapshot=q.option_a,
        option_b_snapshot=q.option_b,
        option_c_snapshot=q.option_c,
        option_d_snapshot=q.option_d,
        correct_option_snapshot=q.correct_option,
        marks_snapshot=q.marks,
    )


@teacher_bp.route("/tests/<int:test_id>/questions/<int:tq_id>/remove", methods=["POST"])
@login_required
@role_required("teacher")
def remove_test_question(test_id, tq_id):
    test = _require_owned_test(test_id)
    if test.status == "closed" or len(test.attempts) > 0:
        flash("Cannot remove questions from a closed test or a test with existing student attempts.", "warning")
        return redirect(url_for("teacher.manage_test_questions", test_id=test.id))

    tq = TestQuestion.query.filter_by(id=tq_id, test_id=test.id).first_or_404()
    db.session.delete(tq)
    db.session.flush()
    remaining = TestQuestion.query.filter_by(test_id=test.id).order_by(TestQuestion.order_index).all()
    for idx, item in enumerate(remaining, start=1):
        item.order_index = idx
    if test.status == "published":
        if not remaining:
            test.status = "draft"
        else:
            test.total_marks = sum(item.marks_snapshot for item in remaining)
    db.session.commit()
    flash("Question removed from test.", "info")
    return redirect(url_for("teacher.manage_test_questions", test_id=test.id))


@teacher_bp.route("/tests/<int:test_id>/publish", methods=["POST"])
@login_required
@role_required("teacher")
def publish_test(test_id):
    test = _require_owned_test(test_id)
    if test.status != "draft":
        flash("Only draft tests can be published.", "warning")
        return redirect(url_for("teacher.tests"))

    if not test.test_questions:
        flash("Cannot publish a test with zero questions.", "danger")
        return redirect(url_for("teacher.manage_test_questions", test_id=test.id))

    selected_sum = sum(tq.marks_snapshot for tq in test.test_questions)
    if abs(selected_sum - test.total_marks) > 1e-6:
        flash(
            f"Selected question marks ({selected_sum}) must equal configured Total Marks ({test.total_marks}) before publishing.",
            "danger",
        )
        return redirect(url_for("teacher.manage_test_questions", test_id=test.id))

    test.status = "published"
    db.session.commit()
    log_activity("TEST_PUBLISHED", f"Published test '{test.title}' (id={test.id})")
    flash(f"Test '{test.title}' is now Published.", "success")
    return redirect(url_for("teacher.tests"))


@teacher_bp.route("/tests/<int:test_id>/close", methods=["POST"])
@login_required
@role_required("teacher")
def close_test(test_id):
    test = _require_owned_test(test_id)
    if test.status == "published":
        test.status = "closed"
        db.session.commit()
        log_activity("TEST_CLOSED", f"Closed test '{test.title}' (id={test.id})")
        flash(f"Test '{test.title}' closed.", "info")
    return redirect(url_for("teacher.tests"))


# -------------------- RESULTS & REVIEW --------------------

@teacher_bp.route("/results")
@login_required
@role_required("teacher")
def results():
    test_list = Test.query.filter_by(created_by=current_user.id).order_by(Test.created_at.desc()).all()
    test_rows = []
    for t in test_list:
        submitted_count = ExamAttempt.query.filter(
            ExamAttempt.test_id == t.id, ExamAttempt.status.in_(["submitted", "timed_out"])
        ).count()
        test_rows.append({"test": t, "submitted_count": submitted_count})
    return render_template("teacher/results.html", test_rows=test_rows)


@teacher_bp.route("/tests/<int:test_id>/results")
@login_required
@role_required("teacher")
def test_results(test_id):
    test = _require_owned_test(test_id)
    attempts = (
        ExamAttempt.query.filter(
            ExamAttempt.test_id == test.id,
            ExamAttempt.status.in_(["submitted", "timed_out"]),
        )
        .order_by(ExamAttempt.submitted_at.desc())
        .all()
    )
    rows = []
    for att in attempts:
        res = att.result or grade_attempt(att)
        rows.append({"attempt": att, "result": res})
    return render_template("teacher/test_results.html", test=test, rows=rows)


@teacher_bp.route("/tests/<int:test_id>/results/publish", methods=["POST"])
@login_required
@role_required("teacher")
def publish_results(test_id):
    test = _require_owned_test(test_id)
    test.results_published = True
    attempts = ExamAttempt.query.filter(
        ExamAttempt.test_id == test.id, ExamAttempt.status.in_(["submitted", "timed_out"])
    ).all()
    for att in attempts:
        res = att.result or grade_attempt(att)
        res.is_published = True
    db.session.commit()
    log_activity("RESULTS_PUBLISHED", f"Published results for test '{test.title}' (id={test.id})")
    flash(f"Results published for '{test.title}'.", "success")
    return redirect(url_for("teacher.test_results", test_id=test.id))


@teacher_bp.route("/tests/<int:test_id>/results/withhold", methods=["POST"])
@login_required
@role_required("teacher")
def withhold_results(test_id):
    test = _require_owned_test(test_id)
    test.results_published = False
    Result.query.filter_by(test_id=test.id).update({"is_published": False})
    db.session.commit()
    log_activity("RESULTS_WITHHELD", f"Withheld results for test '{test.title}' (id={test.id})")
    flash(f"Results withheld for '{test.title}'.", "info")
    return redirect(url_for("teacher.test_results", test_id=test.id))


@teacher_bp.route("/attempts/<int:attempt_id>/review")
@login_required
@role_required("teacher")
def review_attempt(attempt_id):
    attempt = db.get_or_404(ExamAttempt, attempt_id)
    if attempt.test.created_by != current_user.id or attempt.test.subject.teacher_id != current_user.id:
        abort(403)
    if attempt.status == "in_progress":
        flash("This attempt is still in progress.", "warning")
        return redirect(url_for("teacher.test_results", test_id=attempt.test_id))

    result = attempt.result or grade_attempt(attempt)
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
                "selected": selected,
                "correct": tq.correct_option_snapshot,
                "marks": q_marks,
                "max_marks": tq.marks_snapshot,
                "outcome": outcome,
            }
        )

    return render_template(
        "teacher/attempt_review.html",
        attempt=attempt,
        test=attempt.test,
        result=result,
        breakdown=breakdown,
    )
