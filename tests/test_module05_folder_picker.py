import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from modules.module_05_page_manager import picker_helper
from modules.module_05_page_manager.routes_reels import select_reels_folder, SelectFolderRequest as ReelsSelectFolderRequest
from modules.module_05_page_manager.routes_download import select_folder_endpoint, SelectFolderRequest as DownloadSelectFolderRequest


class TestModule05FolderPicker(unittest.TestCase):
    def test_win32_runs_on_separate_sta_thread_and_normalizes_path(self):
        caller_tid = threading.get_ident()
        seen = {}
        with tempfile.TemporaryDirectory() as tmp_dir:
            def fake_win32(initial_dir="", title=""):
                seen["tid"] = threading.get_ident()
                seen["initial_dir"] = initial_dir
                seen["title"] = title
                return tmp_dir + os.sep

            with patch.object(sys, "platform", "win32"), \
                 patch.object(picker_helper, "pick_folder_win32", side_effect=fake_win32), \
                 patch.object(picker_helper, "pick_folder_powershell") as mock_ps:
                res = picker_helper.open_module05_folder_dialog(f'  "{tmp_dir}"  ', "Tiêu đề test")

            self.assertTrue(res["success"])
            self.assertFalse(res["busy"])
            self.assertEqual(res["error"], "")
            self.assertEqual(res["folder"], os.path.normpath(tmp_dir))
            self.assertNotEqual(seen["tid"], caller_tid)
            self.assertEqual(seen["initial_dir"], tmp_dir)
            self.assertEqual(seen["title"], "Tiêu đề test")
            mock_ps.assert_not_called()

    def test_user_cancel_returns_empty_without_powershell_fallback(self):
        with patch.object(sys, "platform", "win32"), \
             patch.object(picker_helper, "pick_folder_win32", return_value=""), \
             patch.object(picker_helper, "pick_folder_powershell") as mock_ps:
            res = picker_helper.open_module05_folder_dialog("", "Chọn thư mục")

        self.assertEqual(res, {"folder": "", "success": False, "busy": False, "error": ""})
        mock_ps.assert_not_called()

    def test_win32_exception_falls_back_to_powershell_with_300s_timeout(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            with patch.object(sys, "platform", "win32"), \
                 patch.object(picker_helper, "pick_folder_win32", side_effect=RuntimeError("COM failed")), \
                 patch.object(picker_helper, "pick_folder_powershell", return_value=tmp_dir) as mock_ps:
                res = picker_helper.open_module05_folder_dialog("", "Chọn thư mục")

            self.assertTrue(res["success"])
            self.assertFalse(res["busy"])
            self.assertEqual(res["error"], "")
            self.assertEqual(res["folder"], os.path.normpath(tmp_dir))
            mock_ps.assert_called_once_with("", "Chọn thư mục", timeout_sec=300)

    def test_shared_lock_blocks_concurrent_calls_across_reels_and_download(self):
        entered = threading.Event()
        release = threading.Event()
        results = {}

        with tempfile.TemporaryDirectory() as tmp_dir:
            def blocking_win32(initial_dir="", title=""):
                entered.set()
                release.wait(timeout=5)
                return tmp_dir

            def call_reels():
                results["reels"] = select_reels_folder(ReelsSelectFolderRequest(initial_dir=""))

            with patch.object(sys, "platform", "win32"), \
                 patch.object(picker_helper, "pick_folder_win32", side_effect=blocking_win32):
                t = threading.Thread(target=call_reels, daemon=True)
                t.start()
                self.assertTrue(entered.wait(timeout=3))

                download_res = select_folder_endpoint(DownloadSelectFolderRequest(initial_dir=""))
                release.set()
                t.join(timeout=3)

            self.assertFalse(download_res["success"])
            self.assertTrue(download_res["busy"])
            self.assertIn("đang mở", download_res["error"])
            self.assertTrue(results["reels"]["success"])
            self.assertEqual(results["reels"]["folder"], os.path.normpath(tmp_dir))

        # Lock must be released after completion
        with patch.object(sys, "platform", "win32"), \
             patch.object(picker_helper, "pick_folder_win32", return_value=""):
            after = select_folder_endpoint(DownloadSelectFolderRequest(initial_dir=""))
        self.assertFalse(after["busy"])


if __name__ == "__main__":
    unittest.main()
