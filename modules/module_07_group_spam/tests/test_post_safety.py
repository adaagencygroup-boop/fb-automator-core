"""Regression tests for Module 7 account protection & anti-spam posting controls."""

import hashlib
import os
import re
import tempfile
import unittest
from unittest.mock import MagicMock

from PIL import Image

from modules.module_07_group_spam.app.services.campaign import (
    CampaignJob,
    CampaignManager,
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


if __name__ == "__main__":
    unittest.main()
