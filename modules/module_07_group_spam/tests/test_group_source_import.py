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


if __name__ == "__main__":
    unittest.main()
