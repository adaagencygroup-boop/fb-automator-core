"""Schema, concurrency, and legacy-reference regression tests for Module 7 group_spam_* tables."""

from contextlib import contextmanager
from pathlib import Path
import re
import unittest

from modules.module_07_group_spam.app.core import constants
from modules.module_07_group_spam.app.services.cloud_history import CloudHistoryStore


MODULE7_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_SQL_PATH = MODULE7_ROOT / "migrations" / "010_group_spam_schema.sql"


class _FakeCursor:
    def __init__(self, log_calls: list[tuple[str, tuple]]):
        self.calls = log_calls

    def execute(self, sql: str, params=()):
        self.calls.append((sql, tuple(params or ())))

    def fetchone(self):
        return {"owner_key": "37", "next_number": 3}


class _FakeDb:
    def __init__(self):
        self.calls: list[tuple[str, tuple]] = []

    @contextmanager
    def session(self):
        yield _FakeCursor(self.calls)

    def execute(self, sql: str, params=()):
        self.calls.append((sql, tuple(params or ())))
        return None

    def fetch_one(self, sql: str, params=()):
        self.calls.append((sql, tuple(params or ())))
        return {"campaign_id": "camp-1"}


class GroupSpamSchemaTests(unittest.TestCase):
    def test_bootstrap_sql_defines_redesigned_tables_without_drop_or_rls(self):
        sql = SCHEMA_SQL_PATH.read_text(encoding="utf-8")
        for table in (
            "public.group_spam_campaigns",
            "public.group_spam_runs",
            "public.group_spam_logs",
            "public.group_spam_account_groups",
        ):
            self.assertIn(f"CREATE TABLE IF NOT EXISTS {table}", sql)
        self.assertIn("WITH (fillfactor = 85)", sql)
        self.assertIn("idx_group_spam_logs_owner_finished", sql)
        self.assertIn("idx_group_spam_logs_campaign_account", sql)
        self.assertIn("idx_group_spam_logs_owner_group_active", sql)
        self.assertNotIn("DROP TABLE", sql.upper())
        self.assertNotIn("ENABLE ROW LEVEL SECURITY", sql.upper())

    def test_constants_match_group_spam_table_names(self):
        self.assertEqual(constants.TABLE_GROUP_SPAM_CAMPAIGNS, "group_spam_campaigns")
        self.assertEqual(constants.TABLE_GROUP_SPAM_RUNS, "group_spam_runs")
        self.assertEqual(constants.TABLE_GROUP_SPAM_LOGS, "group_spam_logs")
        self.assertEqual(constants.TABLE_GROUP_SPAM_ACCOUNT_GROUPS, "group_spam_account_groups")

    def test_no_legacy_table_names_remain_in_module7_app(self):
        legacy_pattern = re.compile(
            r"\b(?:cloud_group_campaigns|cloud_group_runs|cloud_group_logs|module7_account_groups)\b"
        )
        for py_file in (MODULE7_ROOT / "app").rglob("*.py"):
            content = py_file.read_text(encoding="utf-8")
            self.assertIsNone(
                legacy_pattern.search(content),
                f"Legacy table reference still present in {py_file}",
            )

    def test_cloud_history_store_uses_row_lock_hot_updates_and_new_tables(self):
        fake_db = _FakeDb()
        store = CloudHistoryStore()
        store._db = lambda: fake_db

        cid, run_no = store.initialize_run(
            run_id="run-1",
            requested_campaign_id="camp-1",
            owner="37",
            campaign_name="Test Camp",
            description="desc",
            action_type="POST",
            config={"threads": 2},
        )
        self.assertEqual(cid, "camp-1")
        self.assertEqual(run_no, 3)
        self.assertTrue(
            any("FROM group_spam_campaigns WHERE campaign_id = %s FOR UPDATE" in s for s, _ in fake_db.calls)
        )

        fake_db.calls.clear()
        store.update_run(
            "run-1",
            status="RUNNING",
            total_planned=5,
            total_success=2,
            total_failed=0,
            total_skipped=0,
            started_at="2026-12-02T08:00:00+00:00",
            finished_at=None,
            config=None,
        )
        self.assertEqual(len(fake_db.calls), 1)
        update_sql, update_params = fake_db.calls[0]
        self.assertIn("UPDATE group_spam_runs", update_sql)
        self.assertNotIn("config_json", update_sql)
        self.assertEqual(update_params[-1], "run-1")

        fake_db.calls.clear()
        ok = store.record_task(
            "run-1",
            {
                "id": "log-1",
                "account_uid": "100027652382833",
                "account_name": "Tran Ngoc Anh",
                "group_key": "group_123",
                "group_name": "HR",
                "group_url": "https://www.facebook.com/groups/123",
                "content": "hello",
                "status": "SUCCESS",
                "message": "Đăng bài thành công",
                "result_url": "https://www.facebook.com/groups/123/posts/456/",
            },
        )
        self.assertTrue(ok)
        insert_sql, insert_params = fake_db.calls[0]
        self.assertIn("INSERT INTO group_spam_logs", insert_sql)
        self.assertIn("campaign_id", insert_sql)
        self.assertEqual(insert_params[2], "camp-1")

        fake_db.calls.clear()
        store.record_group_membership(
            owner="37",
            account_uid="100027652382833",
            group_key="group_123",
            group_name="HR",
            group_url="https://www.facebook.com/groups/123",
            status="JOINED",
            search_keyword=None,
            campaign_id="camp-1",
        )
        mem_sql, _ = fake_db.calls[0]
        self.assertIn("INSERT INTO group_spam_account_groups", mem_sql)
