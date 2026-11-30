"""Tab 1 Module 03: pop-up "Chào mừng bạn đến với <nhóm>" sau khi vào nhóm không được che các nhóm kế tiếp."""
import unittest
from unittest import mock

from modules.module_03_acc_farm.farming import flow
from modules.module_03_acc_farm.farming.locators import FARM_COMMON


class FakeCtl:
    def checkpoint(self):
        pass

    def sleep(self, seconds):
        pass


class FakePage:
    """Trang kết quả tìm nhóm: bấm tham gia → hiện pop-up chào mừng; pop-up còn thì bấm nút khác không ăn."""

    def __init__(self, groups=5, close_works=True, esc_works=True):
        self.dialog = False
        self.close_works = close_works
        self.esc_works = esc_works
        self.buttons = [mock.Mock(id=f"b{i}") for i in range(groups)]
        self.reloads = 0
        self.current_url = flow.FB_GROUPS_SEARCH.format(q="abc")

    def find_visible(self, driver, locators, root=None):
        if locators is FARM_COMMON["any_dialog"]:
            return [mock.Mock()] if self.dialog else []
        return []

    def close_dialogs(self, driver):
        if self.close_works:
            self.dialog = False

    def esc(self):
        if self.esc_works:
            self.dialog = False

    def open(self, driver, ctl, url, reuse=False):
        self.reloads += 1
        self.dialog = False

    def pick(self, driver, ctl, locators, clicked_ids):
        rest = [b for b in self.buttons if b.id not in clicked_ids]
        return rest[0] if rest else None

    def click(self, driver, button):
        if self.dialog:
            return False  # Bị pop-up che
        self.dialog = True  # Vào nhóm xong Facebook hiện pop-up chào mừng
        return True


def run(page, target=3):
    chains = mock.Mock()
    chains.return_value.send_keys.return_value.perform.side_effect = page.esc
    with mock.patch.multiple(
        flow,
        _find_visible=page.find_visible,
        _close_dialogs=page.close_dialogs,
        _open=page.open,
        _wait_for_any=mock.Mock(return_value=True),
        _pick_button=page.pick,
        _read_target=lambda d, b, kind, token=None: {"name": f"Nhóm {b.id}", "url": f"https://www.facebook.com/groups/{b.id}/"},
        _human_click=page.click,
        check_account_state=mock.Mock(return_value="ok"),
        _handle_group_dialog=mock.Mock(return_value="none"),
        _group_join_status=mock.Mock(return_value="joined"),
        _pause_between=mock.Mock(),
        ActionChains=chains,
    ):
        return flow.run_join_groups(mock.Mock(current_url=page.current_url), FakeCtl(), target, ["abc"], lambda s: None)


class DismissLeftoverDialogTest(unittest.TestCase):
    def test_join_three_groups_despite_welcome_popup(self):
        page = FakePage()
        result = run(page)
        self.assertEqual(result["status"], "SUCCESS")
        self.assertEqual(result["quantity"], 3)
        self.assertEqual(len(result["targets"]), 3)

    def test_esc_fallback_when_no_close_button(self):
        page = FakePage(close_works=False)
        self.assertEqual(run(page)["quantity"], 3)

    def test_reload_list_when_popup_cannot_close(self):
        page = FakePage(close_works=False, esc_works=False)
        result = run(page)
        self.assertEqual(result["quantity"], 3)
        self.assertGreater(page.reloads, 1)

    def test_unclosable_dialog_does_not_reload_forever(self):
        page = FakePage(groups=40, close_works=False, esc_works=False)
        page.open = lambda *a, **k: setattr(page, "reloads", page.reloads + 1)  # Tải lại cũng không hết
        page.dialog = True
        result = run(page)
        self.assertEqual(result["quantity"], 0)
        self.assertLessEqual(page.reloads, 1 + flow.DIALOG_MAX_RELOADS)

    def test_no_dialog_returns_none(self):
        page = FakePage()
        with mock.patch.object(flow, "_find_visible", page.find_visible):
            self.assertIsNone(flow._dismiss_leftover_dialog(mock.Mock(), FakeCtl(), "u"))


if __name__ == "__main__":
    unittest.main()
