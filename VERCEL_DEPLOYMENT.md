# Deploying ExamPro on Vercel (with Neon PostgreSQL)

This guide covers deploying **ExamPro** to Vercel using a free **Neon** serverless PostgreSQL database while keeping local Windows development on SQLite unchanged.

---

## 1. Create a Neon PostgreSQL Database
1. Sign in to [Neon](https://neon.tech) and create a new project (e.g., `exampro`).
2. Copy the **Connection String** (it looks like `postgresql://user:password@ep-xxx.region.aws.neon.tech/neondb?sslmode=require`).

## 2. Configure Vercel Environment Variables
In your Vercel project → **Settings → Environment Variables**, add only the variables actually used by ExamPro:

| Variable | Value | Notes |
|---|---|---|
| `FLASK_ENV` | `production` | Enables `ProductionConfig` (`DEBUG=False`, `SESSION_COOKIE_SECURE=True`). |
| `SECRET_KEY` | *(long random string)* | Generate with `python -c "import secrets; print(secrets.token_hex(32))"`. Never use the dev placeholder. |
| `DATABASE_URL` | `postgresql://...` | Your Neon PostgreSQL connection string (`postgres://` and `postgresql://` are automatically normalized to `postgresql+psycopg://`). |
| `SESSION_TIMEOUT_MINUTES` | `30` | Optional; defaults to `30` if omitted. |

> **Important:** Do **not** set `DATABASE_URL` to SQLite in production. `ProductionConfig` rejects SQLite and default secret keys.

## 3. Connect GitHub Repository & Deploy to Vercel
1. Push your repository to GitHub (ensure `.env` and `instance/` are excluded by `.gitignore`).
2. In Vercel, click **Add New → Project** and import your GitHub repository.
3. Vercel automatically detects `index.py` (zero-configuration Flask deployment), serves static assets from `public/static/` at `/static/*` via the edge CDN, and renders `app/templates/`.
4. Click **Deploy**.

## 4. Initialize or Migrate Data to PostgreSQL
- **Option A — Fresh empty production schema (no demo accounts):**
  ```cmd
  set FLASK_ENV=production
  set SECRET_KEY=your-production-secret
  set DATABASE_URL=postgresql://user:password@ep-xxx.neon.tech/neondb?sslmode=require
  venv\Scripts\python init_db.py
  ```
  *(Note: `init_db.py` without `--seed` creates tables and default settings only; demo accounts are never created in production mode.)*

- **Option B — Migrate existing local SQLite data (`instance/exampro.db`) safely:**
  ```cmd
  set TARGET_DATABASE_URL=postgresql://user:password@ep-xxx.neon.tech/neondb?sslmode=require
  venv\Scripts\python migrate_sqlite_to_postgres.py
  ```
  - This script is **read-only** on `instance/exampro.db`, creates missing tables non-destructively, preserves primary/foreign keys and timestamps, resets PostgreSQL `SERIAL` sequences, and prints row count verification for every table.
  - Re-running it skips existing IDs without duplicating rows.

## 5. Testing the Deployed Application
1. Visit your `https://<your-project>.vercel.app` URL.
2. Verify `/` loads with live database counts.
3. Sign in with your migrated Admin/Teacher/Student account (or create an admin user in PostgreSQL if starting fresh).
4. Test CSV upload (parsed in memory—no persistent local file writes are required), taking an exam, submitting, publishing results, and exporting PDF/Excel reports (streamed directly in memory).

## 6. Troubleshooting
- **`RuntimeError: SECRET_KEY environment variable must be set...`**: Set a strong `SECRET_KEY` in Vercel Environment Variables.
- **`RuntimeError: A non-SQLite DATABASE_URL (PostgreSQL) must be set in production`**: Set `DATABASE_URL` to your Neon PostgreSQL string in Vercel.
- **Database connection timeout on cold start**: Ensure `?sslmode=require` is included in `DATABASE_URL`; `pool_pre_ping=True` is already enabled in `config.py`.
- **CSV / Export issues**: Both CSV bulk import and PDF/Excel exports run in memory (`io.BytesIO` / `io.StringIO`) and do not write files to Vercel's read-only filesystem.
