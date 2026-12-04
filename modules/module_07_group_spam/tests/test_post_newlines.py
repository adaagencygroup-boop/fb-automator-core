"""Unit tests for newline & paragraph preservation across HTML extraction and Facebook Lexical composer."""

import threading
import unittest

from selenium.webdriver.common.keys import Keys

from modules.module_07_group_spam.app.services.campaign import (
    FacebookGroupPoster,
    add_invisible_anti_duplicate_chars,
    html_to_facebook_text,
    spin_text,
)


class _LexicalTextbox:
    def __init__(self, *, support_shift_enter: bool = True, support_enter: bool = True):
        self.text = ""
        self.clicked = 0
        self.send_keys_calls: list[tuple[str, ...]] = []
        self.support_shift_enter = support_shift_enter
        self.support_enter = support_enter

    def click(self):
        self.clicked += 1

    def send_keys(self, *keys):
        self.send_keys_calls.append(keys)
        for key in keys:
            if isinstance(key, str) and len(key) == 1 and ord(key) > 0xFFFF:
                raise RuntimeError("ChromeDriver only supports characters in the BMP")
        if keys == (Keys.SHIFT, Keys.ENTER) and self.support_shift_enter:
            self.text += "\n"
        elif keys == (Keys.ENTER,) and self.support_enter:
            self.text += "\n"


class _LexicalDriver:
    def __init__(self, textbox: _LexicalTextbox):
        self.textbox = textbox
        self.insert_text_chunks: list[str] = []
        self.pasted_texts: list[str] = []

    def execute_script(self, script: str, *args):
        if "innerText || arguments[0].textContent" in script:
            return args[0].text
        if "execCommand('delete'" in script:
            args[0].text = ""
            return None
        if "execCommand('insertText'" in script and len(args) >= 2:
            chunk = str(args[1])
            self.insert_text_chunks.append(chunk)
            # Reproduce Facebook Lexical behavior: raw '\n' passed to execCommand('insertText') is dropped.
            args[0].text += chunk.replace("\r", "").replace("\n", "")
            return None
        if "ClipboardEvent('paste'" in script and len(args) >= 2:
            pasted = str(args[1])
            self.pasted_texts.append(pasted)
            args[0].text = pasted
            return None
        return None


class PostNewlinesTests(unittest.TestCase):
    def _make_poster(self, driver):
        poster = FacebookGroupPoster(
            {"uid": "100027652382833", "profile_name": "Tran Ngoc Anh"},
            threading.Event(),
            lambda *a, **kw: None,
        )
        poster.driver = driver
        return poster

    def test_html_to_facebook_text_preserves_plain_newlines_and_editor_paragraphs(self):
        cases = [
            ("Đoạn 1\n\nĐoạn 2\nDòng 3", "Đoạn 1\n\nĐoạn 2\nDòng 3"),
            ("Đoạn 1\r\n\r\nĐoạn 2\r\nDòng 3", "Đoạn 1\n\nĐoạn 2\nDòng 3"),
            ("Đoạn 1<br><br>Đoạn 2<br>Dòng 3", "Đoạn 1\n\nĐoạn 2\nDòng 3"),
            ("<div>Đoạn 1</div><div><br></div><div>Đoạn 2</div>", "Đoạn 1\n\nĐoạn 2"),
            ("Đoạn 1<div><br></div><div>Đoạn 2</div>", "Đoạn 1\n\nĐoạn 2"),
            ("<p>Đoạn 1</p><p><br></p><p>Đoạn 2</p>", "Đoạn 1\n\nĐoạn 2"),
            ("<div>Đoạn 1<br></div><div>Đoạn 2</div>", "Đoạn 1\nĐoạn 2"),
            ("<div>Đoạn 1<br>Dòng 2</div>", "Đoạn 1\nDòng 2"),
            ("<ul><li>Mục 1</li><li>Mục 2</li></ul>", "Mục 1\nMục 2"),
            ("<div><p>Đoạn 1</p><p>Đoạn 2</p></div>", "Đoạn 1\nĐoạn 2"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(html_to_facebook_text(raw), expected)

    def test_spin_and_anti_duplicate_keep_line_breaks(self):
        source = "Chào {cả nhà|mọi người} 🔥\n\nMình tìm việc online.\n#ViecLamOnline"
        transformed = add_invisible_anti_duplicate_chars(spin_text(source))
        lines = transformed.splitlines()
        self.assertEqual(len(lines), 4)
        self.assertEqual(lines[1], "")
        self.assertEqual(lines[3], "#ViecLamOnline")

    def test_insert_composer_text_uses_shift_enter_for_multiline_with_emoji(self):
        textbox = _LexicalTextbox(support_shift_enter=True)
        driver = _LexicalDriver(textbox)
        poster = self._make_poster(driver)

        content = "Mình tìm việc online tại nhà 🔥\n\nAnh/chị có job chia sẻ giúp nhé.\n#ViecLamOnline #ViecLamTaiNha"
        inserted = poster._insert_composer_text(textbox, content)

        self.assertTrue(inserted)
        self.assertEqual(textbox.text, content)
        self.assertTrue(all("\n" not in chunk for chunk in driver.insert_text_chunks))
        self.assertEqual(textbox.send_keys_calls, [(Keys.SHIFT, Keys.ENTER)] * 3)
        self.assertEqual(driver.pasted_texts, [])

    def test_insert_composer_text_falls_back_to_enter_and_paste(self):
        # Fallback 1: Shift+Enter ignored by Lexical -> Keys.ENTER succeeds
        textbox = _LexicalTextbox(support_shift_enter=False, support_enter=True)
        driver = _LexicalDriver(textbox)
        poster = self._make_poster(driver)

        content = "Đoạn 1\n\nĐoạn 2"
        self.assertTrue(poster._insert_composer_text(textbox, content))
        self.assertEqual(textbox.text, content)
        self.assertIn((Keys.ENTER,), textbox.send_keys_calls)

        # Fallback 2: Both Shift+Enter and Enter ignored -> synthetic paste succeeds
        textbox_paste = _LexicalTextbox(support_shift_enter=False, support_enter=False)
        driver_paste = _LexicalDriver(textbox_paste)
        poster_paste = self._make_poster(driver_paste)

        self.assertTrue(poster_paste._insert_composer_text(textbox_paste, content))
        self.assertEqual(driver_paste.pasted_texts, [content])
        self.assertEqual(textbox_paste.text, content)

    def test_insert_composer_text_single_line_skips_enter_keys(self):
        textbox = _LexicalTextbox()
        driver = _LexicalDriver(textbox)
        poster = self._make_poster(driver)

        content = "Bài viết một dòng đơn giản"
        self.assertTrue(poster._insert_composer_text(textbox, content))
        self.assertEqual(textbox.text, content)
        self.assertEqual(textbox.send_keys_calls, [])
        self.assertEqual(driver.insert_text_chunks, [content])


if __name__ == "__main__":
    unittest.main()
