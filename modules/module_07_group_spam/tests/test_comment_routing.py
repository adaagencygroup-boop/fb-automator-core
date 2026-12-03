"""Validation and shared-claim coverage for comment routing modes."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import unittest
from unittest.mock import MagicMock, patch

from modules.module_07_group_spam.app.core.constants import CampaignStatus, TERMINAL_STATES
from modules.module_07_group_spam.app.routes import campaign_management
from modules.module_07_group_spam.app.services.campaign import CampaignJob, CampaignManager, _canonical_post_key
from modules.module_07_group_spam.app.services.comment_routing import (
    comment_routing_settings,
    comment_target_count,
    post_timestamp,
)


class CommentRoutingTests(unittest.TestCase):
    def test_modes_default_and_accept_all_supported_values(self):
        self.assertEqual(comment_routing_settings({}), ("balanced_rotation", 30))
        for mode in ("balanced_rotation", "shared_dedupe", "recent_first"):
            self.assertEqual(comment_routing_settings({"comment_routing_mode": mode}), (mode, 30))

    def test_unsupported_mode_and_recent_age_bounds_are_rejected(self):
        with self.assertRaises(ValueError):
            comment_routing_settings({"comment_routing_mode": "paired_seeding"})
        for minutes in (0, 1441, 1.5, "30.0", True):
            with self.subTest(minutes=minutes), self.assertRaises(ValueError):
                comment_routing_settings({"recent_post_minutes": minutes})
        self.assertEqual(comment_routing_settings({"recent_post_minutes": 1})[1], 1)
        self.assertEqual(comment_routing_settings({"recent_post_minutes": 1440})[1], 1440)

    def test_comment_quota_bounds_and_recent_mode_single_post(self):
        self.assertEqual(comment_target_count({}), 1)
        self.assertEqual(comment_target_count({"comments_per_group": 20}), 20)
        self.assertEqual(comment_target_count({"comment_routing_mode": "recent_first", "comments_per_group": 20}), 1)
        for count in (0, 21, 1.5, True):
            with self.subTest(count=count), self.assertRaises(ValueError):
                comment_target_count({"comments_per_group": count})

    def test_post_timestamp_accepts_explicit_and_unambiguous_ages(self):
        now = datetime(2026, 12, 2, 12, tzinfo=timezone.utc)
        self.assertEqual(post_timestamp("2026-12-02T11:00:00+00:00", now), datetime(2026, 12, 2, 11, tzinfo=timezone.utc).timestamp())
        self.assertEqual(post_timestamp("30 minutes ago", now), now.timestamp() - 1800)
        self.assertEqual(post_timestamp("1764676800000", now), 1764676800.0)
        self.assertIsNone(post_timestamp("yesterday", now))
        self.assertIsNone(post_timestamp("2026-12-02 11:00:00", now))

    def test_post_aliases_share_canonical_dedupe_key(self):
        self.assertEqual(
            _canonical_post_key("https://www.facebook.com/groups/x/posts/123?ref=share"),
            _canonical_post_key("https://www.facebook.com/groups/x?story_fbid=123&id=9"),
        )

    def test_claim_post_is_atomic_across_accounts(self):
        job = CampaignJob(id="claim-test", owner="owner", payload={})
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: CampaignManager._claim_post(job, "post:123"), range(32)))
        self.assertEqual(sum(results), 1)
        self.assertIn("post:123", job.claimed_posts)
        CampaignManager._release_post(job, "post:123")
        self.assertTrue(CampaignManager._claim_post(job, "post:123"))

    def test_post_timestamp_accepts_vietnamese_shorthand_and_separators(self):
        now = datetime(2026, 12, 3, 11, 30, tzinfo=timezone.utc)
        self.assertEqual(post_timestamp("5 p", now), now.timestamp() - 300)
        self.assertEqual(post_timestamp("2 g", now), now.timestamp() - 7200)
        self.assertEqual(post_timestamp("15 phút ·", now), now.timestamp() - 900)
        self.assertEqual(post_timestamp("30 ph trước", now), now.timestamp() - 1800)
        self.assertEqual(post_timestamp("khoảng 10 phút", now), now.timestamp() - 600)
        self.assertEqual(post_timestamp("mới xong", now), now.timestamp())
        for ambiguous in ("yesterday", "hôm qua", "2 ngày", "2d", "2026-12-02 11:00:00"):
            with self.subTest(value=ambiguous):
                self.assertIsNone(post_timestamp(ambiguous, now))

    def test_recent_first_marks_completed_when_groups_only_skipped(self):
        groups = [{"key": str(i), "url": f"https://www.facebook.com/groups/{i}"} for i in range(2)]
        manager = CampaignManager(persistence=MagicMock())
        manager._load_accounts = MagicMock(return_value={"a": {"uid": "a"}})

        def run_account(job, account, assigned):
            job.completed += len(assigned)
            job.success += 1
            job.skipped += len(assigned) - 1
            job.completed_steps += 2 * len(assigned)

        manager._run_account = run_account
        job = CampaignJob(id="recent-skip-ok", owner="owner", payload={
            "name": "Mode 3 Skip Ok",
            "action_type": "COMMENT",
            "account_uids": ["a"],
            "groups": groups,
            "posts": ["hi"],
            "settings": {"comment_routing_mode": "recent_first", "recent_post_minutes": 60, "threads": 1},
        })
        manager._run(job)
        self.assertEqual(job.status, "COMPLETED")
        self.assertIn("bỏ qua 1 nhóm", job.message)

    def test_cancelled_run_marks_stopped_and_public_exposes_campaign_name(self):
        manager = CampaignManager(persistence=MagicMock())
        manager._load_accounts = MagicMock(return_value={"a": {"uid": "a"}})
        job = CampaignJob(id="stopped-test", owner="owner", payload={
            "name": "My Campaign",
            "action_type": "COMMENT",
            "account_uids": ["a"],
            "groups": [{"key": "1", "url": "https://www.facebook.com/groups/1"}],
            "posts": ["hi"],
            "settings": {"comment_routing_mode": "recent_first", "threads": 1},
        })
        self.assertEqual(job.public()["campaign_name"], "My Campaign")
        job.cancel.set()
        manager._run(job)
        self.assertEqual(job.status, CampaignStatus.STOPPED.value)
        self.assertIn(job.status, TERMINAL_STATES)
        self.assertEqual(job.message, "Chiến dịch đã dừng theo yêu cầu")

    def test_list_campaigns_returns_total_interactions(self):
        fake_row = {
            "id": "camp-1",
            "name": "Test",
            "description": "",
            "action_type": "COMMENT",
            "created_at": "2026-12-03T04:00:00+00:00",
            "last_run_at": "2026-12-03T04:01:00+00:00",
            "latest_status": "COMPLETED",
            "total_runs": 1,
            "total_accounts_run": 1,
            "total_interactions": 7,
        }
        fake_db = MagicMock()
        fake_db.fetch_all.return_value = [fake_row]
        with patch.object(campaign_management, "db", fake_db):
            response = campaign_management.list_campaigns(
                q=None,
                time_filter="all",
                from_date=None,
                to_date=None,
                action_type="ALL",
                status="ALL",
                owner="37",
            )
        executed_sql = fake_db.fetch_all.call_args[0][0]
        self.assertIn("total_interactions", executed_sql)
        self.assertEqual(response["campaigns"][0]["total_interactions"], 7)

    def test_open_history_result_returns_contextual_labels_and_uses_account_browser(self):
        cases = [
            ("COMMENT", "https://www.facebook.com/groups/1/posts/2/?comment_id=3", "bình luận"),
            ("POST", "https://www.facebook.com/groups/1/permalink/2/", "bài đăng"),
            ("POST", "https://www.facebook.com/groups/1/", "nhóm"),
        ]
        for action_type, target_url, expected_label in cases:
            with self.subTest(action_type=action_type, expected_label=expected_label):
                fake_db = MagicMock()
                fake_db.fetch_one.return_value = {
                    "account_uid": "10001",
                    "action_type": action_type,
                    "result_url": target_url,
                    "group_url": "https://www.facebook.com/groups/1/",
                }
                with (
                    patch.object(campaign_management, "db", fake_db),
                    patch(
                        "modules.module_02_account_manager.services.browser_service.queue_open_browser",
                        return_value={"started": True},
                    ) as mock_open,
                ):
                    result = campaign_management.open_history_result("log-1", owner="37")
                mock_open.assert_called_once_with("10001", target_url=target_url)
                self.assertEqual(
                    result["message"],
                    f"Đang mở {expected_label} bằng trình duyệt của tài khoản 10001",
                )

    def test_get_campaign_details_includes_action_type_and_has_permalink(self):
        fake_db = MagicMock()
        fake_db.fetch_one.return_value = {
            "id": "camp-1",
            "name": "Test",
            "description": "",
            "action_type": "COMMENT",
            "created_at": "2026-12-03T04:00:00+00:00",
            "last_run_at": "2026-12-03T04:01:00+00:00",
        }
        fake_db.fetch_all.return_value = [
            {
                "id": "log-1",
                "account_uid": "10001",
                "account_name": "Test Acc",
                "group_key": "group_1",
                "group_name": "Nhóm 1",
                "group_url": "https://www.facebook.com/groups/1/",
                "result_url": "https://www.facebook.com/groups/1/posts/2/?comment_id=3",
                "status": "SUCCESS",
                "result_message": "ok",
                "finished_at": "2026-12-03T04:01:00+00:00",
                "synced_at": "2026-12-03T04:01:00+00:00",
            },
            {
                "id": "log-2",
                "account_uid": "10001",
                "account_name": "Test Acc",
                "group_key": "group_2",
                "group_name": "Nhóm 2",
                "group_url": "https://www.facebook.com/groups/2/",
                "result_url": "https://www.facebook.com/groups/2/",
                "status": "SUCCESS",
                "result_message": "ok",
                "finished_at": "2026-12-03T04:02:00+00:00",
                "synced_at": "2026-12-03T04:02:00+00:00",
            },
        ]
        with patch.object(campaign_management, "db", fake_db):
            response = campaign_management.get_campaign_details("camp-1", owner="37")
        self.assertEqual(response["details"][0]["action_type"], "COMMENT")
        self.assertTrue(response["details"][0]["has_permalink"])
        self.assertFalse(response["details"][1]["has_permalink"])


if __name__ == "__main__":
    unittest.main()
