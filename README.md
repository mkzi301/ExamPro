# ExamPro: Smart Online Examination

**ExamPro** is a role-based online examination portal built as an MCA mini project using **Python 3.12**, **Flask 3.x**, **SQLAlchemy ORM**, **Bootstrap 5**, **Chart.js**, **ReportLab**, and **openpyxl**.

---

## 1. Project Objectives
- Provide a clean, reliable, distraction-free web portal for conducting timed MCQ examinations.
- Support strict server-side role separation across **Admin**, **Teacher**, and **Student** accounts.
- Ensure exam integrity with server-authoritative timers, single-attempt enforcement, answer-key protection, and immutable question snapshots.
- Automate objective grading (with optional negative marking), controlled result publishing, and PDF/Excel reporting.

## 2. Main Features
- **Authentication & Security**: Student self-registration with admin approval, Werkzeug password hashing, CSRF protection, session inactivity timeout, and a local-demo token-based password reset flow.
- **Admin Management**: User CRUD, block/activate accounts, student registration approvals, Courses/Semesters/Subjects management, system settings, and activity logs.
- **Teacher Question Bank & Tests**: MCQ CRUD, CSV bulk import with row-level validation and sample CSV download, test scheduling, manual or random-by-difficulty selection, and immutable question snapshots.
- **Student Exam Interface**: Upcoming/Live/Completed exam lists, instructions confirmation, countdown timer, autosave, mark-for-review, question navigator, refresh/reconnect recovery, auto-submit on timeout, and tab-switch warnings.
- **Grading & Results**: Idempotent server-side grading, negative marking support, teacher submission review, publish/withhold controls, and student result view with question-wise feedback.
- **Reports & Analytics**: Teacher and Admin dashboards with filters (subject, test, date range), Chart.js visualizations, question-wise accuracy, tie-handled topper lists, and **PDF (ReportLab)** / **Excel (openpyxl)** exports.

## 3. User Roles & Responsibilities
| Role | Responsibilities |
|---|---|
| **Admin** | Approve/reject student registrations; create/edit/block/delete users; manage courses, semesters, and subjects; configure session timeout & default exam instructions; view activity logs and system-wide reports. |
| **Teacher** | Manage MCQ question bank (single & CSV bulk import); create & schedule tests; select questions manually or randomly; review student attempts; publish/withhold results; view analytics and export PDF/Excel reports. |
| **Student** | Self-register (pending admin approval); view upcoming, live, and completed exams; take timed exams with autosave and review flags; view published results and feedback. |

## 4. Technology Stack
- **Backend**: Python 3.12, Flask 3.x, Flask-Login, Flask-WTF (CSRF), Werkzeug
- **ORM & Database**: SQLAlchemy 2.0.x with SQLite (default for local development; `DATABASE_URL` configurable for MySQL 8)
- **Frontend**: HTML5, CSS3, JavaScript, Bootstrap 5, Bootstrap Icons, Chart.js
- **Exports & Testing**: ReportLab (PDF), openpyxl (Excel), pytest

## 5. Project Folder Structure
```text
mini project(mca)/
├── app/
│   ├── __init__.py          # App factory, session timeout, error handlers, blueprints
│   ├── extensions.py        # db, login_manager, csrf
│   ├── models.py            # SQLAlchemy models & constraints
│   ├── decorators.py        # @role_required access control
│   ├── utils.py             # Validators, token hashing, activity logger
│   ├── grading.py           # Idempotent server-side grading
│   ├── analytics.py         # Report aggregations, Chart.js & ranking logic
│   ├── routes/              # main, auth, admin, teacher, student, reports
│   ├── static/              # css/style.css, js/exam.js
│   └── templates/           # base, auth, admin, teacher, student, reports, errors
├── tests/                   # pytest test suite (23 automated tests)
├── config.py                # Development, Testing, Production configs
├── init_db.py               # Database initialization & --seed demo data
├── run.py                   # Starts local server on http://127.0.0.1:5000
├── requirements.txt
├── .env.example
├── .gitignore
├── setup.bat                # One-click Windows setup
├── run.bat                  # One-click Windows run
├── README.md
└── PROJECT_DELIVERY.md
```

---

## 6. Local Setup & Running (Windows)

### Prerequisites
- **Python 3.12** installed on Windows (with the `py` launcher enabled).
- No XAMPP or external database server required (uses SQLite by default).

### Option A: One-Click Setup & Run
1. Double-click `setup.bat` (creates `venv` with Python 3.12, installs `requirements.txt`, copies `.env.example` to `.env`, and runs `init_db.py --seed`).
2. Double-click `run.bat` to start ExamPro.
3. Open your browser to **http://127.0.0.1:5000**.

### Option B: Manual Step-by-Step Setup
```cmd
py -3.12 -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
python init_db.py --seed
python run.py
```

### Environment Configuration (`.env`)
- `FLASK_ENV=development`
- `SECRET_KEY=dev-secret-key-change-me-in-production`
- `DATABASE_URL=` (leave blank for SQLite in `instance/exampro.db`, or set `mysql+pymysql://user:pass@localhost:3306/exampro` for MySQL 8 later)
- `SESSION_TIMEOUT_MINUTES=30`

### Resetting the Local SQLite Database
1. Stop the server (`Ctrl+C`).
2. Delete `instance\exampro.db`.
3. Run `venv\Scripts\python init_db.py --seed` (or omit `--seed` for an empty database).

---

## 7. Demo Login Credentials (Development Only)
> **Note:** Demo accounts are only created when running `init_db.py --seed` in non-production mode. Change these passwords before any non-local use.

| Role | Email | Password |
|---|---|---|
| **Admin** | `admin@exampro.local` | `Admin@123` |
| **Teacher** | `teacher@exampro.local` | `Teacher@123` |
| **Student** | `student@exampro.local` | `Student@123` |

---

## 8. Complete Demo Workflow
1. **Admin**: Sign in as `admin@exampro.local` → manage Courses/Semesters/Subjects → create Teacher accounts → approve pending Student registrations → check Activity Logs and System Reports.
2. **Teacher**: Sign in as `teacher@exampro.local` → add MCQs or import via CSV (using **Download Sample CSV**) → create a Test with schedule and optional negative marking → attach questions manually or randomly → click **Publish Test** → after student submission, open **Results** → **Review & Publish** → open **Reports & Analytics** to view charts and **Export PDF** / **Export Excel**.
3. **Student**: Register a new student account (or sign in as `student@exampro.local`) → open **Live Exams** → confirm instructions → answer questions, mark for review, refresh (`F5`) to test recovery, and **Submit Exam** → once Teacher publishes results, click **View Result**.

---

## 9. Automated Testing
Run the full `pytest` suite:
```cmd
venv\Scripts\python -m pytest -v
```

---

## 10. Known Limitations & Future Enhancements
### Known Limitations
- **Local Password Reset**: Without an SMTP mail server, the forgot-password flow displays the reset link in a local-development notice and server console instead of sending an email.
- **Pass/Fail Threshold**: No pass-mark field is defined in the schema, so pass/fail counts are omitted from reports.
- **Tab-Switch Detection**: Browser `visibilitychange` warnings record tab switches as a monitoring aid; client-side JavaScript cannot completely prevent switching applications or devices.
- **Scale**: Designed and tested for local academic mini-project demonstration using SQLite, not load-tested for high concurrency.

### Future Enhancements
- SMTP email integration for password resets and exam notifications.
- Configurable pass-mark percentage per test.
- Subjective/short-answer question support with manual teacher grading.
- MySQL 8 deployment with Gunicorn/Waitress WSGI server.

---

## 11. Troubleshooting
- **Python 3.12 not found**: Install Python 3.12 from python.org with the `py` launcher enabled.
- **`pip install` fails**: Activate `venv` first (`venv\Scripts\activate`) and check internet connectivity.
- **Port 5000 already in use**: Close the conflicting process or change `port=5000` in `run.py`.
- **Database errors**: Stop the server, delete `instance\exampro.db`, and re-run `venv\Scripts\python init_db.py --seed`.
- **Login fails**: Ensure `init_db.py --seed` was run; newly self-registered students must be approved by Admin first.
