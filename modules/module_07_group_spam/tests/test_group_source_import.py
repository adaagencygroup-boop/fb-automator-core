"""Regression checks for importing group URLs when Facebook metadata is unavailable."""

import unittest
from unittest.mock import patch

from modules.module_07_group_spam.app.services import group_source


class GroupSourceImportTests(unittest.TestCase):
    def test_valid_links_remain_selectable_without_scraped_metadata(self):
        links = [
            "https://www.facebook.com/groups/1326566847409627",
            "https://www.facebook.com/groups/internships.vietnam",
            "https://www.facebook.com/groups/147054325978166",
            "https://www.facebook.com/groups/jobsbytrinhmys",
            "https://www.facebook.com/groups/521522264622753",
        ]
        with patch.object(group_source, "get_cached_scanned_groups", return_value={}), patch.object(
            group_source, "scrape_real_groups_via_browser", return_value={}
        ):
            result = group_source.parse_group_file_content("\n".join(links), account_uid="test-account")

        self.assertEqual(result["valid_count"], 5)
        self.assertEqual(result["invalid_count"], 0)
        self.assertEqual(result["unverified_count"], 5)
        self.assertTrue(all(group["verified"] is False for group in result["groups"]))
        self.assertTrue(all(group["privacy"] == "unknown" for group in result["groups"]))

    def test_malformed_and_navigation_urls_are_rejected(self):
        links = [
            "https://evil.example/facebook.com/groups/123456789",
            "https://www.facebook.com/groups/search",
            "https://www.facebook.com/groups/",
            "https://www.facebook.com/groups/good.group",
            "fb.com/groups/123456789",
        ]
        with patch.object(group_source, "get_cached_scanned_groups", return_value={}):
            result = group_source.parse_group_file_content("\n".join(links))

        self.assertEqual(result["valid_count"], 2)
        self.assertEqual(result["invalid_count"], 3)
        self.assertEqual(result["groups"][1]["url"], "facebook.com/groups/123456789")

    def test_scraped_metadata_is_still_marked_verified(self):
        with patch.object(group_source, "get_cached_scanned_groups", return_value={}), patch.object(
            group_source,
            "scrape_real_groups_via_browser",
            return_value={"known.group": {"name": "Known Group", "privacy": "private", "members": "100"}},
        ):
            result = group_source.parse_group_file_content(
                "https://www.facebook.com/groups/known.group", account_uid="test-account"
            )

        self.assertEqual(result["unverified_count"], 0)
        self.assertEqual(result["groups"][0]["name"], "Known Group")
        self.assertTrue(result["groups"][0]["verified"])

    def test_search_falls_back_to_next_account_when_first_hits_checkpoint(self):
        candidates = [
            {"uid": "61571303210132", "user_id": "37"},
            {"uid": "100049941467173", "user_id": "37"},
        ]
        expected_groups = [{"key": "group_1", "name": "Việc làm online", "url": "https://facebook.com/groups/1"}]

        def fake_single(keyword, account, max_results):
            if account["uid"] == "61571303210132":
                raise group_source.GroupSearchAuthenticationRequired("checkpoint")
            return expected_groups

        with patch.object(group_source, "get_scraping_accounts", return_value=candidates), patch.object(
            group_source, "_search_facebook_via_single_account", side_effect=fake_single
        ) as single_mock:
            result = group_source.search_facebook_via_browser(
                "việc làm online",
                account_uid="61571303210132",
                account_uids=["61571303210132", "100049941467173"],
                owner="37",
            )

        self.assertEqual(result, expected_groups)
        self.assertEqual(single_mock.call_count, 2)

    def test_search_raises_auth_error_only_when_all_accounts_require_verification(self):
        candidates = [
            {"uid": "111", "user_id": "37"},
            {"uid": "222", "user_id": "37"},
        ]
        with patch.object(group_source, "get_scraping_accounts", return_value=candidates), patch.object(
            group_source,
            "_search_facebook_via_single_account",
            side_effect=group_source.GroupSearchAuthenticationRequired("checkpoint"),
        ):
            with self.assertRaises(group_source.GroupSearchAuthenticationRequired) as ctx:
                group_source.search_facebook_via_browser(
                    "marketing",
                    account_uid="111",
                    account_uids=["111", "222"],
                    owner="37",
                )

        self.assertIn("111", str(ctx.exception))
        self.assertIn("222", str(ctx.exception))

    def test_collect_group_search_results_keeps_scrolling_until_200_private_matches(self):
        class FakeScrollDriver:
            def __init__(self):
                self.batch = 0

            def execute_script(self, script: str):
                if "scrollTo" in script or "scrollBy" in script:
                    self.batch += 1
                    return None
                end = min(840, (self.batch + 1) * 40)
                return [
                    {
                        "url": f"https://www.facebook.com/groups/marketing{idx}",
                        "name": f"Marketing Group {idx}",
                        "privacy": "private" if idx % 4 == 0 else "public",
                        "membership_status": "not_joined",
                        "members": "25K",
                        "frequency": "10 bài/ngày",
                    }
                    for idx in range(end)
                ]

        driver = FakeScrollDriver()
        with patch.object(group_source.time, "sleep", return_value=None):
            matched = group_source.collect_group_search_results(
                driver,
                "/* extract */",
                scroll_count=30,
                limit=200,
                match_predicate=lambda item: group_source._item_matches_search_filters(
                    item,
                    keyword="marketing",
                    group_type="private",
                ),
                max_raw_items=2000,
                stale_limit=5,
            )

        self.assertEqual(len(matched), 200)
        self.assertTrue(all(item["privacy"] == "private" for item in matched))
        self.assertGreater(driver.batch, 5)

    def test_search_facebook_groups_requests_full_200_private_results_not_200_raw_candidates(self):
        captured = {}

        def fake_browser(keyword, account_uid, max_results, owner, **kwargs):
            captured["max_results"] = max_results
            captured["group_type"] = kwargs.get("group_type")
            return [
                {
                    "id": f"{i + 1:02d}",
                    "key": f"group_priv{i}",
                    "name": f"Việc làm online riêng tư {i}",
                    "url": f"https://www.facebook.com/groups/priv{i}",
                    "uid": f"priv{i}",
                    "privacy": "private",
                    "membership_status": "not_joined",
                    "members": "30.0K",
                    "mem_num": 30.0,
                    "frequency": "10 bài/ngày",
                }
                for i in range(200)
            ]

        with patch.object(group_source, "search_facebook_via_browser", side_effect=fake_browser):
            results = group_source.search_facebook_groups(
                "việc làm online",
                max_results=200,
                group_type="private",
                account_uid="acc-1",
                owner="37",
            )

        self.assertEqual(captured["max_results"], 200)
        self.assertEqual(captured["group_type"], "private")
        self.assertEqual(len(results), 200)
        self.assertEqual(results[-1]["id"], "200")

    def test_item_matches_search_filters_validates_private_members_membership_and_relevance(self):
        item = {
            "url": "https://www.facebook.com/groups/vieclamonline123",
            "name": "Hội Việc Làm Online Toàn Quốc",
            "privacy": "private",
            "membership_status": "not_joined",
            "members": "55K thành viên",
            "frequency": "—",
        }
        self.assertTrue(
            group_source._item_matches_search_filters(
                item,
                keyword="việc làm online",
                member_filter="50k",
                group_type="private",
                membership_filter="not_joined",
            )
        )
        self.assertFalse(
            group_source._item_matches_search_filters(
                item, keyword="việc làm online", member_filter="100k"
            )
        )
        self.assertFalse(
            group_source._item_matches_search_filters(
                item, keyword="việc làm online", group_type="public"
            )
        )
        self.assertFalse(
            group_source._item_matches_search_filters(
                item, keyword="việc làm online", membership_filter="joined"
            )
        )
        self.assertFalse(
            group_source._item_matches_search_filters(
                item, keyword="bất động sản", group_type="private"
            )
        )

    def test_parse_member_count_k_handles_small_grouped_and_english_counts(self):
        self.assertAlmostEqual(group_source._parse_member_count_k("50 thành viên"), 0.05)
        self.assertAlmostEqual(group_source._parse_member_count_k("100 thành viên"), 0.1)
        self.assertAlmostEqual(group_source._parse_member_count_k("50 members"), 0.05)
        self.assertAlmostEqual(group_source._parse_member_count_k("1.200 thành viên"), 1.2)
        self.assertAlmostEqual(group_source._parse_member_count_k("150.000 thành viên"), 150.0)
        self.assertAlmostEqual(group_source._parse_member_count_k("1.200.000 thành viên"), 1200.0)
        self.assertAlmostEqual(group_source._parse_member_count_k("1,2 tr thành viên"), 1200.0)
        self.assertAlmostEqual(group_source._parse_member_count_k("1,2TR"), 1200.0)
        self.assertAlmostEqual(group_source._parse_member_count_k("55K thành viên"), 55.0)
        self.assertAlmostEqual(group_source._parse_member_count_k("1.2M members"), 1200.0)

        small_group = {
            "url": "https://www.facebook.com/groups/vieclamonline50",
            "name": "Việc làm online",
            "members": "100 thành viên",
            "privacy": "public",
        }
        large_grouped = {
            "url": "https://www.facebook.com/groups/vieclamonline150k",
            "name": "Việc làm online 150k",
            "members": "150.000 thành viên",
            "privacy": "public",
        }
        self.assertFalse(
            group_source._item_matches_search_filters(
                small_group, keyword="việc làm online", member_filter="10k"
            )
        )
        self.assertTrue(
            group_source._item_matches_search_filters(
                large_grouped, keyword="việc làm online", member_filter="100k"
            )
        )

    def test_frequency_filter_normalizes_week_month_and_grouped_daily_counts(self):
        self.assertAlmostEqual(group_source._parse_daily_post_frequency("10+ bài viết/ngày"), 10.0)
        self.assertAlmostEqual(group_source._parse_daily_post_frequency("1.200 bài viết/ngày"), 1200.0)
        self.assertAlmostEqual(group_source._parse_daily_post_frequency("10 bài viết hôm nay"), 10.0)
        self.assertAlmostEqual(group_source._parse_daily_post_frequency("70 bài viết/tuần"), 10.0)
        self.assertLess(group_source._parse_daily_post_frequency("10 bài viết/tuần"), 2.0)
        self.assertLess(group_source._parse_daily_post_frequency("15 bài viết/tháng"), 1.0)
        self.assertIsNone(group_source._parse_daily_post_frequency("—"))

        base = {
            "url": "https://www.facebook.com/groups/vieclamonlinefreq",
            "name": "Việc làm online",
            "members": "25K",
            "privacy": "public",
        }
        for freq, expected in (
            ("10 bài viết/tuần", False),
            ("20 posts a week", False),
            ("15 bài viết/tháng", False),
            ("70 bài viết/tuần", True),
            ("1.200 bài viết/ngày", True),
            ("10+ bài viết/ngày", True),
            ("10 bài viết hôm nay", True),
            ("—", False),
        ):
            self.assertEqual(
                group_source._item_matches_search_filters(
                    {**base, "frequency": freq},
                    keyword="việc làm online",
                    frequency_filter="10",
                ),
                expected,
                msg=f"Unexpected frequency match for {freq!r}",
            )

    def test_privacy_and_membership_filters_reject_unknown_values(self):
        unknown_group = {
            "url": "https://www.facebook.com/groups/vieclamonlineunk",
            "name": "Việc làm online",
            "members": "25K",
        }
        self.assertFalse(
            group_source._item_matches_search_filters(
                unknown_group, keyword="việc làm online", group_type="public"
            )
        )
        self.assertFalse(
            group_source._item_matches_search_filters(
                unknown_group, keyword="việc làm online", group_type="private"
            )
        )
        self.assertFalse(
            group_source._item_matches_search_filters(
                unknown_group, keyword="việc làm online", membership_filter="joined"
            )
        )
        self.assertFalse(
            group_source._item_matches_search_filters(
                unknown_group, keyword="việc làm online", membership_filter="not_joined"
            )
        )
        self.assertTrue(
            group_source._item_matches_search_filters(
                {**unknown_group, "privacy": "public", "membership_status": "joined"},
                keyword="việc làm online",
                group_type="public",
                membership_filter="joined",
            )
        )

    def test_include_activity_stops_about_lookups_once_max_results_confirmed(self):
        class FakeDriver:
            def __init__(self):
                self.current_url = "https://www.facebook.com/groups/search/?q=marketing"

            def set_page_load_timeout(self, timeout):
                pass

            def get(self, url):
                self.current_url = url

            def execute_script(self, script):
                return 0

            def quit(self):
                pass

        raw_items = [
            {
                "url": f"https://www.facebook.com/groups/marketing{i}",
                "name": f"Marketing Group {i}",
                "privacy": "public",
                "membership_status": "joined",
                "members": "30K thành viên",
                "frequency": "—",
            }
            for i in range(5)
        ]
        account = {"uid": "acc-1", "user_id": "37", "cookie": "", "proxy": None}
        fake_driver = FakeDriver()
        fake_lock = unittest.mock.MagicMock()
        fake_lock.acquire.return_value = True

        with patch("core.browser.get_profile_lock", return_value=fake_lock), patch(
            "core.browser.get_active_drivers", return_value=[fake_driver]
        ), patch.object(
            group_source, "collect_group_search_results", return_value=raw_items
        ), patch.object(
            group_source, "get_posted_group_keys", return_value=set()
        ), patch.object(
            group_source, "read_group_activity_from_about", return_value="15 bài viết hôm nay"
        ) as about_mock, patch.object(group_source.time, "sleep", return_value=None):
            groups = group_source._search_facebook_via_single_account(
                "marketing",
                account,
                max_results=2,
                include_activity=True,
                frequency_filter="10",
            )

        self.assertEqual(about_mock.call_count, 2)
        self.assertEqual(len([g for g in groups if g["frequency"] != "—"]), 2)


if __name__ == "__main__":
    unittest.main()
