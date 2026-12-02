"""Validation and shared-claim coverage for comment routing modes."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import unittest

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


if __name__ == "__main__":
    unittest.main()
