"""
Safe, idempotent migration script from local SQLite (instance/exampro.db) to PostgreSQL.

Usage:
    set TARGET_DATABASE_URL=postgresql://user:pass@host/dbname?sslmode=require
    python migrate_sqlite_to_postgres.py

Guarantees:
- Never modifies or deletes the source SQLite database.
- Never drops or overwrites existing PostgreSQL tables or rows.
- Skips rows whose primary key already exists in PostgreSQL (safe to re-run).
- Preserves primary keys, foreign keys, timestamps, and status values, then resets sequences.
- Verifies source vs. target row counts for every table.
"""
import os
import sys

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

from app.extensions import db
from app.models import (
    ActivityLog,
    Course,
    ExamAttempt,
    Question,
    Result,
    Semester,
    StudentAnswer,
    Subject,
    SystemSetting,
    Test,
    TestQuestion,
    User,
)
from config import BASE_DIR, _normalize_database_url

ORDERED_MODELS = [
    Course,
    Semester,
    User,
    Subject,
    Question,
    Test,
    TestQuestion,
    ExamAttempt,
    StudentAnswer,
    Result,
    SystemSetting,
    ActivityLog,
]


def migrate() -> None:
    sqlite_path = os.path.join(BASE_DIR, "instance", "exampro.db")
    if not os.path.exists(sqlite_path):
        print(f"[ERROR] Source SQLite file not found: {sqlite_path}")
        sys.exit(1)

    raw_target = os.getenv("TARGET_DATABASE_URL") or os.getenv("DATABASE_URL") or ""
    target_url = _normalize_database_url(raw_target)
    if not target_url or target_url.startswith("sqlite"):
        print("[ERROR] Set TARGET_DATABASE_URL (or DATABASE_URL) to your PostgreSQL connection string.")
        sys.exit(1)

    src_engine = create_engine(f"sqlite:///{sqlite_path.replace(os.sep, '/')}")
    dst_engine = create_engine(target_url, pool_pre_ping=True)

    # Create missing tables non-destructively in target PostgreSQL
    db.Model.metadata.create_all(dst_engine)

    SrcSession = sessionmaker(bind=src_engine)
    DstSession = sessionmaker(bind=dst_engine)

    src = SrcSession()
    dst = DstSession()

    try:
        for model in ORDERED_MODELS:
            table_name = model.__tablename__
            cols = [c.name for c in inspect(model).mapper.column_attrs]
            src_rows = src.query(model).all()
            existing_ids = {row[0] for row in dst.query(model.id).all()}

            inserted = 0
            for row in src_rows:
                if row.id in existing_ids:
                    continue
                payload = {col: getattr(row, col) for col in cols}
                dst.add(model(**payload))
                inserted += 1

            dst.commit()

            # Reset PostgreSQL sequence to MAX(id)
            if dst_engine.dialect.name == "postgresql":
                dst.execute(
                    text(
                        f"SELECT setval(pg_get_serial_sequence('{table_name}', 'id'), "
                        f"COALESCE((SELECT MAX(id) FROM {table_name}), 1), "
                        f"(SELECT COUNT(*) > 0 FROM {table_name}))"
                    )
                )
                dst.commit()

            src_count = src.query(model).count()
            dst_count = dst.query(model).count()
            print(f"{table_name:18s} | source={src_count:4d} | inserted={inserted:4d} | target={dst_count:4d}")
            if dst_count < src_count:
                print(f"[WARNING] Target count for {table_name} is less than source count!")

        print("Migration completed safely without modifying the original SQLite database.")
    finally:
        src.close()
        dst.close()


if __name__ == "__main__":
    migrate()
