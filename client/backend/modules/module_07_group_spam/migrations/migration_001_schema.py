from __future__ import annotations
import argparse
from pathlib import Path
from typing import Any
UP_SQL_PATH = Path(__file__).with_name("001_schema.sql")
DOWN_SQL = """
BEGIN;
DROP TABLE IF EXISTS public.group_session_logs;
DROP TABLE IF EXISTS public.group_sessions;
COMMIT;
"""
def _postgres_database() -> Any:
  from core.database.connection import db
  if not db.is_postgres:
    raise RuntimeError(
      "Module 7 migrations require PostgreSQL/Supabase. "
      "Check DATABASE_URL before running the migration."
    )
  return db
def up() -> None:
  sql = UP_SQL_PATH.read_text(encoding="utf-8")
  _postgres_database().execute(sql)
def down() -> None:
  _postgres_database().execute(DOWN_SQL)
def main() -> None:
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("direction", choices=("up", "down"))
  parser.add_argument(
    "--yes",
    action="store_true",
    help="Confirm the destructive down migration.",
  )
  args = parser.parse_args()
  if args.direction == "down" and not args.yes:
    parser.error("down deletes all Module 7 data; run it again with --yes")
  if args.direction == "up":
    up()
    print("Module 7 migration up completed.")
  else:
    down()
    print("Module 7 migration down completed.")
if __name__ == "__main__":
  main()