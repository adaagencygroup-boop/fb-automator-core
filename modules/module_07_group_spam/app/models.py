"""PostgreSQL-only schema bootstrap for Module 7."""

from pathlib import Path

from core.database.connection import db


SCHEMA_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "010_group_spam_schema.sql"
)


def init_models() -> None:
    """Ensure Module 7 group_spam_* tables and indexes exist in PostgreSQL."""
    try:
        db.execute(SCHEMA_PATH.read_text(encoding="utf-8"))
    except Exception as exc:
        raise RuntimeError(f"Module 7 database initialization failed: {exc}") from exc
    from .services.campaign import campaign_manager
    campaign_manager.recover_scheduled_runs()
