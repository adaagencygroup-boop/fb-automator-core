"""Tests for pending registration, login blocking, admin approval trial, and module extension."""
import sys
import types
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

if "core.database.connection" not in sys.modules:
    _stub_conn = types.ModuleType("core.database.connection")
    _stub_conn.db = None
    sys.modules["core.database.connection"] = _stub_conn

from tests.test_hwid_reset_reencrypt import InMemorySQLiteDB, _create_base_tables, _fake_request


class TestRegisterApprovalFlow(unittest.TestCase):
    HWID = "11112222-3333-4444-5555-666677778888"

    def setUp(self):
        self.db = InMemorySQLiteDB()
        sys.modules["core.database.connection"].db = self.db

        import importlib
        import modules.module_auth.schema as auth_schema
        import modules.module_auth.service as auth_service

        importlib.reload(auth_schema)
        importlib.reload(auth_service)
        self.auth_schema = auth_schema
        self.auth_service = auth_service
        _create_base_tables(self.db, self.auth_schema, include_accounts=False)

        # Create an admin user for _actor(request)
        now = datetime.utcnow()
        self.db.execute(
            """INSERT INTO users (username, password_hash, role, status, created_at)
               VALUES (?, ?, 'admin', 'approved', ?)""",
            ("admin", self.auth_service.hash_password("Admin@123"), now),
        )
        self.admin_user = self.auth_service._row("admin")

    def _with_admin(self, fn, *args, **kwargs):
        with patch.object(self.auth_service, "_actor", return_value=(self.admin_user, "127.0.0.1", "unittest")):
            return fn(*args, **kwargs)

    def test_register_is_pending_and_login_blocked_until_approved(self):
        with patch.object(self.auth_service, "publish", MagicMock()):
            reg = self.auth_service.register_user("newuser1", "Secret@123", "0901234567", self.HWID)

        self.assertEqual(reg["status"], "pending")
        user_id = reg["user_id"]
        user = self.auth_service._row_by_id(user_id)
        self.assertEqual(user["status"], "pending")
        self.assertIsNone(user["expired_at"])
        self.assertIsNone(user["approved_at"])

        # No fb_account license or ACCOUNT_APPROVED notification yet
        licenses = self.db.fetch_all("SELECT * FROM user_feature_licenses WHERE user_id = ?", (user_id,))
        self.assertEqual(licenses, [])
        user_notifs = self.db.fetch_all(
            "SELECT * FROM system_notifications WHERE user_id = ? AND target = 'user'", (user_id,)
        )
        self.assertEqual(user_notifs, [])

        # First login while pending must fail with 403 ACCOUNT_PENDING
        with self.assertRaises(Exception) as ctx:
            self.auth_service.verify_license("newuser1", "Secret@123", self.HWID, _fake_request())
        self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(ctx.exception.detail, "ACCOUNT_PENDING")

        # Simulate user waiting 10 days before admin approves
        ten_days_ago = datetime.utcnow() - timedelta(days=10)
        self.db.execute("UPDATE users SET created_at = ? WHERE id = ?", (ten_days_ago, user_id))

        # Admin approves without paid modules -> grants 30-day fb_account trial from approval time
        res = self._with_admin(self.auth_service.approve_user, user_id, 30, _fake_request())
        approved_user = self.auth_service._row_by_id(user_id)
        self.assertEqual(approved_user["status"], "approved")
        self.assertIsNotNone(approved_user["approved_at"])

        pub = self.auth_service.public_user(approved_user)
        fb_acc = next(f for f in pub["features"] if f["key"] == "fb_account")
        self.assertTrue(fb_acc["is_enabled"])
        self.assertGreaterEqual(fb_acc["days_remaining"], 29)
        self.assertLessEqual(fb_acc["days_remaining"], 31)
        self.assertIn("expired_at", res)

        # Notification ACCOUNT_APPROVED with 30-day free trial message is created upon approval
        user_notifs = self.db.fetch_all(
            "SELECT type, message FROM system_notifications WHERE user_id = ? AND target = 'user'", (user_id,)
        )
        self.assertEqual(len(user_notifs), 1)
        self.assertEqual(user_notifs[0]["type"], "ACCOUNT_APPROVED")
        self.assertIn("30 ngày", user_notifs[0]["message"])

        # Login now succeeds
        login_res = self.auth_service.verify_license("newuser1", "Secret@123", self.HWID, _fake_request())
        self.assertEqual(login_res["status"], "approved")
        self.assertTrue(login_res["access_token"])

        # Extending a paid module by 45 days -> fb_account becomes longest module (45) + 30 = 75 days
        self._with_admin(
            self.auth_service.extend_user,
            user_id,
            45,
            _fake_request(),
            features=[{"key": "post_interact", "enabled": True, "days": 45}],
        )
        pub_after = self.auth_service.public_user(self.auth_service._row_by_id(user_id))
        post_feat = next(f for f in pub_after["features"] if f["key"] == "post_interact")
        fb_acc_after = next(f for f in pub_after["features"] if f["key"] == "fb_account")
        self.assertEqual(post_feat["days_remaining"], 45)
        self.assertEqual(fb_acc_after["days_remaining"], 75)


if __name__ == "__main__":
    unittest.main()
