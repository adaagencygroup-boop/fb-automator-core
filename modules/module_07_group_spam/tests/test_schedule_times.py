"""Scheduled Module 7 campaigns run every selected time slot."""

import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

from modules.module_07_group_spam.app.services.campaign import (
    CampaignJob,
    CampaignManager,
    _extract_schedule_times,
    _parse_schedule_datetime,
)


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

    def test_timezone_parsing_and_duplicate_instant_detection(self):
        utc_dt = _parse_schedule_datetime("2026-12-04T08:00:00Z")
        vn_dt = _parse_schedule_datetime("2026-12-04T15:00:00+07:00")
        naive_dt = _parse_schedule_datetime("2026-12-04T15:00")

        self.assertIsNotNone(utc_dt.tzinfo)
        self.assertIsNotNone(vn_dt.tzinfo)
        self.assertIsNotNone(naive_dt.tzinfo)
        self.assertEqual(utc_dt.astimezone(timezone.utc), vn_dt.astimezone(timezone.utc))

        with self.assertRaises(ValueError):
            _extract_schedule_times({
                "schedule_times": [
                    "2026-12-04T08:00:00Z",
                    "2026-12-04T15:00:00+07:00",
                ]
            })

    def test_scheduled_campaign_does_not_block_concurrent_or_immediate_start(self):
        persistence = MagicMock()
        persistence.initialize_run.side_effect = [
            ("camp-1", 1),
            ("camp-2", 1),
            ("camp-3", 1),
        ]
        manager = CampaignManager(persistence=persistence)
        manager._load_accounts = MagicMock(return_value={"account-1": {"uid": "account-1"}})
        immediate_done = threading.Event()

        def run_account(job, account, groups):
            job.completed += len(groups)
            job.success += len(groups)
            job.completed_steps += 2 * len(groups)
            immediate_done.set()

        manager._run_account = run_account
        now = datetime.now().astimezone()
        end_of_day = now.replace(hour=23, minute=59, second=55, microsecond=0)
        later = min(now + timedelta(seconds=180), end_of_day).isoformat(timespec="seconds")
        sooner = min(now + timedelta(seconds=90), end_of_day - timedelta(seconds=10)).isoformat(timespec="seconds")

        base_payload = {
            "account_uids": ["account-1"],
            "groups": [{"url": "https://www.facebook.com/groups/test"}],
            "posts": ["Nội dung thử"],
            "media": [],
            "settings": {"threads": 1},
        }
        job1 = manager.start({**base_payload, "name": "Lịch 2", "settings": {"threads": 1, "schedule_times": [later]}}, "owner-a")
        job2 = manager.start({**base_payload, "name": "Lịch 1", "settings": {"threads": 1, "schedule_times": [sooner]}}, "owner-a")
        job3 = manager.start({**base_payload, "name": "Chạy ngay"}, "owner-a")

        try:
            self.assertEqual(job1["status"], "SCHEDULED")
            self.assertEqual(job2["status"], "SCHEDULED")
            self.assertTrue(immediate_done.wait(timeout=3))
            deadline = time.monotonic() + 3.0
            while manager.get(job3["job_id"], "owner-a")["status"] != "COMPLETED" and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertEqual(manager.get(job3["job_id"], "owner-a")["status"], "COMPLETED")

            scheduled = manager.list_scheduled("owner-a")
            self.assertEqual([item["campaign_name"] for item in scheduled], ["Lịch 1", "Lịch 2"])
        finally:
            manager.stop(job1["job_id"], "owner-a")
            manager.stop(job2["job_id"], "owner-a")

    def test_waking_scheduled_job_waits_for_executing_job_to_finish(self):
        persistence = MagicMock()
        manager = CampaignManager(persistence=persistence)
        manager._load_accounts = MagicMock(return_value={"account-1": {"uid": "account-1"}})

        executing = CampaignJob(id="running-job", owner="owner-a", payload={}, status="RUNNING")
        manager.jobs[executing.id] = executing
        manager.active_by_owner["owner-a"] = executing.id

        runs = []

        def run_account(job, account, groups):
            runs.append(account["uid"])
            job.completed += len(groups)
            job.success += len(groups)
            job.completed_steps += 2 * len(groups)

        manager._run_account = run_account
        due_time = (datetime.now().astimezone() - timedelta(seconds=1)).isoformat(timespec="seconds")
        scheduled = CampaignJob(
            id="waking-job",
            owner="owner-a",
            status="SCHEDULED",
            payload={
                "account_uids": ["account-1"],
                "groups": [{"url": "https://www.facebook.com/groups/test"}],
                "posts": ["Nội dung thử"],
                "media": [],
                "settings": {"schedule_times": [due_time], "threads": 1},
            },
        )
        manager.jobs[scheduled.id] = scheduled

        worker = threading.Thread(target=manager._run, args=(scheduled,), daemon=True)
        worker.start()

        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if any("đang có chiến dịch khác chạy" in entry["message"] for entry in scheduled.logs):
                break
            time.sleep(0.02)
        self.assertEqual(runs, [])

        executing.status = "COMPLETED"
        worker.join(timeout=5)
        self.assertEqual(runs, ["account-1"])
        self.assertEqual(scheduled.status, "COMPLETED")

    def test_recover_scheduled_runs_restores_future_slots_finalizes_expired_and_is_idempotent(self):
        now = datetime.now().astimezone()
        end_of_day = now.replace(hour=23, minute=59, second=55, microsecond=0)
        past_slot = (now - timedelta(minutes=20)).isoformat(timespec="seconds")
        future_slot = min(now + timedelta(seconds=120), end_of_day).isoformat(timespec="seconds")

        pending_rows = [
            {
                "run_id": "expired-run",
                "campaign_id": "camp-exp",
                "run_number": 1,
                "owner_key": "owner-a",
                "campaign_name": "Lịch đã qua",
                "action_type": "POST",
                "started_at": None,
                "config_json": {
                    "account_uids": ["account-1"],
                    "groups": [{"url": "https://www.facebook.com/groups/test"}],
                    "posts": ["Nội dung thử"],
                    "settings": {"schedule_times": [past_slot], "threads": 1},
                },
            },
            {
                "run_id": "future-run",
                "campaign_id": "camp-fut",
                "run_number": 2,
                "owner_key": "owner-a",
                "campaign_name": "Lịch tương lai",
                "action_type": "POST",
                "started_at": None,
                "config_json": {
                    "account_uids": ["account-1"],
                    "groups": [{"url": "https://www.facebook.com/groups/test"}],
                    "posts": ["Nội dung thử"],
                    "settings": {"schedule_times": [past_slot, future_slot], "threads": 1},
                },
            },
        ]
        def finalize_mock(run_id, **_kwargs):
            pending_rows[:] = [item for item in pending_rows if item["run_id"] != run_id]

        persistence = MagicMock()
        persistence.load_pending_scheduled_runs.side_effect = lambda: list(pending_rows)
        persistence.mark_run_finished.side_effect = finalize_mock
        manager = CampaignManager(persistence=persistence)
        manager._load_accounts = MagicMock(return_value={"account-1": {"uid": "account-1"}})

        try:
            count_first = manager.recover_scheduled_runs()
            count_second = manager.recover_scheduled_runs()

            self.assertEqual(count_first, 1)
            self.assertEqual(count_second, 0)
            persistence.mark_run_finished.assert_called_once()
            self.assertEqual(persistence.mark_run_finished.call_args.args[0], "expired-run")
            persistence.register_recovered_run.assert_called_once()

            recovered = manager.get("future-run", "owner-a")
            self.assertIsNotNone(recovered)
            self.assertEqual(recovered["status"], "SCHEDULED")
            self.assertEqual(len(recovered["schedule_times"]), 1)
        finally:
            manager.stop("future-run", "owner-a")

    def test_schedule_times_rejects_non_today_date_and_recovery_skips_other_days(self):
        now = datetime.now().astimezone()
        tomorrow = (now + timedelta(days=1)).isoformat(timespec="seconds")
        yesterday = (now - timedelta(days=1)).isoformat(timespec="seconds")

        persistence = MagicMock()
        manager = CampaignManager(persistence=persistence)
        base_payload = {
            "account_uids": ["account-1"],
            "groups": [{"url": "https://www.facebook.com/groups/test"}],
            "posts": ["Nội dung thử"],
            "media": [],
            "settings": {"threads": 1},
        }

        for invalid_slot in (tomorrow, yesterday):
            with self.assertRaisesRegex(ValueError, "ngày hôm nay"):
                manager.start(
                    {
                        **base_payload,
                        "settings": {"threads": 1, "schedule_date": "2099-01-01", "schedule_times": [invalid_slot]},
                    },
                    "owner-a",
                )

        # Even if schedule_date is passed with an immediate run, it is stripped before saving.
        persistence.initialize_run.return_value = ("camp-strip", 1)
        immediate_done = threading.Event()
        manager._load_accounts = MagicMock(return_value={"account-1": {"uid": "account-1"}})
        manager._run_account = lambda *_args: immediate_done.set()
        job = manager.start(
            {
                **base_payload,
                "settings": {"threads": 1, "schedule_date": "2099-01-01"},
            },
            "owner-a",
        )
        self.assertTrue(immediate_done.wait(timeout=3))
        saved_config = persistence.initialize_run.call_args.kwargs["config"]
        self.assertNotIn("schedule_date", saved_config.get("settings") or {})

        # Persisted rows from another day (e.g. tomorrow) are finalized instead of recovered.
        persistence.load_pending_scheduled_runs.return_value = [
            {
                "run_id": "tomorrow-run",
                "campaign_id": "camp-tmr",
                "run_number": 1,
                "owner_key": "owner-a",
                "campaign_name": "Lịch ngày khác",
                "action_type": "POST",
                "started_at": None,
                "config_json": {
                    **base_payload,
                    "settings": {"schedule_times": [tomorrow], "threads": 1},
                },
            }
        ]
        self.assertEqual(manager.recover_scheduled_runs(), 0)
        persistence.mark_run_finished.assert_called_once()
        self.assertEqual(persistence.mark_run_finished.call_args.args[0], "tomorrow-run")
        manager.stop(job["job_id"], "owner-a")


if __name__ == "__main__":
    unittest.main()
