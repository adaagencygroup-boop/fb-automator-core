"""Module 7 browser visibility settings and driver behavior."""

import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from modules.module_07_group_spam.app.core.settings import GroupSettingsStore
from modules.module_07_group_spam.app.services.campaign import FacebookGroupPoster


class BrowserVisibilityTests(unittest.TestCase):
    def test_visibility_setting_is_saved_and_restored(self):
        with tempfile.TemporaryDirectory() as directory:
            store = GroupSettingsStore(Path(directory) / "settings.json")
            self.assertFalse(store.public()["headless"])
            store.save(model="gpt-4o", threads=2, headless=True, rest_minutes=10, max_posts=10)
            self.assertTrue(GroupSettingsStore(store.path).public()["headless"])

    def test_poster_passes_visibility_to_chrome(self):
        from modules.module_02_account_manager import automation
        from modules.module_02_account_manager.security import encryption

        for headless in (False, True):
            with self.subTest(headless=headless), patch.object(
                automation, "create_driver", return_value=MagicMock()
            ) as create_driver, patch.object(
                automation, "ensure_logged_in", return_value={"success": True}
            ), patch.object(automation, "get_profile_lock", return_value=threading.Lock()), patch.object(
                automation, "close_driver_for_uid"
            ), patch.object(encryption, "decrypt_data", return_value=""):
                poster = FacebookGroupPoster({"uid": "test-account"}, threading.Event(), lambda *_: None)
                poster.headless = headless
                with poster:
                    self.assertEqual(create_driver.call_args.kwargs["headless"], headless)


if __name__ == "__main__":
    unittest.main()
