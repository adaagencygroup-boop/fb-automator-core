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


if __name__ == "__main__":
    unittest.main()
