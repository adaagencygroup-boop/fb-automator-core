"""Regression tests for Module 7 post permalink capture and History link labeling."""

import threading
import unittest

from modules.module_07_group_spam.app.routes.campaign_management import _is_post_permalink
from modules.module_07_group_spam.app.services.campaign import (
    FacebookGroupPoster,
    _canonicalize_group_post_url,
    _extract_post_id_from_url,
    _normalize_post_match_text,
)


class _FakeLink:
    def __init__(self, href: str, text: str = "", aria_label: str = ""):
        self._href = href
        self.text = text
        self._aria_label = aria_label

    def get_attribute(self, name: str):
        if name == "href":
            return self._href
        if name == "aria-label":
            return self._aria_label
        return None


class _FakeButton:
    def __init__(self, text: str = "", aria_label: str = ""):
        self.text = text
        self._aria_label = aria_label
        self.clicked = False

    def is_displayed(self):
        return True

    def click(self):
        self.clicked = True


class _FakeArticle:
    def __init__(self, text: str, links: list[_FakeLink], share_buttons: list[_FakeButton] | None = None):
        self.text = text
        self._links = links
        self._share_buttons = share_buttons or []

    def is_displayed(self):
        return True

    def find_elements(self, by, xpath: str):
        if "@href" in xpath:
            return self._links
        if xpath == ".//a":
            return self._links
        if "Share" in xpath or "Chia sẻ" in xpath:
            return self._share_buttons
        return []


class _FakeElement:
    def __init__(self, text: str = "", *, visible: bool = True, role: str = ""):
        self.text = text
        self._visible = visible
        self.role = role
        self.clicked = False

    def is_displayed(self):
        return self._visible

    def click(self):
        self.clicked = True

    def find_elements(self, by, xpath: str):
        return []


class _FakeDriver:
    def __init__(
        self,
        pre_articles: list[_FakeArticle],
        post_articles: list[_FakeArticle],
        *,
        hook_capture: dict | None = None,
        chrono_articles: list[_FakeArticle] | None = None,
    ):
        self.current_url = "https://www.facebook.com/groups/1319048119650867"
        self._pre_articles = pre_articles
        self._post_articles = post_articles
        self._chrono_articles = chrono_articles
        self._hook_capture = hook_capture
        self._dialog_open = False
        self._submitted = False
        self._chrono_loaded = False
        self.share_clicked = False

    def get(self, url: str):
        self.current_url = url
        if "sorting_setting=CHRONOLOGICAL" in url:
            self._chrono_loaded = True

    def find_element(self, by, tag: str):
        return _FakeElement("Group feed")

    def find_elements(self, by, xpath: str):
        if "Bạn viết gì" in xpath:
            return [_FakeElement("Bạn viết gì...")]
        if xpath == "//div[@role='dialog']":
            return [_FakeElement()] if self._dialog_open else []
        if "@contenteditable='true'" in xpath:
            return [_FakeElement("")] if self._dialog_open else []
        if "@aria-label='Đăng'" in xpath:
            return [_FakeElement("Đăng")] if self._dialog_open else []
        if "//div[@role='article']" in xpath:
            if self._chrono_loaded and self._chrono_articles is not None:
                return self._chrono_articles
            return self._post_articles if self._submitted else self._pre_articles
        return []

    def execute_script(self, script: str, *args):
        if "document.readyState" in script:
            return "complete"
        if "window.__fbPostSubmitCapture || null" in script:
            return self._hook_capture
        if "window.__fbPostSubmitCapture.active = false" in script and isinstance(self._hook_capture, dict):
            self._hook_capture["active"] = False
            return None
        if "arguments[0].click()" in script and args:
            target = args[0]
            if isinstance(target, _FakeButton):
                self.share_clicked = True
                target.clicked = True
            elif isinstance(target, _FakeElement):
                if target.text == "Bạn viết gì...":
                    self._dialog_open = True
                elif target.text == "Đăng":
                    self._dialog_open = False
                    self._submitted = True
        if "execCommand('insertText'" in script and len(args) >= 2:
            args[0].text = str(args[1])
            return None
        if "execCommand('delete'" in script and args:
            args[0].text = ""
            return None
        if "innerText || arguments[0].textContent" in script:
            return getattr(args[0], "text", "") if args else ""
        return None


class PostPermalinkTests(unittest.TestCase):
    def _make_poster(self, driver):
        poster = FacebookGroupPoster(
            {"uid": "100027652382833", "profile_name": "Tran Ngoc Anh"},
            threading.Event(),
            lambda *a, **kw: None,
        )
        poster.driver = driver
        poster._is_visible = lambda el: getattr(el, "is_displayed", lambda: True)()
        poster._is_displayed = lambda el: getattr(el, "is_displayed", lambda: True)()
        poster._dismiss_group_join_overlays = lambda: None
        return poster

    def test_normalize_post_match_text_strips_invisible_chars_and_diacritics(self):
        raw = "Xin\u200b ch\u00e0o\u200c c\u1ea3 nh\u00e0, t\u00ecm vi\u1ec7c l\u00e0m online!"
        self.assertEqual(
            _normalize_post_match_text(raw),
            "xin chao ca nha tim viec lam online",
        )

    def test_canonicalize_group_post_url_strips_tracking_and_handles_formats(self):
        group_url = "https://www.facebook.com/groups/1319048119650867/"
        self.assertEqual(
            _canonicalize_group_post_url(
                "https://m.facebook.com/groups/1319048119650867/permalink/1465539021668442/?__cft__[0]=abc",
                group_url,
            ),
            "https://www.facebook.com/groups/1319048119650867/permalink/1465539021668442/",
        )
        self.assertEqual(
            _canonicalize_group_post_url(
                "/groups/1319048119650867/posts/9988776655/?ref=share",
                group_url,
            ),
            "https://www.facebook.com/groups/1319048119650867/posts/9988776655/",
        )
        self.assertEqual(
            _canonicalize_group_post_url(
                "https://www.facebook.com/groups/1319048119650867/?multi_permalinks=1122334455&hoisted_section_header_type=recently_seen",
                group_url,
            ),
            "https://www.facebook.com/groups/1319048119650867/posts/1122334455/",
        )
        self.assertEqual(
            _canonicalize_group_post_url(
                "https://www.facebook.com/photo/?fbid=777&set=gm.5544332211&idorvanity=1319048119650867",
                group_url,
            ),
            "https://www.facebook.com/groups/1319048119650867/posts/5544332211/",
        )
        self.assertEqual(
            _canonicalize_group_post_url(
                "https://www.facebook.com/share/p/1A6tfnnW1x/?mibextid=wwXIfr",
                group_url,
            ),
            "https://www.facebook.com/share/p/1A6tfnnW1x/",
        )
        self.assertIsNone(
            _canonicalize_group_post_url("https://www.facebook.com/groups/1319048119650867/", group_url)
        )

    def test_is_post_permalink_distinguishes_post_and_group_urls(self):
        self.assertTrue(_is_post_permalink("https://www.facebook.com/groups/123/posts/456/"))
        self.assertTrue(_is_post_permalink("https://www.facebook.com/groups/123/permalink/456/"))
        self.assertTrue(_is_post_permalink("https://www.facebook.com/permalink.php?story_fbid=456&id=123"))
        self.assertTrue(_is_post_permalink("https://www.facebook.com/share/p/1A6tfnnW1x/"))
        self.assertTrue(_is_post_permalink("https://www.facebook.com/share/v/1HVtqVaZRm/"))
        self.assertFalse(_is_post_permalink("https://www.facebook.com/groups/123/"))
        self.assertFalse(_is_post_permalink(None))

    def test_extract_post_share_link_never_clicks_other_post_when_no_matching_article(self):
        other_share_btn = _FakeButton("Chia sẻ", "Chia sẻ bài viết")
        other_article = _FakeArticle(
            "TUYEN CONG TAC VIEN KIEM KHACH ONLINE",
            [_FakeLink("https://www.facebook.com/groups/1319048119650867/permalink/1465539021668442/")],
            [other_share_btn],
        )
        driver = _FakeDriver([other_article], [other_article])
        driver._submitted = True
        poster = self._make_poster(driver)

        link = poster._extract_post_share_link(
            "Chao ca nha minh tim viec lam online",
            existing_post_ids={"1465539021668442"},
        )
        self.assertIsNone(link)
        self.assertFalse(other_share_btn.clicked)
        self.assertFalse(driver.share_clicked)

    def test_post_skips_preexisting_ids_captures_new_permalink_and_keeps_it(self):
        old_share_btn = _FakeButton("Chia sẻ", "Chia sẻ bài viết")
        old_article = _FakeArticle(
            "Chào\u200b cả nhà tìm việc online",
            [_FakeLink("https://www.facebook.com/groups/1319048119650867/permalink/1111111111111111/")],
            [old_share_btn],
        )
        new_share_btn = _FakeButton("Chia sẻ", "Chia sẻ bài viết")
        new_article = _FakeArticle(
            "Tran Ngoc Anh · Vừa xong · Chào cả nhà tìm việc online linh hoạt thời gian",
            [
                _FakeLink("https://www.facebook.com/groups/1319048119650867/user/100027652382833/", "Tran Ngoc Anh"),
                _FakeLink(
                    "https://www.facebook.com/groups/1319048119650867/posts/2222222222222222/?__cft__[0]=xyz"
                ),
            ],
            [new_share_btn],
        )
        driver = _FakeDriver([old_article], [old_article, new_article])
        poster = self._make_poster(driver)
        # Fail fast if _extract_post_share_link were called when direct permalink exists.
        poster._extract_post_share_link = lambda *a, **kw: self.fail(
            "_extract_post_share_link should not overwrite direct permalink"
        )

        result = poster.post(
            {"key": "group_1319048119650867", "name": "HR", "url": "https://www.facebook.com/groups/1319048119650867"},
            "Chào\u200b cả nhà tìm việc online linh hoạt thời gian",
            [],
        )
        self.assertEqual(result["status"], "SUCCESS")
        self.assertEqual(
            result["result_url"],
            "https://www.facebook.com/groups/1319048119650867/posts/2222222222222222/",
        )
        self.assertFalse(result["share_link_copied"])
        self.assertFalse(old_share_btn.clicked)

    def test_pfbid_post_ids_and_canonical_group_urls_are_supported(self):
        pfbid = "pfbid02XyZ987AbCdEf"
        self.assertEqual(
            _extract_post_id_from_url(f"https://www.facebook.com/groups/1319048119650867/posts/{pfbid}/"),
            pfbid,
        )
        self.assertEqual(
            _canonicalize_group_post_url(
                f"https://www.facebook.com/groups/1319048119650867/permalink/{pfbid}/?__cft__[0]=abc",
                "https://facebook.com/groups/1319048119650867",
            ),
            f"https://www.facebook.com/groups/1319048119650867/permalink/{pfbid}/",
        )
        self.assertEqual(
            _canonicalize_group_post_url(
                f"https://www.facebook.com/?story_fbid={pfbid}&id=100",
                "https://facebook.com/groups/1319048119650867",
            ),
            f"https://www.facebook.com/groups/1319048119650867/posts/{pfbid}/",
        )

    def test_extract_hooked_post_permalink_prefers_urls_then_post_ids(self):
        driver = _FakeDriver(
            [],
            [],
            hook_capture={
                "active": True,
                "urls": [
                    "https://www.facebook.com/groups/1319048119650867/posts/1111111111111111/",
                    "https://www.facebook.com/groups/1319048119650867/posts/pfbid02AbC123/?__cft__[0]=1",
                ],
                "postIds": ["999999999999"],
            },
        )
        poster = self._make_poster(driver)
        self.assertEqual(
            poster._extract_hooked_post_permalink("https://facebook.com/groups/1319048119650867", {"1111111111111111"}),
            "https://www.facebook.com/groups/1319048119650867/posts/pfbid02AbC123/",
        )

        driver._hook_capture = {"active": True, "urls": [], "postIds": ["888888888888"]}
        self.assertEqual(
            poster._extract_hooked_post_permalink("https://facebook.com/groups/1319048119650867", set()),
            "https://www.facebook.com/groups/1319048119650867/posts/888888888888/",
        )

    def test_post_captures_graphql_hook_permalink_even_when_dom_has_hash_href(self):
        optimistic_article = _FakeArticle(
            "Tran Ngoc Anh · Vừa xong · Bài test lấy đúng permalink",
            [_FakeLink("https://www.facebook.com/groups/1319048119650867/#", "Vừa xong")],
        )
        driver = _FakeDriver(
            [],
            [optimistic_article],
            hook_capture={
                "active": True,
                "urls": ["https://www.facebook.com/groups/1319048119650867/posts/3333333333333333/"],
                "postIds": ["3333333333333333"],
            },
        )
        poster = self._make_poster(driver)

        result = poster.post(
            {"key": "group_1319048119650867", "name": "HR", "url": "https://facebook.com/groups/1319048119650867"},
            "Bài test lấy đúng permalink",
            [],
        )
        self.assertEqual(result["status"], "SUCCESS")
        self.assertEqual(
            result["result_url"],
            "https://www.facebook.com/groups/1319048119650867/posts/3333333333333333/",
        )
        self.assertFalse(driver._hook_capture["active"])

    def test_chronological_reload_recovers_permalink_and_skips_pending_approval(self):
        chrono_article = _FakeArticle(
            "Tran Ngoc Anh · Vừa xong · Bài mới đăng cần tìm link",
            [_FakeLink("https://www.facebook.com/groups/1319048119650867/posts/4444444444444444/")],
        )
        driver = _FakeDriver([], [], chrono_articles=[chrono_article])
        poster = self._make_poster(driver)

        recovered = poster._find_permalink_after_chronological_reload(
            "https://facebook.com/groups/1319048119650867",
            "Bài mới đăng cần tìm link",
            set(),
            page_text="",
        )
        self.assertEqual(
            recovered,
            "https://www.facebook.com/groups/1319048119650867/posts/4444444444444444/",
        )

        # Must skip reload if admin approval is required
        driver._chrono_loaded = False
        skipped = poster._find_permalink_after_chronological_reload(
            "https://facebook.com/groups/1319048119650867",
            "Bài mới đăng cần tìm link",
            set(),
            page_text="Bài viết của bạn đang chờ quản trị viên phê duyệt",
        )
        self.assertIsNone(skipped)
        self.assertFalse(driver._chrono_loaded)
