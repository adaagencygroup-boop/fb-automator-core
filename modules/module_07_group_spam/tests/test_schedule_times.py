"""Scheduled Module 7 campaigns run every selected time slot."""

import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock

from modules.module_07_group_spam.app.services.campaign import CampaignJob, CampaignManager


class ScheduleTimesTests(unittest.TestCase):
    def test_each_time_slot_runs_a_full_campaign_and_counts_progress(self):
        now = datetime.now()
        times = [(now - timedelta(minutes=offset)).isoformat(timespec="seconds") for offset in (1, 2)]
        persistence = MagicMock()
        manager = CampaignManager(persistence=persistence)
        manager._load_accounts = MagicMock(return_value={"account-1": {"uid": "account-1"}})
        runs = []

        def run_account(job, account, groups):
            runs.append((account["uid"], len(groups)))
            job.completed += len(groups)
            job.success += len(groups)
            job.completed_steps += 2 * len(groups)

        manager._run_account = run_account
        job = CampaignJob(
            id="schedule-test", owner="test", payload={
                "account_uids": ["account-1"],
                "groups": [{"url": "https://www.facebook.com/groups/test"}],
                "posts": ["Nội dung thử"],
                "media": [],
                "settings": {"schedule_times": times, "threads": 1},
            },
        )

        manager._run(job)

        self.assertEqual(runs, [("account-1", 1), ("account-1", 1)])
        self.assertEqual((job.total, job.completed, job.success, job.completed_steps), (2, 2, 2, 4))
        self.assertEqual(job.status, "COMPLETED")
        self.assertEqual(job.public()["progress"], 100)


if __name__ == "__main__":
    unittest.main()
