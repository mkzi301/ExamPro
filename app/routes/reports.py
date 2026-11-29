import io
from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.analytics import compute_reports_data, compute_test_detail_analytics, get_filtered_tests, parse_date_range
from app.decorators import role_required
from app.extensions import db
from app.models import ExamAttempt, Result, Subject, Test, User, utc_now

reports_bp = Blueprint("reports", __name__, url_prefix="/reports")


def _extract_and_validate_filters(teacher_id: int | None):
    """Extract and validate query filters, enforcing teacher ownership on subject_id/test_id."""
    subject_id = request.args.get("subject_id", type=int)
    test_id = request.args.get("test_id", type=int)
    start_date_str = request.args.get("start_date", "").strip()
    end_date_str = request.args.get("end_date", "").strip()

    if teacher_id is not None:
        if subject_id:
            subj = db.get_or_404(Subject, subject_id)
            if subj.teacher_id != teacher_id:
                abort(403)
        if test_id:
            t = db.get_or_404(Test, test_id)
            if t.created_by != teacher_id:
                abort(403)

    start_dt, end_dt, date_err = parse_date_range(start_date_str, end_date_str)
    return subject_id, test_id, start_date_str, end_date_str, start_dt, end_dt, date_err


@reports_bp.route("/teacher")
@login_required
@role_required("teacher")
def teacher_reports():
    subject_id, test_id, start_str, end_str, start_dt, end_dt, date_err = _extract_and_validate_filters(
        current_user.id
    )
    if date_err:
        flash(date_err, "danger")
        start_dt = end_dt = None

    owned_subjects = Subject.query.filter_by(teacher_id=current_user.id).order_by(Subject.code).all()
    owned_tests = Test.query.filter_by(created_by=current_user.id).order_by(Test.start_time.desc()).all()
    filtered_tests = get_filtered_tests(current_user.id, subject_id, test_id, start_dt, end_dt)
    data = compute_reports_data(filtered_tests)

    selected_test = db.session.get(Test, test_id) if test_id else None
    detail = compute_test_detail_analytics(selected_test) if selected_test else None

    return render_template(
        "reports/teacher_reports.html",
        subjects=owned_subjects,
        all_tests=owned_tests,
        subject_id=subject_id,
        test_id=test_id,
        start_date=start_str,
        end_date=end_str,
        data=data,
        selected_test=selected_test,
        detail=detail,
    )


@reports_bp.route("/teacher/test/<int:test_id>")
@login_required
@role_required("teacher")
def teacher_test_detail(test_id):
    test = db.get_or_404(Test, test_id)
    if test.created_by != current_user.id:
        abort(403)
    detail = compute_test_detail_analytics(test)
    return render_template("reports/test_detail.html", test=test, detail=detail)


@reports_bp.route("/admin")
@login_required
@role_required("admin")
def admin_reports():
    subject_id, test_id, start_str, end_str, start_dt, end_dt, date_err = _extract_and_validate_filters(None)
    if date_err:
        flash(date_err, "danger")
        start_dt = end_dt = None

    subjects = Subject.query.order_by(Subject.code).all()
    all_tests = Test.query.order_by(Test.start_time.desc()).all()
    filtered_tests = get_filtered_tests(None, subject_id, test_id, start_dt, end_dt)
    data = compute_reports_data(filtered_tests)

    system_counts = {
        "students": User.query.filter_by(role="student", status="active").count(),
        "teachers": User.query.filter_by(role="teacher", status="active").count(),
        "subjects": Subject.query.count(),
        "tests": Test.query.count(),
        "attempts": ExamAttempt.query.filter(ExamAttempt.status.in_(["submitted", "timed_out"])).count(),
        "published_results": Result.query.filter_by(is_published=True).count(),
    }

    return render_template(
        "reports/admin_reports.html",
        subjects=subjects,
        all_tests=all_tests,
        subject_id=subject_id,
        test_id=test_id,
        start_date=start_str,
        end_date=end_str,
        data=data,
        system_counts=system_counts,
    )


@reports_bp.route("/export/pdf")
@login_required
@role_required("teacher", "admin")
def export_pdf():
    teacher_scope = current_user.id if current_user.role == "teacher" else None
    subject_id, test_id, start_str, end_str, start_dt, end_dt, date_err = _extract_and_validate_filters(teacher_scope)
    if date_err:
        return Response(date_err, status=400)

    tests = get_filtered_tests(teacher_scope, subject_id, test_id, start_dt, end_dt)
    data = compute_reports_data(tests)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), topMargin=30, bottomMargin=30)
    styles = getSampleStyleSheet()
    elements = [
        Paragraph("ExamPro — Performance & Analytics Report", styles["Title"]),
        Paragraph(
            f"Generated by: {current_user.full_name} ({current_user.role.capitalize()}) | "
            f"UTC: {utc_now().strftime('%Y-%m-%d %H:%M')} | "
            f"Filters: Test={test_id or 'All'}, Subject={subject_id or 'All'}, "
            f"Dates={start_str or 'Any'} to {end_str or 'Any'}",
            styles["Normal"],
        ),
        Spacer(1, 12),
    ]

    s = data["summary"]
    summary_table = Table(
        [
            ["Total Tests", "Attempts", "Published Results", "Avg Score", "Avg %", "Highest", "Lowest"],
            [
                s["total_tests"],
                s["total_attempts"],
                s["published_results"],
                s["avg_score"] if s["avg_score"] is not None else "-",
                f"{s['avg_percentage']}%" if s["avg_percentage"] is not None else "-",
                s["highest_score"] if s["highest_score"] is not None else "-",
                s["lowest_score"] if s["lowest_score"] is not None else "-",
            ],
        ],
        repeatRows=1,
    )
    summary_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#14284b")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("FONTSIZE", (0, 0), (-1, -1), 9),
            ]
        )
    )
    elements.extend([summary_table, Spacer(1, 16), Paragraph("Test-Wise Summary", styles["Heading2"])])

    test_table_data = [["Test", "Subject", "Eligible", "Attempts", "Published", "Pending", "Avg Score", "Avg %"]]
    for row in data["test_rows"]:
        test_table_data.append(
            [
                Paragraph(row["test"].title, styles["Normal"]),
                row["test"].subject.code,
                row["eligible_students"],
                row["total_attempts"],
                row["published_count"],
                row["pending_count"],
                row["avg_score"] if row["avg_score"] is not None else "-",
                f"{row['avg_percentage']}%" if row["avg_percentage"] is not None else "-",
            ]
        )
    t_table = Table(test_table_data, repeatRows=1, colWidths=[180, 70, 60, 60, 65, 60, 70, 65])
    t_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e3a6d")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    elements.append(t_table)
    doc.build(elements)

    return Response(
        buf.getvalue(),
        mimetype="application/pdf",
        headers={"Content-Disposition": "attachment; filename=exampro_report.pdf"},
    )


@reports_bp.route("/export/excel")
@login_required
@role_required("teacher", "admin")
def export_excel():
    teacher_scope = current_user.id if current_user.role == "teacher" else None
    subject_id, test_id, start_str, end_str, start_dt, end_dt, date_err = _extract_and_validate_filters(teacher_scope)
    if date_err:
        return Response(date_err, status=400)

    tests = get_filtered_tests(teacher_scope, subject_id, test_id, start_dt, end_dt)
    data = compute_reports_data(tests)

    wb = Workbook()
    header_fill = PatternFill(start_color="14284B", end_color="14284B", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)

    # Sheet 1: Summary
    ws_sum = wb.active
    ws_sum.title = "Summary"
    ws_sum.append(["Metric", "Value"])
    for cell in ws_sum[1]:
        cell.fill = header_fill
        cell.font = header_font
    s = data["summary"]
    for k, v in [
        ("Total Tests", s["total_tests"]),
        ("Total Attempts", s["total_attempts"]),
        ("Attempting Students", s["attempting_students"]),
        ("Published Results", s["published_results"]),
        ("Average Score", s["avg_score"] if s["avg_score"] is not None else "-"),
        ("Average Percentage", s["avg_percentage"] if s["avg_percentage"] is not None else "-"),
        ("Highest Score", s["highest_score"] if s["highest_score"] is not None else "-"),
        ("Lowest Score", s["lowest_score"] if s["lowest_score"] is not None else "-"),
    ]:
        ws_sum.append([k, v])

    # Sheet 2: Test Analytics
    ws_tests = wb.create_sheet("Test Analytics")
    ws_tests.append(
        ["Test Title", "Subject Code", "Eligible Students", "Total Attempts", "Submitted", "Timed Out", "Published", "Pending", "Avg Score", "Avg %"]
    )
    for cell in ws_tests[1]:
        cell.fill = header_fill
        cell.font = header_font
    for row in data["test_rows"]:
        ws_tests.append(
            [
                row["test"].title,
                row["test"].subject.code,
                row["eligible_students"],
                row["total_attempts"],
                row["submitted_count"],
                row["timed_out_count"],
                row["published_count"],
                row["pending_count"],
                row["avg_score"] if row["avg_score"] is not None else "-",
                row["avg_percentage"] if row["avg_percentage"] is not None else "-",
            ]
        )

    # Sheet 3: Student Performance (published results only)
    ws_students = wb.create_sheet("Student Performance")
    ws_students.append(["Student Name", "Email", "Enrollment No", "Published Tests", "Total Score", "Total Max", "Average %"])
    for cell in ws_students[1]:
        cell.fill = header_fill
        cell.font = header_font
    for sr in data["student_rows"]:
        ws_students.append(
            [
                sr["student"].full_name,
                sr["student"].email,
                sr["student"].enrollment_no or "-",
                sr["published_tests"],
                sr["total_score"],
                sr["total_max"],
                sr["avg_percentage"],
            ]
        )

    for ws in (ws_sum, ws_tests, ws_students):
        for col in ws.columns:
            max_len = max((len(str(c.value or "")) for c in col), default=10)
            ws.column_dimensions[col[0].column_letter].width = min(40, max_len + 4)

    out = io.BytesIO()
    wb.save(out)
    return Response(
        out.getvalue(),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=exampro_report.xlsx"},
    )

