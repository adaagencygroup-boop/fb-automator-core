"""Regression tests for Module 7 account protection & anti-spam posting controls."""

import hashlib
import os
import re
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from PIL import Image
from pydantic import ValidationError

from modules.module_07_group_spam.app.schemas.request import CampaignInput
from modules.module_07_group_spam.app.services.campaign import (
    CampaignJob,
    CampaignManager,
    FacebookGroupPoster,
    add_invisible_anti_duplicate_chars,
    spin_text,
    transform_media_hash,
)


class PostSafetyTests(unittest.TestCase):
    def test_spin_text_resolves_flat_and_nested_spintax(self):
        out = spin_text("{Xin chào|Chào} {cả nhà|{mọi người|các bạn}}!")
        self.assertNotIn("{", out)
        self.assertNotIn("}", out)
        self.assertIn(out, {
            "Xin chào cả nhà!",
            "Xin chào mọi người!",
            "Xin chào các bạn!",
            "Chào cả nhà!",
            "Chào mọi người!",
            "Chào các bạn!",
        })

    def test_invisible_chars_preserve_visible_text_and_change_bytes(self):
        original = "Chào cả nhà mình chia sẻ cơ hội việc làm online uy tín"
        transformed = add_invisible_anti_duplicate_chars(original)
        self.assertNotEqual(transformed, original)
        self.assertEqual(re.sub(r"[\u200b\u200c]", "", transformed), original)

    def test_transform_media_hash_strips_exif_and_changes_file_hash(self):
        fd, src_path = tempfile.mkstemp(prefix="m7_src_", suffix=".jpg")
        os.close(fd)
        temp_out = None
        try:
            img = Image.new("RGB", (64, 64), color=(120, 180, 220))
            exif = img.getexif()
            exif[0x010F] = "TestCamera"
            img.save(src_path, format="JPEG", exif=exif)
            with open(src_path, "rb") as f:
                src_hash = hashlib.sha256(f.read()).hexdigest()

            temp_out, is_temp = transform_media_hash(src_path)
            self.assertTrue(is_temp)
            self.assertTrue(os.path.exists(temp_out))
            with open(temp_out, "rb") as f:
                out_hash = hashlib.sha256(f.read()).hexdigest()
            self.assertNotEqual(out_hash, src_hash)

            with Image.open(temp_out) as clean_img:
                self.assertEqual(len(clean_img.getexif()), 0)
                self.assertLess(clean_img.size[0], 64)
                self.assertLess(clean_img.size[1], 64)
        finally:
            if os.path.exists(src_path):
                os.remove(src_path)
            if temp_out and os.path.exists(temp_out):
                os.remove(temp_out)

    def test_run_account_invokes_warmup_and_transforms_post_content(self):
        warmups = []
        posted_contents = []

        class Poster:
            def __init__(self, account, cancel, log):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def warmup_feed(self):
                warmups.append(True)
                return {"duration": 25, "liked": 1, "target_likes": 1}

            def join_group(self, group):
                return {"status": "ALREADY_MEMBER"}

            def post(self, group, content, media):
                posted_contents.append(content)
                return {"status": "SUCCESS", "message": "ok"}

        manager = CampaignManager(poster_factory=Poster, persistence=MagicMock())
        job = CampaignJob(id="safety-test", owner="37", payload={
            "action_type": "POST",
            "posts": ["{Chào|Hello} cả nhà hôm nay nhé"],
            "media": [],
            "settings": {
                "delay_min": 0,
                "delay_max": 0,
                "post_warm_interaction": True,
                "post_transform_content": True,
            },
        })
        group = {"key": "g1", "url": "https://www.facebook.com/groups/g1"}
        manager._run_account(job, {"uid": "100049941467173"}, [group])

        self.assertEqual(len(warmups), 1)
        self.assertEqual(len(posted_contents), 1)
        self.assertNotIn("{", posted_contents[0])
        self.assertTrue(any(ch in posted_contents[0] for ch in ("\u200b", "\u200c")))

    def test_warmup_feed_clicks_vietnamese_reaction_buttons_on_distinct_posts(self):
        class FakeLikeBtn:
            def __init__(self, btn_id: str, label: str):
                self.id = btn_id
                self._label = label
                self.clicked = 0

            def is_displayed(self):
                return True

            def get_attribute(self, name: str):
                if name == "aria-label":
                    return self._label
                return None

        btn1 = FakeLikeBtn("b1", "Bày tỏ cảm xúc Thích về bài viết của Thành viên ẩn danh")
        btn2 = FakeLikeBtn("b2", "Bày tỏ cảm xúc Thích về bài viết của Meta for Developers")
        captured_xpath = {}

        class FakeFeedDriver:
            current_url = "https://www.facebook.com/"

            def get(self, url: str):
                self.current_url = url

            def find_elements(self, by, xpath: str):
                captured_xpath["xpath"] = xpath
                return [btn1, btn2]

            def execute_script(self, script: str, *args):
                if script == "return document.readyState":
                    return "complete"
                if "arguments[0].click()" in script and args:
                    args[0].clicked += 1
                return None

        cancel = threading.Event()
        cancel.wait = lambda timeout=None: False
        poster = FacebookGroupPoster({"uid": "100027652382833"}, cancel, lambda *a, **kw: None)
        poster.driver = FakeFeedDriver()
        clock = {"t": 0.0}

        def fake_monotonic():
            clock["t"] += 0.3
            return clock["t"]

        with patch("modules.module_07_group_spam.app.services.campaign.time.monotonic", side_effect=fake_monotonic):
            res = poster.warmup_feed(min_seconds=2, max_seconds=2, min_likes=2, max_likes=2)

        self.assertIn("Bày tỏ cảm xúc Thích", captured_xpath["xpath"])
        self.assertIn("not(contains(@aria-label,'Gỡ'))", captured_xpath["xpath"])
        self.assertEqual(res["liked"], 2)
        self.assertEqual(btn1.clicked, 1)
        self.assertEqual(btn2.clicked, 1)

    def test_circuit_breaker_trips_and_skips_post_group_delay_and_remaining_groups(self):
        waits = []
        posted_groups = []

        class FailingPoster:
            def __init__(self, account, cancel, log):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def join_group(self, group):
                return {"status": "ALREADY_MEMBER"}

            def post(self, group, content, media):
                posted_groups.append(group["key"])
                return {"status": "FAILED", "message": "Bị chặn đăng bài"}

        manager = CampaignManager(poster_factory=FailingPoster, persistence=MagicMock())
        manager._wait = lambda cancel, delay: waits.append(delay) or False
        job = CampaignJob(id="cb-test", owner="37", payload={
            "action_type": "POST",
            "posts": ["Nội dung test"],
            "media": [],
            "settings": {
                "delay_min": 45,
                "delay_max": 45,
                "post_failure_limit": 2,
                "post_warm_interaction": False,
                "post_transform_content": False,
            },
        })
        groups = [
            {"key": "g1", "url": "https://www.facebook.com/groups/g1"},
            {"key": "g2", "url": "https://www.facebook.com/groups/g2"},
            {"key": "g3", "url": "https://www.facebook.com/groups/g3"},
            {"key": "g4", "url": "https://www.facebook.com/groups/g4"},
        ]
        manager._run_account(job, {"uid": "100027652382833"}, groups)

        self.assertEqual(posted_groups, ["g1", "g2"])
        # Only 1 delay between g1->g2; no delay slept after g2 trips the circuit breaker.
        self.assertEqual(waits, [45])
        self.assertEqual([r["status"] for r in job.results], ["FAILED", "FAILED", "SKIPPED", "SKIPPED"])

    def test_stagger_phase_uses_slot_start_time_and_avoids_double_sleeping_queued_accounts(self):
        waited_phases = []

        class InstantPoster:
            def __init__(self, account, cancel, log):
                self.uid = account["uid"]

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def join_group(self, group):
                return {"status": "ALREADY_MEMBER"}

            def post(self, group, content, media):
                return {"status": "SUCCESS", "message": "ok"}

        manager = CampaignManager(poster_factory=InstantPoster, persistence=MagicMock())
        manager._load_accounts = lambda uids, owner: {uid: {"uid": uid, "id": idx} for idx, uid in enumerate(uids, 1)}

        def fake_wait(cancel, seconds):
            waited_phases.append(round(seconds, 1))
            return False

        manager._wait = fake_wait
        clock = {"now": 100.0}

        def fake_monotonic():
            # Each call advances only trivially unless we advance in run_account simulation,
            # so let's verify account 1 already slept past slot_started_at + phase_delay.
            return clock["now"]

        orig_run_account = manager._run_account

        def timed_run_account(job, account, groups):
            if account["uid"] == "u1":
                # Simulate u1 running for 15s on threads=1 before u2 starts from queue.
                clock["now"] += 15.0
            return orig_run_account(job, account, groups)

        manager._run_account = timed_run_account

        job = CampaignJob(id="phase-test", owner="37", payload={
            "action_type": "POST",
            "posts": ["Nội dung"],
            "media": [],
            "account_uids": ["u1", "u2"],
            "accounts": [
                {"uid": "u1", "id": 1},
                {"uid": "u2", "id": 2},
            ],
            "groups": [
                {"key": "g1", "url": "https://www.facebook.com/groups/g1"},
                {"key": "g2", "url": "https://www.facebook.com/groups/g2"},
            ],
            "settings": {
                "threads": 1,
                "delay_min": 0,
                "delay_max": 0,
                "post_phase_min": 10,
                "post_phase_max": 10,
                "post_failure_limit": 3,
                "post_warm_interaction": False,
                "post_transform_content": False,
            },
        })

        with patch("modules.module_07_group_spam.app.services.campaign.time.monotonic", side_effect=fake_monotonic):
            manager._run(job)

        # u1 had phase_delay=0; u2 had phase_delay=10, and since u1 already ran 15s in threads=1, u2 skips phase wait!
        self.assertEqual(waited_phases, [])

    def test_transform_media_hash_applies_exif_orientation_and_preserves_rgba_alpha(self):
        fd_portrait, portrait_src = tempfile.mkstemp(prefix="m7_orient_", suffix=".jpg")
        fd_rgba, rgba_src = tempfile.mkstemp(prefix="m7_rgba_", suffix=".webp")
        os.close(fd_portrait)
        os.close(fd_rgba)
        portrait_out = None
        rgba_out = None
        try:
            # 80x40 pixels stored sideways with EXIF Orientation=6 (rotate 90 CW -> 40x80 portrait).
            landscape_raw = Image.new("RGB", (80, 40), color=(30, 120, 210))
            exif = landscape_raw.getexif()
            exif[0x0112] = 6
            landscape_raw.save(portrait_src, format="JPEG", exif=exif)

            portrait_out, portrait_is_temp = transform_media_hash(portrait_src)
            self.assertTrue(portrait_is_temp)
            with Image.open(portrait_out) as oriented:
                self.assertGreater(oriented.size[1], oriented.size[0])
                self.assertEqual(len(oriented.getexif()), 0)

            rgba_img = Image.new("RGBA", (50, 50), color=(255, 0, 0, 0))
            rgba_img.save(rgba_src, format="WEBP")
            rgba_out, rgba_is_temp = transform_media_hash(rgba_src)
            self.assertTrue(rgba_is_temp)
            self.assertTrue(rgba_out.endswith(".png"))
            with Image.open(rgba_out) as clean_rgba:
                self.assertEqual(clean_rgba.mode, "RGBA")
                self.assertEqual(clean_rgba.getpixel((0, 0))[3], 0)
        finally:
            for path in (portrait_src, rgba_src, portrait_out, rgba_out):
                if path and os.path.exists(path):
                    os.remove(path)

    def test_invisible_chars_do_not_corrupt_urls_or_hashtags_and_composer_matches_stripped_text(self):
        original = "Xem thêm tại https://example.com/job-online #ViecLamOnline @admin"
        transformed = add_invisible_anti_duplicate_chars(original)
        self.assertIn("https://example.com/job-online", transformed)
        self.assertIn("#ViecLamOnline", transformed)
        self.assertIn("@admin", transformed)
        self.assertTrue(any(ch in transformed for ch in ("\u200b", "\u200c")))
        self.assertEqual(re.sub(r"[\u200b\u200c]", "", transformed), original)

        only_links = "https://example.com #ViecLam @user"
        self.assertEqual(add_invisible_anti_duplicate_chars(only_links), only_links)

        self.assertTrue(FacebookGroupPoster._matches_composer_text(original, transformed))

    def test_warmup_checkpoint_aborts_account_and_warmup_respects_pause(self):
        post_attempts = []

        class CheckpointPoster:
            def __init__(self, account, cancel, log):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def warmup_feed(self):
                raise RuntimeError("Tài khoản bị đăng xuất hoặc checkpoint")

            def join_group(self, group):
                return {"status": "ALREADY_MEMBER"}

            def post(self, group, content, media):
                post_attempts.append(group["key"])
                return {"status": "SUCCESS"}

        manager = CampaignManager(poster_factory=CheckpointPoster, persistence=MagicMock())
        job = CampaignJob(id="warmup-cp", owner="37", payload={
            "action_type": "POST",
            "posts": ["Nội dung"],
            "media": [],
            "settings": {"post_warm_interaction": True, "delay_min": 0, "delay_max": 0},
        })
        groups = [
            {"key": "g1", "url": "https://www.facebook.com/groups/g1"},
            {"key": "g2", "url": "https://www.facebook.com/groups/g2"},
        ]
        manager._run_account(job, {"uid": "100027652382833"}, groups)

        self.assertEqual(post_attempts, [])
        self.assertEqual([r["status"] for r in job.results], ["FAILED", "FAILED"])

        # Pause extension check in _wait_pause_or_cancel
        cancel = threading.Event()
        poster = FacebookGroupPoster({"uid": "100027652382833"}, cancel, lambda *a, **kw: None)
        poster.resume_event = threading.Event()
        poster.resume_event.clear()

        def resume_soon():
            time.sleep(0.08)
            poster.resume_event.set()

        t = threading.Thread(target=resume_soon, daemon=True)
        t.start()
        paused = poster._wait_pause_or_cancel(0.02)
        t.join(timeout=2)
        self.assertGreaterEqual(paused, 0.05)

    def test_circuit_breaker_counts_multi_comment_steps_and_persists_across_slots(self):
        opened_sessions = []

        class FailingCommentPoster:
            def __init__(self, account, cancel, log):
                opened_sessions.append(account["uid"])

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def join_group(self, group):
                return {"status": "ALREADY_MEMBER"}

            def comment(self, group, content, media, **_kwargs):
                return {"status": "FAILED", "message": "Bị chặn bình luận"}

        now = datetime.now()
        times = [(now - timedelta(minutes=offset)).isoformat(timespec="seconds") for offset in (2, 1)]
        groups = [
            {"key": "g1", "url": "https://www.facebook.com/groups/g1"},
            {"key": "g2", "url": "https://www.facebook.com/groups/g2"},
        ]
        manager = CampaignManager(poster_factory=FailingCommentPoster, persistence=MagicMock())
        manager._wait = lambda cancel, delay: False
        manager._load_accounts = MagicMock(return_value={"acc-1": {"uid": "acc-1"}})
        job = CampaignJob(
            id="cb-multi-slot",
            owner="37",
            payload={
                "action_type": "COMMENT",
                "account_uids": ["acc-1"],
                "groups": groups,
                "posts": ["Bình luận test"],
                "media": [],
                "settings": {
                    "schedule_times": times,
                    "threads": 1,
                    "delay_min": 0,
                    "delay_max": 0,
                    "comments_per_group": 3,
                    "comment_failure_limit": 2,
                    "comment_warm_interaction": False,
                    "comment_transform_content": False,
                },
            },
        )
        manager._run(job)

        # Only 1 browser session opened in slot 1; slot 2 was skipped without opening Chrome.
        self.assertEqual(opened_sessions, ["acc-1"])
        # Total = 2 slots * 2 groups * 3 comments = 12; Total steps = 2 * 2 * (1 + 3) = 16.
        self.assertEqual((job.total, job.completed, job.failed, job.skipped), (12, 12, 2, 10))
        self.assertEqual((job.total_steps, job.completed_steps), (16, 16))
        self.assertEqual(job.public()["progress"], 100)

    def test_phase_delay_excludes_paused_duration(self):
        waited_phases = []

        class InstantPoster:
            def __init__(self, account, cancel, log):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def join_group(self, group):
                return {"status": "ALREADY_MEMBER"}

            def post(self, group, content, media):
                return {"status": "SUCCESS", "message": "ok"}

        manager = CampaignManager(poster_factory=InstantPoster, persistence=MagicMock())
        manager._load_accounts = lambda uids, owner: {uid: {"uid": uid, "id": idx} for idx, uid in enumerate(uids, 1)}

        def fake_wait(cancel, seconds):
            waited_phases.append(round(seconds, 1))
            return False

        manager._wait = fake_wait
        clock = {"now": 100.0}

        def fake_monotonic():
            return clock["now"]

        orig_run_account = manager._run_account
        job = CampaignJob(id="pause-phase", owner="37", payload={
            "action_type": "POST",
            "posts": ["Nội dung"],
            "media": [],
            "account_uids": ["u1", "u2"],
            "groups": [
                {"key": "g1", "url": "https://www.facebook.com/groups/g1"},
                {"key": "g2", "url": "https://www.facebook.com/groups/g2"},
            ],
            "settings": {
                "threads": 1,
                "delay_min": 0,
                "delay_max": 0,
                "post_phase_min": 20,
                "post_phase_max": 20,
                "post_failure_limit": 3,
                "post_warm_interaction": False,
                "post_transform_content": False,
            },
        })
        manager.jobs[job.id] = job

        def timed_run_account(curr_job, account, groups):
            if account["uid"] == "u1":
                # 5s active work, then paused for 100s, then resumed.
                clock["now"] += 5.0
                curr_job.status = "RUNNING"
                with patch("modules.module_07_group_spam.app.services.campaign.time.monotonic", side_effect=fake_monotonic):
                    manager.pause(curr_job.id, "37")
                    clock["now"] += 100.0
                    manager.resume(curr_job.id, "37")
            return orig_run_account(curr_job, account, groups)

        manager._run_account = timed_run_account
        with patch("modules.module_07_group_spam.app.services.campaign.time.monotonic", side_effect=fake_monotonic):
            manager._run(job)

        # Out of 105s wall elapsed, 100s was paused -> only 5s active -> u2 still waits 15s!
        self.assertEqual(waited_phases, [15.0])

    def test_request_schema_strictly_parses_post_and_comment_safety_booleans(self):
        post_item = CampaignInput(
            action_type="POST",
            account_uids=["acc-1"],
            groups=[{"url": "https://facebook.com/groups/g1"}],
            posts=["Nội dung"],
            settings={
                "post_warm_interaction": "false",
                "post_transform_content": "true",
            },
        )
        self.assertIs(post_item.settings["post_warm_interaction"], False)
        self.assertIs(post_item.settings["post_transform_content"], True)

        comment_item = CampaignInput(
            action_type="COMMENT",
            account_uids=["acc-1"],
            groups=[{"url": "https://facebook.com/groups/g1"}],
            posts=["Bình luận"],
            settings={
                "comment_warm_interaction": "false",
                "comment_transform_content": "on",
            },
        )
        self.assertIs(comment_item.settings["comment_warm_interaction"], False)
        self.assertIs(comment_item.settings["comment_transform_content"], True)

        with self.assertRaises(ValidationError):
            CampaignInput(
                action_type="POST",
                account_uids=["acc-1"],
                groups=[{"url": "https://facebook.com/groups/g1"}],
                posts=["Nội dung"],
                settings={"post_warm_interaction": "invalid_bool"},
            )


if __name__ == "__main__":
    unittest.main()
