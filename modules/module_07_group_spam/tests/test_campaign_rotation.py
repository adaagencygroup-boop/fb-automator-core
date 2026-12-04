"""Group allocation and comment action coverage for Module 7."""

import random
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from modules.module_07_group_spam.app.schemas.request import CampaignInput
from modules.module_07_group_spam.app.services.campaign import CampaignJob, CampaignManager, plan_group_rotations


class GroupRotationTests(unittest.TestCase):
    def test_balanced_batches_rotate_without_overlap(self):
        uids = ["a", "b", "c"]
        groups = [{"key": str(index), "url": f"https://www.facebook.com/groups/{index}"} for index in range(8)]
        random.seed(7)
        plans = plan_group_rotations(uids, groups, 3)
        first_batches = [plans[0][uid] for uid in uids]
        self.assertEqual(sorted(map(len, first_batches)), [2, 3, 3])
        for slot, plan in enumerate(plans):
            self.assertEqual([plan[uid] for uid in uids], [first_batches[(index + slot) % 3] for index in range(3)])
            self.assertEqual({group["key"] for batch in plan.values() for group in batch}, {str(index) for index in range(8)})
            self.assertEqual(sum(map(len, plan.values())), 8)

    def test_twenty_accounts_split_two_hundred_groups_automatically(self):
        uids = [f"account-{index}" for index in range(20)]
        groups = [{"key": str(index)} for index in range(200)]
        first, second = plan_group_rotations(uids, groups, 2)
        self.assertTrue(all(len(first[uid]) == 10 for uid in uids))
        self.assertEqual(second[uids[0]], first[uids[1]])
        self.assertEqual(second[uids[-1]], first[uids[0]])
        self.assertEqual({group["key"] for batch in first.values() for group in batch}, {str(index) for index in range(200)})

    def test_single_slot_keeps_initial_batches(self):
        uids = ["a", "b"]
        groups = [{"key": str(index)} for index in range(4)]
        (only_slot,) = plan_group_rotations(uids, groups, 1)
        self.assertEqual(len(only_slot["a"]), 2)
        self.assertEqual(len(only_slot["b"]), 2)
        self.assertFalse({item["key"] for item in only_slot["a"]} & {item["key"] for item in only_slot["b"]})

    def test_media_only_campaign_is_valid(self):
        item = CampaignInput(
            account_uids=["a"],
            groups=[{"key": "g", "url": "https://www.facebook.com/groups/g"}],
            posts=[], media=["image-token"],
        )
        self.assertEqual(item.posts, [])
        with self.assertRaises(ValueError):
            CampaignInput(account_uids=["a"], groups=item.groups, posts=[], media=[])

    def test_post_routing_and_safety_settings_are_normalized(self):
        item = CampaignInput(
            action_type="POST", account_uids=["a"],
            groups=[{"key": "g", "url": "https://www.facebook.com/groups/g"}], posts=["text"],
            settings={"post_routing_mode": "shared_dedupe", "post_phase_min": "10", "post_phase_max": "20", "post_failure_limit": "4"},
        )
        self.assertEqual(item.settings["post_routing_mode"], "shared_dedupe")
        self.assertEqual(item.settings["post_phase_min"], 10)
        self.assertEqual(item.settings["post_phase_max"], 20)
        self.assertEqual(item.settings["post_failure_limit"], 4)
        with self.assertRaises(ValueError):
            CampaignInput(
                action_type="POST", account_uids=["a"],
                groups=[{"key": "g", "url": "https://www.facebook.com/groups/g"}], posts=["text"],
                settings={"post_routing_mode": "recent_first"},
            )

    def test_multiple_comments_skip_posts_seen_earlier(self):
        calls = []

        class Poster:
            def __init__(self, account, cancel, log):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def join_group(self, group):
                return {"status": "ALREADY_MEMBER"}

            def comment(self, group, content, media, *, auto_like, excluded_post_keys):
                calls.append((content, list(media), set(excluded_post_keys)))
                key = next((key for key in ("post-1", "post-2") if key not in excluded_post_keys), None)
                return ({"status": "SUCCESS", "post_key": key, "message": "ok"}
                        if key else {"status": "SKIPPED", "message": "no new post"})

        manager = CampaignManager(poster_factory=Poster, persistence=MagicMock())
        job = CampaignJob(id="test", owner="owner", payload={
            "action_type": "COMMENT",
            "posts": ["one", "two"],
            "media": ["image-1", "image-2"],
            "settings": {"comments_per_group": 2, "min_media": 1, "max_media": 1, "delay_min": 0, "delay_max": 0},
        })
        group = {"key": "g", "url": "https://www.facebook.com/groups/g"}
        with patch("modules.module_07_group_spam.app.services.campaign.download_or_cache_media", side_effect=lambda item, *_: item), patch("modules.module_07_group_spam.app.services.campaign.upload_local_media"), patch("modules.module_07_group_spam.app.services.campaign.random.choice", side_effect=lambda choices: choices[len(calls) % len(choices)]), patch("modules.module_07_group_spam.app.services.campaign.random.sample", side_effect=lambda pool, count: [pool[len(calls) % len(pool)]]):
            manager._run_account(job, {"uid": "a"}, [group])
            manager._run_account(job, {"uid": "b"}, [group])

        self.assertEqual(len(calls), 3)
        self.assertEqual(calls[0][2], set())
        self.assertEqual(calls[1][2], {"post-1"})
        self.assertEqual(calls[2][2], {"post-1", "post-2"})
        self.assertTrue(all(len(media) == 1 for _, media, _ in calls))
        self.assertEqual([content for content, _, _ in calls[:2]], ["one", "two"])
        self.assertEqual([media for _, media, _ in calls[:2]], [["image-1"], ["image-2"]])
        self.assertEqual((job.success, job.skipped), (2, 2))

    def test_media_only_post_reaches_poster(self):
        posted = []

        class Poster:
            def __init__(self, account, cancel, log):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def join_group(self, group):
                return {"status": "ALREADY_MEMBER"}

            def post(self, group, content, media):
                posted.append((content, media))
                return {"status": "SUCCESS", "message": "ok"}

        manager = CampaignManager(poster_factory=Poster, persistence=MagicMock())
        job = CampaignJob(id="media-test", owner="owner", payload={
            "action_type": "POST", "posts": [], "media": ["image-token"],
            "settings": {"min_media": 1, "max_media": 1, "delay_min": 0, "delay_max": 0},
        })
        group = {"key": "g", "url": "https://www.facebook.com/groups/g"}
        with patch("modules.module_07_group_spam.app.services.campaign.download_or_cache_media", return_value="image.png"), patch("modules.module_07_group_spam.app.services.campaign.upload_local_media"):
            manager._run_account(job, {"uid": "a"}, [group])
        self.assertEqual(posted, [("", ["image.png"])])
        self.assertEqual(job.success, 1)

    def test_media_only_comment_reaches_poster(self):
        commented = []

        class Poster:
            def __init__(self, account, cancel, log):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def join_group(self, group):
                return {"status": "ALREADY_MEMBER"}

            def comment(self, group, content, media, *, auto_like, excluded_post_keys):
                commented.append((content, media))
                return {"status": "SUCCESS", "message": "ok", "post_key": "post-1"}

        manager = CampaignManager(poster_factory=Poster, persistence=MagicMock())
        job = CampaignJob(id="media-comment-test", owner="owner", payload={
            "action_type": "COMMENT", "posts": [], "media": ["image-token"],
            "settings": {"comments_per_group": 1, "min_media": 1, "max_media": 1},
        })
        group = {"key": "g", "url": "https://www.facebook.com/groups/g"}
        with patch("modules.module_07_group_spam.app.services.campaign.download_or_cache_media", return_value="image.png"), patch("modules.module_07_group_spam.app.services.campaign.upload_local_media"):
            manager._run_account(job, {"uid": "a"}, [group])
        self.assertEqual(commented, [("", ["image.png"])])
        self.assertEqual(job.success, 1)

    def test_runner_uses_rotated_batches_per_slot(self):
        now = datetime.now()
        times = [(now - timedelta(minutes=offset)).isoformat(timespec="seconds") for offset in (2, 1)]
        groups = [{"key": str(index), "url": f"https://www.facebook.com/groups/{index}"} for index in range(4)]
        manager = CampaignManager(persistence=MagicMock())
        manager._load_accounts = MagicMock(return_value={uid: {"uid": uid} for uid in ("a", "b")})
        seen = []

        def run_account(job, account, assigned):
            seen.append((account["uid"], tuple(group["key"] for group in assigned)))
            job.completed += 2 * len(assigned)
            job.success += 2 * len(assigned)
            job.completed_steps += 3 * len(assigned)

        manager._run_account = run_account
        job = CampaignJob(id="rotation-test", owner="owner", payload={
            "action_type": "COMMENT", "account_uids": ["a", "b"], "groups": groups, "posts": ["text"],
            "settings": {"schedule_times": times, "threads": 2, "comments_per_group": 2},
        })
        manager._run(job)
        first = dict(seen[:2])
        second = dict(seen[2:])
        self.assertEqual(second, {"a": first["b"], "b": first["a"]})
        self.assertEqual((job.total, job.success, job.total_steps, job.status), (16, 16, 24, "COMPLETED"))

    def test_post_runner_uses_rotated_batches_per_slot(self):
        now = datetime.now()
        times = [(now - timedelta(minutes=offset)).isoformat(timespec="seconds") for offset in (2, 1)]
        groups = [{"key": str(index), "url": f"https://www.facebook.com/groups/{index}"} for index in range(4)]
        manager = CampaignManager(persistence=MagicMock())
        manager._load_accounts = MagicMock(return_value={uid: {"uid": uid} for uid in ("a", "b")})
        seen = []

        def run_account(job, account, assigned):
            seen.append((account["uid"], tuple(group["key"] for group in assigned)))
            job.completed += len(assigned)
            job.success += len(assigned)
            job.completed_steps += 2 * len(assigned)

        manager._run_account = run_account
        job = CampaignJob(id="post-rotation-test", owner="owner", payload={
            "action_type": "POST", "account_uids": ["a", "b"], "groups": groups, "posts": ["text"],
            "settings": {"schedule_times": times, "threads": 2},
        })
        manager._run(job)
        first = dict(seen[:2])
        second = dict(seen[2:])
        self.assertEqual(second, {"a": first["b"], "b": first["a"]})
        self.assertEqual((job.total, job.success, job.total_steps, job.status), (8, 8, 16, "COMPLETED"))

    def test_shared_post_mode_assigns_every_group_to_each_account(self):
        now = (datetime.now() - timedelta(minutes=1)).isoformat(timespec="seconds")
        groups = [{"key": str(index), "url": f"https://www.facebook.com/groups/{index}"} for index in range(4)]
        manager = CampaignManager(persistence=MagicMock())
        manager._load_accounts = MagicMock(return_value={uid: {"uid": uid} for uid in ("a", "b")})
        seen = []
        manager._run_account = lambda job, account, assigned: seen.append((account["uid"], {g["key"] for g in assigned}))
        job = CampaignJob(id="shared-post-test", owner="owner", payload={
            "action_type": "POST", "account_uids": ["a", "b"], "groups": groups, "posts": ["text"],
            "settings": {"schedule_times": [now], "threads": 2, "post_routing_mode": "shared_dedupe", "post_phase_min": 0, "post_phase_max": 0},
        })
        manager._run(job)
        self.assertEqual(dict(seen), {"a": {str(i) for i in range(4)}, "b": {str(i) for i in range(4)}})

    def test_post_circuit_breaker_skips_remaining_groups_after_limit(self):
        class Poster:
            joins = []

            def __init__(self, account, cancel, log):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def join_group(self, group):
                self.joins.append(group["key"])
                return {"status": "ALREADY_MEMBER"}

            def post(self, group, content, media):
                return {"status": "FAILED", "message": "posting blocked"}

        groups = [{"key": str(index), "url": f"https://www.facebook.com/groups/{index}"} for index in range(3)]
        manager = CampaignManager(poster_factory=Poster, persistence=MagicMock())
        job = CampaignJob(id="post-circuit-test", owner="owner", payload={
            "action_type": "POST", "posts": ["text"], "settings": {"post_failure_limit": 2, "delay_min": 0, "delay_max": 0},
        })
        manager._run_account(job, {"uid": "a"}, groups)
        self.assertEqual(Poster.joins, ["0", "1"])
        self.assertEqual([item["status"] for item in job.results], ["FAILED", "FAILED", "SKIPPED"])


if __name__ == "__main__":
    unittest.main()
