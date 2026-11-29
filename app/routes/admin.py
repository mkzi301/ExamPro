from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.decorators import role_required
from app.extensions import db
from app.models import (
    ActivityLog,
    Course,
    ExamAttempt,
    Question,
    Semester,
    Subject,
    SystemSetting,
    Test,
    User,
)
from app.utils import is_valid_email, log_activity, validate_password_strength

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.route("/dashboard")
@login_required
@role_required("admin")
def dashboard():
    stats = {
        "total_users": User.query.count(),
        "pending_students": User.query.filter_by(role="student", status="pending").count(),
        "active_teachers": User.query.filter_by(role="teacher", status="active").count(),
        "active_students": User.query.filter_by(role="student", status="active").count(),
        "courses": Course.query.count(),
        "subjects": Subject.query.count(),
        "tests": Test.query.count(),
    }
    recent_logs = ActivityLog.query.order_by(ActivityLog.created_at.desc()).limit(8).all()
    pending_list = (
        User.query.filter_by(role="student", status="pending")
        .order_by(User.created_at.desc())
        .limit(5)
        .all()
    )
    return render_template(
        "admin/dashboard.html",
        stats=stats,
        recent_logs=recent_logs,
        pending_list=pending_list,
    )


@admin_bp.route("/users")
@login_required
@role_required("admin")
def users():
    role_filter = request.args.get("role", "").strip()
    status_filter = request.args.get("status", "").strip()
    search = request.args.get("q", "").strip()

    query = User.query
    if role_filter in {"admin", "teacher", "student"}:
        query = query.filter_by(role=role_filter)
    if status_filter in {"active", "pending", "blocked"}:
        query = query.filter_by(status=status_filter)
    if search:
        like_term = f"%{search}%"
        query = query.filter(db.or_(User.full_name.ilike(like_term), User.email.ilike(like_term)))

    user_list = query.order_by(User.created_at.desc()).all()
    courses = Course.query.order_by(Course.name).all()
    semesters = Semester.query.order_by(Semester.course_id, Semester.number).all()
    return render_template(
        "admin/users.html",
        users=user_list,
        courses=courses,
        semesters=semesters,
        role_filter=role_filter,
        status_filter=status_filter,
        search=search,
    )


@admin_bp.route("/users/create", methods=["POST"])
@login_required
@role_required("admin")
def create_user():
    full_name = request.form.get("full_name", "").strip()
    email = request.form.get("email", "").strip().lower()
    role = request.form.get("role", "").strip()
    password = request.form.get("password", "")
    enrollment_no = request.form.get("enrollment_no", "").strip()
    course_id = request.form.get("course_id", type=int)
    semester_id = request.form.get("semester_id", type=int)

    if len(full_name) < 2 or not is_valid_email(email):
        flash("Please provide a valid full name and email.", "danger")
        return redirect(url_for("admin.users"))

    if role not in {"admin", "teacher", "student"}:
        flash("Invalid role selected.", "danger")
        return redirect(url_for("admin.users"))

    if User.query.filter_by(email=email).first():
        flash("A user with this email already exists.", "danger")
        return redirect(url_for("admin.users"))

    strong, msg = validate_password_strength(password)
    if not strong:
        flash(msg, "danger")
        return redirect(url_for("admin.users"))

    new_user = User(
        full_name=full_name,
        email=email,
        role=role,
        status="active",
        enrollment_no=enrollment_no or None if role == "student" else None,
        course_id=course_id if role == "student" else None,
        semester_id=semester_id if role == "student" else None,
    )
    new_user.set_password(password)
    db.session.add(new_user)
    db.session.commit()

    log_activity("USER_CREATED", f"Admin created {role} account: {email}")
    flash(f"{role.capitalize()} account created for {full_name}.", "success")
    return redirect(url_for("admin.users"))


@admin_bp.route("/users/<int:user_id>/edit", methods=["GET", "POST"])
@login_required
@role_required("admin")
def edit_user(user_id):
    user = db.get_or_404(User, user_id)
    courses = Course.query.order_by(Course.name).all()
    semesters = Semester.query.order_by(Semester.course_id, Semester.number).all()

    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        status = request.form.get("status", "").strip()
        enrollment_no = request.form.get("enrollment_no", "").strip()
        course_id = request.form.get("course_id", type=int)
        semester_id = request.form.get("semester_id", type=int)
        new_password = request.form.get("new_password", "")

        if len(full_name) < 2 or not is_valid_email(email):
            flash("Please provide a valid name and email.", "danger")
            return render_template("admin/edit_user.html", user=user, courses=courses, semesters=semesters)

        existing = User.query.filter(User.email == email, User.id != user.id).first()
        if existing:
            flash("Another user already uses that email.", "danger")
            return render_template("admin/edit_user.html", user=user, courses=courses, semesters=semesters)

        if user.id == current_user.id and status != "active":
            flash("You cannot block or deactivate your own admin account.", "danger")
            return render_template("admin/edit_user.html", user=user, courses=courses, semesters=semesters)

        if status in {"active", "pending", "blocked"}:
            user.status = status

        if new_password:
            strong, msg = validate_password_strength(new_password)
            if not strong:
                flash(msg, "danger")
                return render_template("admin/edit_user.html", user=user, courses=courses, semesters=semesters)
            user.set_password(new_password)

        user.full_name = full_name
        user.email = email
        if user.role == "student":
            user.enrollment_no = enrollment_no or None
            user.course_id = course_id
            user.semester_id = semester_id

        db.session.commit()
        log_activity("USER_UPDATED", f"Updated user {user.email} (status={user.status})")
        flash("User details updated.", "success")
        return redirect(url_for("admin.users"))

    return render_template("admin/edit_user.html", user=user, courses=courses, semesters=semesters)


@admin_bp.route("/users/<int:user_id>/toggle-status", methods=["POST"])
@login_required
@role_required("admin")
def toggle_user_status(user_id):
    user = db.get_or_404(User, user_id)
    if user.id == current_user.id:
        flash("You cannot block your own account.", "danger")
        return redirect(url_for("admin.users"))

    user.status = "blocked" if user.status == "active" else "active"
    db.session.commit()
    log_activity("USER_STATUS_CHANGED", f"Set {user.email} status to {user.status}")
    flash(f"{user.full_name} is now {user.status}.", "info")
    return redirect(url_for("admin.users"))


@admin_bp.route("/users/<int:user_id>/delete", methods=["POST"])
@login_required
@role_required("admin")
def delete_user(user_id):
    user = db.get_or_404(User, user_id)
    if user.id == current_user.id:
        flash("You cannot delete your own account.", "danger")
        return redirect(url_for("admin.users"))

    has_attempts = ExamAttempt.query.filter_by(student_id=user.id).first() is not None
    has_tests = Test.query.filter_by(created_by=user.id).first() is not None
    has_questions = Question.query.filter_by(created_by=user.id).first() is not None
    has_subjects = Subject.query.filter_by(teacher_id=user.id).first() is not None

    if has_attempts or has_tests or has_questions or has_subjects:
        flash(
            "Cannot delete this user because they have linked exams, questions, subjects, or attempts. Block the account instead.",
            "warning",
        )
        return redirect(url_for("admin.users"))

    email = user.email
    db.session.delete(user)
    db.session.commit()
    log_activity("USER_DELETED", f"Deleted user {email}")
    flash(f"User {email} deleted.", "success")
    return redirect(url_for("admin.users"))


@admin_bp.route("/approvals")
@login_required
@role_required("admin")
def approvals():
    pending_students = (
        User.query.filter_by(role="student", status="pending")
        .order_by(User.created_at.asc())
        .all()
    )
    return render_template("admin/approvals.html", pending_students=pending_students)


@admin_bp.route("/approvals/<int:user_id>/approve", methods=["POST"])
@login_required
@role_required("admin")
def approve_student(user_id):
    student = db.get_or_404(User, user_id)
    if student.role != "student":
        flash("Only student registrations can be approved here.", "danger")
        return redirect(url_for("admin.approvals"))

    student.status = "active"
    db.session.commit()
    log_activity("STUDENT_APPROVED", f"Approved student {student.email}")
    flash(f"Approved student {student.full_name}.", "success")
    return redirect(url_for("admin.approvals"))


@admin_bp.route("/approvals/<int:user_id>/reject", methods=["POST"])
@login_required
@role_required("admin")
def reject_student(user_id):
    student = db.get_or_404(User, user_id)
    if student.role != "student" or student.status != "pending":
        flash("Only pending student registrations can be rejected.", "danger")
        return redirect(url_for("admin.approvals"))

    email = student.email
    db.session.delete(student)
    db.session.commit()
    log_activity("STUDENT_REJECTED", f"Rejected and removed pending registration {email}")
    flash(f"Rejected registration for {email}.", "info")
    return redirect(url_for("admin.approvals"))


@admin_bp.route("/academics")
@login_required
@role_required("admin")
def academics():
    courses = Course.query.order_by(Course.name).all()
    semesters = Semester.query.order_by(Semester.course_id, Semester.number).all()
    subjects = Subject.query.order_by(Subject.code).all()
    teachers = User.query.filter_by(role="teacher", status="active").order_by(User.full_name).all()
    return render_template(
        "admin/academics.html",
        courses=courses,
        semesters=semesters,
        subjects=subjects,
        teachers=teachers,
    )


@admin_bp.route("/courses/create", methods=["POST"])
@login_required
@role_required("admin")
def create_course():
    name = request.form.get("name", "").strip()
    code = request.form.get("code", "").strip().upper()
    if not name or not code:
        flash("Course name and code are required.", "danger")
        return redirect(url_for("admin.academics"))
    if Course.query.filter_by(code=code).first():
        flash("Course code already exists.", "danger")
        return redirect(url_for("admin.academics"))

    db.session.add(Course(name=name, code=code))
    db.session.commit()
    log_activity("COURSE_CREATED", f"Created course {code} - {name}")
    flash("Course added.", "success")
    return redirect(url_for("admin.academics"))


@admin_bp.route("/courses/<int:course_id>/delete", methods=["POST"])
@login_required
@role_required("admin")
def delete_course(course_id):
    course = db.get_or_404(Course, course_id)
    if course.semesters or course.subjects or course.students:
        flash("Cannot delete course with linked semesters, subjects, or students.", "warning")
        return redirect(url_for("admin.academics"))
    code = course.code
    db.session.delete(course)
    db.session.commit()
    log_activity("COURSE_DELETED", f"Deleted course {code}")
    flash("Course deleted.", "info")
    return redirect(url_for("admin.academics"))


@admin_bp.route("/semesters/create", methods=["POST"])
@login_required
@role_required("admin")
def create_semester():
    course_id = request.form.get("course_id", type=int)
    number = request.form.get("number", type=int)
    name = request.form.get("name", "").strip()
    if not course_id or not number or number < 1 or not name:
        flash("Course, semester number, and name are required.", "danger")
        return redirect(url_for("admin.academics"))

    if Semester.query.filter_by(course_id=course_id, number=number).first():
        flash("This semester number already exists for the selected course.", "danger")
        return redirect(url_for("admin.academics"))

    db.session.add(Semester(course_id=course_id, number=number, name=name))
    db.session.commit()
    log_activity("SEMESTER_CREATED", f"Created {name} for course_id={course_id}")
    flash("Semester added.", "success")
    return redirect(url_for("admin.academics"))


@admin_bp.route("/semesters/<int:semester_id>/delete", methods=["POST"])
@login_required
@role_required("admin")
def delete_semester(semester_id):
    semester = db.get_or_404(Semester, semester_id)
    if semester.subjects or semester.students:
        flash("Cannot delete semester with linked subjects or students.", "warning")
        return redirect(url_for("admin.academics"))
    db.session.delete(semester)
    db.session.commit()
    log_activity("SEMESTER_DELETED", f"Deleted semester id={semester_id}")
    flash("Semester deleted.", "info")
    return redirect(url_for("admin.academics"))


@admin_bp.route("/subjects/create", methods=["POST"])
@login_required
@role_required("admin")
def create_subject():
    name = request.form.get("name", "").strip()
    code = request.form.get("code", "").strip().upper()
    course_id = request.form.get("course_id", type=int)
    semester_id = request.form.get("semester_id", type=int)
    teacher_id = request.form.get("teacher_id", type=int)

    semester = db.session.get(Semester, semester_id) if semester_id else None
    if not name or not code or not course_id or not semester or semester.course_id != course_id:
        flash("Valid subject name, code, course, and matching semester are required.", "danger")
        return redirect(url_for("admin.academics"))

    if Subject.query.filter_by(code=code).first():
        flash("Subject code already exists.", "danger")
        return redirect(url_for("admin.academics"))

    db.session.add(
        Subject(
            name=name,
            code=code,
            course_id=course_id,
            semester_id=semester_id,
            teacher_id=teacher_id or None,
        )
    )
    db.session.commit()
    log_activity("SUBJECT_CREATED", f"Created subject {code} - {name}")
    flash("Subject added.", "success")
    return redirect(url_for("admin.academics"))


@admin_bp.route("/subjects/<int:subject_id>/delete", methods=["POST"])
@login_required
@role_required("admin")
def delete_subject(subject_id):
    subject = db.get_or_404(Subject, subject_id)
    if subject.questions or subject.tests:
        flash("Cannot delete subject with linked questions or tests.", "warning")
        return redirect(url_for("admin.academics"))
    code = subject.code
    db.session.delete(subject)
    db.session.commit()
    log_activity("SUBJECT_DELETED", f"Deleted subject {code}")
    flash("Subject deleted.", "info")
    return redirect(url_for("admin.academics"))


@admin_bp.route("/settings", methods=["GET", "POST"])
@login_required
@role_required("admin")
def settings():
    instr_row = SystemSetting.query.filter_by(key="default_exam_instructions").first()
    timeout_row = SystemSetting.query.filter_by(key="session_timeout_minutes").first()

    if request.method == "POST":
        instructions = request.form.get("default_exam_instructions", "").strip()
        timeout_val = request.form.get("session_timeout_minutes", type=int)

        if not timeout_val or timeout_val < 5 or timeout_val > 240:
            flash("Session timeout must be between 5 and 240 minutes.", "danger")
            return render_template(
                "admin/settings.html",
                default_instructions=instructions,
                session_timeout=timeout_val or 30,
            )

        if not instr_row:
            instr_row = SystemSetting(key="default_exam_instructions", value=instructions)
            db.session.add(instr_row)
        else:
            instr_row.value = instructions

        if not timeout_row:
            timeout_row = SystemSetting(key="session_timeout_minutes", value=str(timeout_val))
            db.session.add(timeout_row)
        else:
            timeout_row.value = str(timeout_val)

        db.session.commit()
        log_activity("SETTINGS_UPDATED", f"Session timeout set to {timeout_val} min")
        flash("System settings saved.", "success")
        return redirect(url_for("admin.settings"))

    return render_template(
        "admin/settings.html",
        default_instructions=instr_row.value if instr_row else "",
        session_timeout=int(timeout_row.value) if timeout_row and timeout_row.value.isdigit() else 30,
    )


@admin_bp.route("/logs")
@login_required
@role_required("admin")
def logs():
    log_entries = ActivityLog.query.order_by(ActivityLog.created_at.desc()).limit(100).all()
    return render_template("admin/logs.html", logs=log_entries)

