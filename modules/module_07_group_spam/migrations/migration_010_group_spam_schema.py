"""Drop legacy Module 7 test tables and create the redesigned group_spam_* schema."""
from __future__ import annotations

import argparse
from pathlib import Path

from core.database.connection import db

SCHEMA_SQL_PATH = Path(__file__).resolve().parent / "010_group_spam_schema.sql"

LEGACY_TABLES = (
    "public.cloud_group_logs",
    "public.cloud_group_runs",
    "public.cloud_group_campaigns",
    "public.module7_account_groups",
)

NEW_TABLES = (
    "public.group_spam_account_groups",
    "public.group_spam_logs",
    "public.group_spam_runs",
    "public.group_spam_campaigns",
)


def upgrade(*, reset: bool = False) -> None:
    """Drop Module 7 legacy test tables and provision group_spam_* tables safely."""
    ddl_sql = SCHEMA_SQL_PATH.read_text(encoding="utf-8")
    with db.session() as cursor:
        cursor.execute("SET lock_timeout = '5s';")
        cursor.execute(f"DROP TABLE IF EXISTS {', '.join(LEGACY_TABLES)} CASCADE;")
        if reset:
            cursor.execute(f"DROP TABLE IF EXISTS {', '.join(NEW_TABLES)} CASCADE;")
        cursor.execute(ddl_sql)

    with db.session() as cursor:
        for table in reversed(NEW_TABLES):
            cursor.execute(f"ANALYZE {table};")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Reset and recreate Module 7 group_spam_* tables.")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Also drop existing group_spam_* tables before recreating them.",
    )
    args = parser.parse_args()
    upgrade(reset=args.reset)
    print("Module 7 group_spam_* schema applied and analyzed successfully.")
