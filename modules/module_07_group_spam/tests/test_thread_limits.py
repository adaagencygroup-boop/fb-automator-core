"""Regression tests for Module 7 concurrent Chrome thread limits and queueing."""

import threading
import time
import unittest
from unittest.mock import MagicMock, patch

from modules.module_07_group_spam.app.core.constants import DEFAULT_THREADS, MAX_THREADS
from modules.module_07_group_spam.app.services.campaign import CampaignJob, CampaignManager


class ThreadLimitTests(unittest.TestCase):
    def test_default_threads_is_one_and_max_is_ten(self):
        self.assertEqual(DEFAULT_THREADS, 1)
        self.assertEqual(MAX_THREADS, 10)

    def test_eleven_accounts_cap_concurrency_at_ten_and_queue_eleventh(self):
        runner = CampaignManager(persistence=MagicMock())
        uids = [f"acc-{i}" for i in range(1, 12)]
        accounts = {uid: {"uid": uid, "cookie": "c_user=1; xs=1"} for uid in uids}
        groups = [{"uid": f"grp-{i}", "name": f"Group {i}", "url": f"https://facebook.com/groups/{i}"} for i in range(1, 12)]
        payload = {
            "action_type": "POST",
            "account_uids": uids,
            "groups": groups,
            "posts": ["Hello"],
            "settings": {"threads": 15},
        }
        job = CampaignJob(id="test-11-acc", owner="37", payload=payload)

        active = 0
        max_active = 0
        processed = []
        lock = threading.Lock()

        def fake_run_account(_job, account, items):
            nonlocal active, max_active
            with lock:
                active += 1
                max_active = max(max_active, active)
            time.sleep(0.03)
            with lock:
                processed.append(account["uid"])
                active -= 1

        with patch.object(runner, "_load_accounts", return_value=accounts), patch.object(
            runner, "_sync_run"
        ), patch.object(runner, "_run_account", side_effect=fake_run_account):
            runner._run(job)

        self.assertEqual(len(processed), 11)
        self.assertLessEqual(max_active, 10)
        self.assertTrue(
            any("10 luồng Chrome song song (1 tài khoản xếp hàng đợi" in entry["message"] for entry in job.logs)
        )

    def test_omitted_threads_defaults_to_one_worker(self):
        runner = CampaignManager(persistence=MagicMock())
        uids = [f"acc-{i}" for i in range(1, 4)]
        accounts = {uid: {"uid": uid, "cookie": "c_user=1; xs=1"} for uid in uids}
        groups = [{"uid": f"grp-{i}", "name": f"Group {i}", "url": f"https://facebook.com/groups/{i}"} for i in range(1, 4)]
        payload = {
            "action_type": "POST",
            "account_uids": uids,
            "groups": groups,
            "posts": ["Hello"],
            "settings": {},
        }
        job = CampaignJob(id="test-default-1", owner="37", payload=payload)

        active = 0
        max_active = 0
        lock = threading.Lock()

        def fake_run_account(_job, account, items):
            nonlocal active, max_active
            with lock:
                active += 1
                max_active = max(max_active, active)
            time.sleep(0.01)
            with lock:
                active -= 1

        with patch.object(runner, "_load_accounts", return_value=accounts), patch.object(
            runner, "_sync_run"
        ), patch.object(runner, "_run_account", side_effect=fake_run_account):
            runner._run(job)

        self.assertEqual(max_active, 1)
        self.assertTrue(any("với 1 luồng Chrome song song" in entry["message"] for entry in job.logs))


if __name__ == "__main__":
    unittest.main()
