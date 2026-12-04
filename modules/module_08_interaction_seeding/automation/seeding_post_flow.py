"""
seeding_post_flow.py
Xử lý toàn bộ logic tự động hóa Seeding Bài viết trên Facebook Comet:
  1. Thả cảm xúc (React: Like, Love, Care, Haha, Wow, Sad, Angry) đúng 1 lần duy nhất, tránh bấm đúp làm hủy cảm xúc.
  2. Viết bình luận (Comment: tương thích chuẩn Lexical Editor Facebook, nhập tự nhiên như người dùng thật).
  3. Chia sẻ bài viết (Share: tự động kiểm tra và chuyển đối tượng sang Công khai - Public, xác minh hoàn tất).
"""

import time
import random
import json
import logging
from typing import Optional, Callable

from selenium.common.exceptions import (
    ElementClickInterceptedException,
    ElementNotInteractableException,
    StaleElementReferenceException,
    TimeoutException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver import ActionChains
from selenium.webdriver.support.ui import WebDriverWait

from modules.module_08_interaction_seeding.automation.base import BaseFacebookBot, perform_robust_click
from modules.module_08_interaction_seeding.automation.locators import PostLocators

logger = logging.getLogger(__name__)

_ACTION_WARNINGS_JS = r"""
    const normalize = (value) => (value || '').replace(/\s+/g, ' ').trim();
    const error = /something went wrong|try again later|(?:temporarily|action) blocked|we limit how often|(?:could not|can(?:not|'t)|unable to|failed to) (?:post|share|comment|send)|(?:comment|post|reel|share).*?(?:wasn't|was not|could not be) (?:posted|shared|sent)|confirm your identity|đã xảy ra lỗi|có lỗi xảy ra|thử lại sau|tạm thời bị chặn|(?:không thể|không đăng được) (?:đăng|gửi|chia sẻ|bình luận)|xác nhận danh tính|xác minh danh tính/i;
    const selector = '[role="alertdialog"], [role="dialog"], dialog[open], ' +
        '[role="alert"], [role="status"], [aria-live="assertive"], [aria-live="polite"]';
    const warnings = new Set();
    const identityMessage = normalize(document.body?.innerText)
        .match(/open facebook on your mobile device to confirm your identity/i);
    if (identityMessage) warnings.add(identityMessage[0]);
    for (const el of document.querySelectorAll(selector)) {
        const rect = el.getBoundingClientRect();
        if (!rect.width || !rect.height || getComputedStyle(el).visibility === 'hidden') continue;
        const body = normalize(el.innerText || el.textContent);
        const isDialog = el.matches('[role="dialog"], dialog[open]');
        const title = normalize(el.getAttribute('aria-label') ||
            document.getElementById(el.getAttribute('aria-labelledby') || '')?.innerText ||
            el.querySelector('h1, h2, h3, [role="heading"]')?.innerText);
        // Nội dung bài viết có thể chứa từ khóa lỗi; với dialog thường chỉ dùng tiêu đề hoặc phần đầu.
        const bodyError = body.match(error);
        const warningTitle = error.test(title) || /^(?:error|warning|lỗi|cảnh báo)$/i.test(title);
        if (el.matches('[role="alertdialog"]') ||
            (isDialog ? warningTitle || (bodyError && bodyError.index === 0) : bodyError)) {
            const warning = body || title;
            if (warning) warnings.add(warning);
        }
    }
    return Array.from(warnings);
"""


class PostSeedingFlow:
    """Lớp điều phối toàn bộ quy trình tương tác Seeding Bài viết Facebook."""

    def __init__(self, bot: BaseFacebookBot):
        self.bot = bot
        self.driver = bot.driver
        # Bài viết đang mở: (link gốc, URL thật sau khi Facebook chuyển hướng)
        self._opened_post = None

    def _open_post(self, target_url: str, callback=None, wait=(4.5, 6.5), *, reload=False):
        """Mở bài viết nếu trình duyệt chưa ở đúng bài đó.
        Link /share/p/... bị Facebook chuyển sang URL khác, nên phải nhớ URL thật sau khi mở.
        Nếu không, bình luận / chia sẻ sau khi thả cảm xúc sẽ tưởng là chưa mở và tải lại bài viết."""
        current = (self.driver.current_url or "").split("#")[0]
        target_clean = target_url.split("?")[0].rstrip("/")
        if not reload and current and (target_clean in current or self._opened_post == (target_url, current)):
            return
        if callback:
            callback(f"🌐 Mở bài viết: {target_url}")
        self.driver.get(target_url)
        self.bot.random_sleep(*wait)
        self._opened_post = (target_url, (self.driver.current_url or "").split("#")[0])

    # ─────────────────────────────────────────────────────────────
    # 1. ACTION: REACT (LIKE / THẢ CẢM XÚC BÀI VIẾT)
    # ─────────────────────────────────────────────────────────────
    def execute_react(
        self,
        target_url: str,
        reaction_type: Optional[str] = "LIKE",
        callback: Optional[Callable[[str], None]] = None
    ) -> tuple[bool, str]:
        """Thực hiện thả cảm xúc trên bài viết ĐÚNG 1 LẦN DUY NHẤT."""
        try:
            # 1. Chuẩn hóa loại cảm xúc
            raw_type = (reaction_type or "LIKE").upper().strip()
            reaction_config = PostLocators.REACTION_CONFIG
            if raw_type in ("THÍCH", "LIKE"):
                clean_reaction = "LIKE"
            elif raw_type in ("YÊU THÍCH", "LOVE"):
                clean_reaction = "LOVE"
            elif raw_type in ("THƯƠNG THƯƠNG", "CARE"):
                clean_reaction = "CARE"
            elif raw_type in ("HAHA",):
                clean_reaction = "HAHA"
            elif raw_type in ("WOW",):
                clean_reaction = "WOW"
            elif raw_type in ("BUỒN", "SAD"):
                clean_reaction = "SAD"
            elif raw_type in ("PHẪN NỘ", "ANGRY"):
                clean_reaction = "ANGRY"
            else:
                clean_reaction = "LIKE"

            r_info = reaction_config.get(clean_reaction, reaction_config["LIKE"])
            vn_name = r_info["vn"]
            target_labels = r_info["labels"]
            emoji = r_info["emoji"]

            self._open_post(target_url, callback, wait=(4.5, 6.5))

            if "login" in (self.driver.current_url or "").lower():
                return False, "Chưa đăng nhập Facebook"

            self.bot.random_sleep(1.5, 2.5)

            # Hàm JS kiểm tra trạng thái Liked / Reacted của nút Like bài viết
            labels_json = json.dumps(target_labels)
            js_is_reacted = f"""
                const modal = document.querySelector('div[role="dialog"]');
                const root = modal || document;
                const targetLabels = {labels_json};

                // Tìm chính xác nút Like của bài viết
                const marker = root.querySelector('div[data-ad-rendering-role="like_button"]');
                let btn = null;
                if (marker) {{
                    btn = marker.closest('div[role="button"]') || marker.parentElement.parentElement || marker.parentElement;
                }}
                if (!btn) {{
                    const candidates = Array.from(root.querySelectorAll('div[role="button"], div.x1i10hfl')).filter(el => {{
                        if (el.closest('ul') || el.closest('form')) return false;
                        const a = (el.getAttribute('aria-label') || '').toLowerCase();
                        return a.includes('thích') || a.includes('like') || a.includes('bày tỏ cảm xúc');
                    }});
                    if (candidates.length > 0) btn = candidates[0];
                }}
                if (!btn) return false;

                const aria = (btn.getAttribute('aria-label') || '').toLowerCase();
                const pressed = btn.getAttribute('aria-pressed');
                if (pressed === 'true') return true;

                if (aria.includes('gỡ') || aria.includes('unlike') || aria.includes('bỏ thích') || aria.includes('remove')) {{
                    return true;
                }}

                const comp = window.getComputedStyle(btn);
                const col = comp.color || '';
                const isColored = col && !col.includes('101, 103, 107') && !col.includes('113, 115, 118') && 
                                  !col.includes('108, 115, 122') && !col.includes('0, 0, 0') && !col.includes('255, 255, 255');

                const text = (btn.textContent || '').trim().toLowerCase();
                if (isColored && targetLabels.some(lbl => text === lbl.toLowerCase() || aria.includes(lbl.toLowerCase()))) {{
                    return true;
                }}

                return false;
            """

            # Với LIKE: nhãn "Thích/Like" trùng với nhãn nút Like khi CHƯA thích, nên dùng phép kiểm tra riêng
            # (chỉ tin aria / chữ có màu), không dùng js_is_reacted (dễ tưởng nhầm là đã thích rồi bỏ qua, không bấm).
            if clean_reaction == "LIKE":
                js_is_reacted = PostLocators.JS_IS_LIKE_BUTTON_LIKED

            # 2. Kiểm tra xem bài viết đã được đúng cảm xúc này từ trước chưa
            already_reacted = self.driver.execute_script(js_is_reacted)
            if already_reacted:
                if callback:
                    callback(f"⚠️ Bài viết này đã được '{vn_name}' từ trước (tránh bấm lại để không bị hủy).")
                return False, f"Tài khoản đã bày tỏ cảm xúc '{vn_name}' cho bài viết này từ trước"

            if callback:
                callback(f"{emoji} Đang thực hiện thả cảm xúc '{vn_name}' vào bài viết...")

            # 3. Phân nhánh: Nếu chỉ là LIKE thông thường, click trực tiếp nút Like.
            # Nút Like bật/tắt (bấm 2 cái = thích rồi bỏ thích), nên chỉ bấm trực tiếp ĐÚNG 1 LẦN rồi kiểm tra nút đã đổi chưa.
            # Không thấy đổi thì không bấm nút này nữa mà chuyển sang chọn "Thích" trong khay cảm xúc (không bị bật/tắt).
            if clean_reaction == "LIKE":
                self.driver.execute_script(
                    "window.__seedLikeSigBefore = (() => {" + PostLocators.JS_LIKE_BUTTON_SIGNATURE + "})();"
                )
                liked, how = self._click_until(
                    PostLocators.JS_FIND_LIKE_BUTTON, PostLocators.JS_LIKE_CLICK_TOOK_EFFECT,
                    methods=("chuột thật",),
                )
                if liked:
                    if callback:
                        callback(f"✓ Đã bấm {vn_name} bài viết thành công (bằng {how})!")
                    return True, f"Thành công ({vn_name})"
                # Bấm trực tiếp không có tác dụng -> thử cách mở khay cảm xúc bên dưới
                js_is_reacted = PostLocators.JS_LIKE_CLICK_TOOK_EFFECT

            # 4. Thả cảm xúc nâng cao (Hover bật Reactions Dock)
            if callback:
                callback(f"✨ Rê chuột (hover) vào nút Like để bật bảng cảm xúc cho '{vn_name}'...")

            all_reactions_xpath = (
                "//div[@aria-label='Yêu thích' or @aria-label='Haha' or "
                "@aria-label='Thương thương' or @aria-label='Care' or "
                "@aria-label='Love' or @aria-label='Wow' or "
                "@aria-label='Buồn' or @aria-label='Sad' or "
                "@aria-label='Phẫn nộ' or @aria-label='Angry' or "
                "@aria-label='Thích' or @aria-label='Like']"
            )

            def is_dock_open() -> bool:
                items = self.bot.safe_find_elements(By.XPATH, all_reactions_xpath)
                for it in items:
                    try:
                        if it.is_displayed() and it.size.get('width', 0) > 10:
                            return True
                    except Exception:
                        pass
                return False

            hover_target_xpaths = [
                "//div[@role='dialog']//div[@data-ad-rendering-role='like_button']/parent::div",
                "//div[@data-ad-rendering-role='like_button']/parent::div",
                "//div[@role='dialog']//div[@data-ad-rendering-role='like_button']/ancestor::div[@role='button'][1]",
                "//div[@data-ad-rendering-role='like_button']/ancestor::div[@role='button'][1]",
                "//div[@role='dialog']//div[@data-ad-rendering-role='like_button']/preceding-sibling::span[1]",
                "//div[@data-ad-rendering-role='like_button']/preceding-sibling::span[1]",
                "//div[@role='dialog']//div[@data-ad-rendering-role='like_button']",
                "//div[@data-ad-rendering-role='like_button']",
                "//div[@role='dialog']//div[@role='button' and (@aria-label='Like' or @aria-label='Thích')]",
                "//div[@role='button' and (@aria-label='Like' or @aria-label='Thích')]",
            ]

            hover_elem = None
            for hxp in hover_target_xpaths:
                elem = self.bot.safe_find_element(By.XPATH, hxp, timeout=1.5)
                if elem and elem.is_displayed():
                    hover_elem = elem
                    break

            # Reel controls may expose only the thumbs-up SVG, without a Like
            # label or Comet data marker.
            if not hover_elem:
                try:
                    hover_elem = self.driver.execute_script(PostLocators.JS_FIND_LIKE_BUTTON)
                    if hover_elem and not hover_elem.is_displayed():
                        hover_elem = None
                except Exception:
                    hover_elem = None

            if hover_elem:
                try:
                    self.driver.execute_script("arguments[0].scrollIntoView({behavior: 'instant', block: 'center'});", hover_elem)
                    self.bot.random_sleep(0.4, 0.7)
                    ActionChains(self.driver).move_to_element(hover_elem).pause(1.5).perform()

                    self.driver.execute_script("""
                        const el = arguments[0];
                        const rect = el.getBoundingClientRect();
                        const x = rect.left + rect.width / 2;
                        const y = rect.top + rect.height / 2;
                        ['pointerover', 'pointerenter', 'mouseover', 'mouseenter', 'mousemove'].forEach(type => {
                            const isPointer = type.startsWith('pointer');
                            const evt = isPointer
                                ? new PointerEvent(type, { bubbles: true, cancelable: true, view: window, clientX: x, clientY: y, pointerType: 'mouse', isPrimary: true })
                                : new MouseEvent(type, { bubbles: true, cancelable: true, view: window, clientX: x, clientY: y });
                            el.dispatchEvent(evt);
                        });
                    """, hover_elem)
                except Exception as ex:
                    logger.warning(f"Lỗi khi hover vào nút Like: {ex}")

            self.bot.random_sleep(0.8, 1.2)

            if not is_dock_open():
                bay_to_xpaths = [
                    "//div[@role='dialog']//div[@aria-label='Bày tỏ cảm xúc' and @role='button']",
                    "//div[@aria-label='Bày tỏ cảm xúc' and @role='button']",
                    "//div[@role='dialog']//div[@aria-label='Bày tỏ cảm xúc']",
                    "//div[@aria-label='Bày tỏ cảm xúc']",
                ]
                for bxp in bay_to_xpaths:
                    btn = self.bot.safe_find_element(By.XPATH, bxp, timeout=1)
                    if btn and btn.is_displayed():
                        try:
                            self.driver.execute_script("arguments[0].scrollIntoView({behavior: 'instant', block: 'center'});", btn)
                            btn.click()
                            break
                        except Exception:
                            try:
                                ActionChains(self.driver).move_to_element(btn).click().perform()
                                break
                            except Exception:
                                pass
                self.bot.random_sleep(0.8, 1.2)

            # Bấm icon cảm xúc tương ứng trong khay
            xpath_conditions = " or ".join([f"@aria-label='{lbl}'" for lbl in target_labels])
            reaction_xpaths = [
                f"//div[@role='toolbar']//div[{xpath_conditions}]",
                f"//div[@role='dialog']//div[{xpath_conditions} and (@role='button' or @tabindex='0')]",
                f"//div[{xpath_conditions} and (@role='button' or @tabindex='0')]",
                f"//div[{xpath_conditions}]",
                f"//span[{xpath_conditions}]",
            ]

            clicked_reaction = False
            for rxp in reaction_xpaths:
                elems = self.bot.safe_find_elements(By.XPATH, rxp)
                for relem in elems:
                    try:
                        if relem.is_displayed() and relem.size.get('width', 0) > 10:
                            try:
                                ActionChains(self.driver).move_to_element(relem).pause(0.2).click().perform()
                                clicked_reaction = True
                                break
                            except Exception:
                                relem.click()
                                clicked_reaction = True
                                break
                    except Exception:
                        continue
                if clicked_reaction:
                    break

            if not clicked_reaction:
                clicked_reaction = self.driver.execute_script(f"""
                    const targetLabels = {labels_json};
                    const candidates = Array.from(document.querySelectorAll('div[aria-label], span[aria-label], div[role="button"][aria-label]'));
                    const matching = candidates.filter(el => {{
                        const aria = (el.getAttribute('aria-label') || '').trim();
                        if (!targetLabels.some(lbl => aria.toLowerCase() === lbl.toLowerCase())) return false;
                        const r = el.getBoundingClientRect();
                        return r.width > 10 && r.height > 10;
                    }});
                    const targetBtn = matching.find(el => el.closest('[role="toolbar"]') || el.closest('[role="dialog"]')) || matching[0];
                    if (targetBtn) {{
                        targetBtn.scrollIntoView({{ behavior: 'instant', block: 'nearest' }});
                        const rect = targetBtn.getBoundingClientRect();
                        const x = rect.left + rect.width / 2;
                        const y = rect.top + rect.height / 2;
                        const hit = document.elementFromPoint(x, y) || targetBtn;
                        hit.focus();

                        ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click'].forEach(type => {{
                            const isPointer = type.startsWith('pointer');
                            const evt = isPointer
                                ? new PointerEvent(type, {{ bubbles: true, cancelable: true, composed: true, view: window, clientX: x, clientY: y, pointerId: 1, pointerType: 'mouse', isPrimary: true, button: 0, buttons: 1 }})
                                : new MouseEvent(type, {{ bubbles: true, cancelable: true, composed: true, view: window, clientX: x, clientY: y, button: 0, buttons: 1 }});
                            hit.dispatchEvent(evt);
                        }});
                        try {{ hit.click(); }} catch(e){{}}
                        return true;
                    }}
                    return false;
                """)

            if not clicked_reaction:
                fail_msg = f"Không bật được khay cảm xúc hoặc không tìm thấy icon '{vn_name}'"
                if callback:
                    callback(f"❌ {fail_msg}")
                return False, fail_msg

            self.bot.random_sleep(2.5, 3.5)

            if self.driver.execute_script(js_is_reacted):
                if callback:
                    callback(f"✓ Đã thả cảm xúc {vn_name} ({clean_reaction}) bài viết thành công!")
                return True, f"Thành công ({vn_name})"

            if clean_reaction == "LIKE":
                # LIKE kiểm tra được chắc chắn (nút Like có đổi hay không), không đổi thì báo thất bại thật.
                # Không gọi callback ở đây: routes đã ghi log lỗi từ thông báo trả về (tránh in 2 lần).
                return False, "Đã bấm Thích nhưng nút Like không đổi trạng thái (bài chưa được thích)"

            if callback:
                callback(f"✓ Đã bấm thả cảm xúc {vn_name} ({clean_reaction}) vào bài viết!")
            return True, f"Thành công ({vn_name})"

        except Exception as e:
            logger.error(f"Error in execute_react: {e}")
            return False, f"Lỗi thả cảm xúc: {str(e)[:80]}"

    # ─────────────────────────────────────────────────────────────
    # 2. ACTION: COMMENT BÀI VIẾT
    # ─────────────────────────────────────────────────────────────
    def execute_comment(
        self,
        target_url: str,
        content: str,
        callback: Optional[Callable[[str], None]] = None
    ) -> tuple[bool, str]:
        """Thực hiện viết bình luận bài viết Facebook."""
        if not content:
            return False, "Nội dung bình luận rỗng"

        try:
            if callback:
                callback("✍ Chuẩn bị bình luận bài viết...")

            self._open_post(target_url, callback, wait=(3.5, 6.0))

            if "login" in (self.driver.current_url or "").lower():
                return False, "Chưa đăng nhập Facebook hoặc phiên đăng nhập hết hạn"

            self.bot.human_scroll(min_dist=200, max_dist=400)
            self.bot.random_sleep(1.0, 2.0)

            comment_box = None
            for cb_xp in PostLocators.COMMENT_BOX_XPATHS:
                box = self.bot.safe_find_element(By.XPATH, cb_xp, timeout=2)
                if box and box.is_displayed():
                    comment_box = box
                    break

            if not comment_box:
                try:
                    comment_box = self.driver.execute_script(PostLocators.JS_FIND_COMMENT_BOX)
                except Exception:
                    pass

            if not comment_box:
                if callback:
                    callback("🔍 Đang tìm nút mở khung bình luận...")
                open_btn_xpaths = [
                    "//div[@role='button' and (@aria-label='Bình luận' or @aria-label='Comment' or @aria-label='Viết bình luận' or @aria-label='Write a comment' or @aria-label='Để lại bình luận')]",
                    "//div[@role='button'][.//span[text()='Bình luận' or text()='Comment']]",
                    "//span[text()='Bình luận' or text()='Comment']/ancestor::div[@role='button'][1]",
                    "//div[@role='button' and (contains(., 'Bình luận') or contains(., 'Comment'))]",
                    "//span[contains(text(), 'Bình luận') or contains(text(), 'Comment')]",
                ]
                comments_opened = False
                for ob_xp in open_btn_xpaths:
                    open_btn = self.bot.safe_find_element(By.XPATH, ob_xp, timeout=2)
                    if open_btn and open_btn.is_displayed():
                        self.bot.safe_click(open_btn)
                        self.bot.random_sleep(1.5, 2.5)
                        comments_opened = True
                        break

                # Reel layouts may expose an unlabeled comment action tile.
                if not comment_box and not comments_opened:
                    try:
                        comment_button = self.driver.execute_script(PostLocators.JS_FIND_COMMENT_BUTTON)
                        if comment_button and comment_button.is_displayed():
                            self.driver.execute_script(
                                "arguments[0].scrollIntoView({behavior: 'instant', block: 'center'});",
                                comment_button,
                            )
                            ActionChains(self.driver).move_to_element(comment_button).click().perform()
                            comments_opened = True
                            self.bot.random_sleep(1.5, 2.5)
                    except Exception:
                        pass

                # Some Reel layouts expose a native labeled button instead.
                if not comment_box and not comments_opened:
                    try:
                        comments_opened = self.driver.execute_script("""
                            const controls = Array.from(document.querySelectorAll('button, [role="button"]'));
                            const button = controls.find((el) => {
                                const label = (el.getAttribute('aria-label') || el.innerText || el.textContent || '')
                                    .replace(/\s+/g, ' ').trim().toLowerCase();
                                const rect = el.getBoundingClientRect();
                                return rect.width > 0 && rect.height > 0 &&
                                    /^(comment|comments)(\b|\s|$)/i.test(label) &&
                                    !el.closest('form');
                            });
                            if (button) { button.click(); return true; }
                            return false;
                        """)
                        if comments_opened:
                            self.bot.random_sleep(1.5, 2.5)
                    except Exception:
                        pass

                for cb_xp in PostLocators.COMMENT_BOX_XPATHS:
                    box = self.bot.safe_find_element(By.XPATH, cb_xp, timeout=3)
                    if box and box.is_displayed():
                        comment_box = box
                        break

                if not comment_box:
                    try:
                        comment_box = self.driver.execute_script("""
                            return document.querySelector('div[data-lexical-editor="true"][role="textbox"]') ||
                                   document.querySelector('div[role="textbox"][contenteditable="true"]') ||
                                   document.querySelector('div[contenteditable="true"]');
                        """)
                    except Exception:
                        pass

            if not comment_box:
                self.bot.human_scroll(min_dist=250, max_dist=450)
                self.bot.random_sleep(1.0, 2.0)
                for cb_xp in PostLocators.COMMENT_BOX_XPATHS:
                    box = self.bot.safe_find_element(By.XPATH, cb_xp, timeout=2)
                    if box:
                        comment_box = box
                        break

            if not comment_box:
                return False, "Không tìm thấy khung nhập bình luận trên bài viết này"

            try:
                self.driver.execute_script("arguments[0].scrollIntoView({behavior: 'smooth', block: 'center'});", comment_box)
            except Exception:
                pass
            self.bot.random_sleep(0.5, 1.0)

            try:
                p_child = comment_box.find_element(By.TAG_NAME, "p")
                ActionChains(self.driver).move_to_element(p_child).click().perform()
            except Exception:
                try:
                    ActionChains(self.driver).move_to_element(comment_box).click().perform()
                except Exception:
                    self.bot.safe_click(comment_box)

            try:
                self.driver.execute_script("arguments[0].focus();", comment_box)
            except Exception:
                pass
            self.bot.random_sleep(0.4, 0.8)

            if callback:
                callback("⌨ Đang nhập nội dung bình luận...")

            typed_successfully = False
            try:
                actions = ActionChains(self.driver)
                for char in content:
                    actions.send_keys(char)
                    time.sleep(random.uniform(0.02, 0.05))
                actions.perform()
                typed_successfully = True
            except Exception as e:
                logger.warning(f"ActionChains typing error: {e}")

            self.bot.random_sleep(0.5, 0.8)

            curr_val = comment_box.text or comment_box.get_attribute("textContent") or ""
            if not typed_successfully or content not in curr_val:
                try:
                    self.driver.execute_script("""
                        var el = arguments[0];
                        var txt = arguments[1];
                        el.focus();
                        var success = document.execCommand('insertText', false, txt);
                        if (!success || !(el.innerText || '').includes(txt)) {
                            var evt = new InputEvent('input', { bubbles: true, cancelable: true, inputType: 'insertText', data: txt });
                            el.dispatchEvent(evt);
                        }
                    """, comment_box, content)
                except Exception as err:
                    logger.warning(f"JS insertText fallback error: {err}")
                    try:
                        comment_box.send_keys(content)
                    except Exception as err2:
                        logger.warning(f"Fallback send_keys error: {err2}")

            editor_text = self.driver.execute_script(
                "return arguments[0]?.innerText || arguments[0]?.textContent || '';",
                comment_box,
            )
            if content not in (editor_text or ""):
                return False, "Comment text was not confirmed in the Reel comment editor"

            self.bot.random_sleep(1.0, 1.8)

            if callback:
                callback("🚀 Đang gửi bình luận...")

            submit_btn_xpaths = [
                "//div[@role='button' and @aria-label='Post comment']",
                "//div[@role='button' and @aria-label='Đăng bình luận']",
                "//div[@role='button' and contains(@aria-label, 'Đăng bình luận')]",
                "//div[@role='button' and (@aria-label='Post comment' or @aria-label='Comment' or @aria-label='Gửi' or @aria-label='Đăng')]",
                "//div[@role='button'][.//*[local-name()='svg']//*[local-name()='path' and starts-with(@d, 'M1.32')]]",
                "//div[@aria-label='Nhấn Enter để gửi' or @aria-label='Press Enter to post']",
                "//form//button[@type='submit']",
            ]

            submit_btn = None
            for s_xp in submit_btn_xpaths:
                btn = self.bot.safe_find_element(By.XPATH, s_xp, timeout=1)
                if btn and btn.is_displayed():
                    submit_btn = btn
                    break

            if not submit_btn:
                try:
                    submit_btn = self.driver.execute_script("""
                        return document.querySelector('div[role="button"][aria-label="Đăng bình luận"]') ||
                               document.querySelector('div[role="button"][aria-label*="Đăng bình luận" i]') ||
                               document.querySelector('div[role="button"][aria-label="Post comment"]') ||
                               document.querySelector('div[role="button"][aria-label="Comment"]');
                    """)
                except Exception:
                    pass

            previous_warnings = set(self.driver.execute_script(_ACTION_WARNINGS_JS))
            submitted = False
            if submit_btn:
                try:
                    is_disabled = submit_btn.get_attribute("aria-disabled")
                    if is_disabled != "true":
                        ActionChains(self.driver).move_to_element(submit_btn).click().perform()
                        submitted = True
                except Exception as e:
                    logger.warning(f"Submit button click error: {e}")

            if not submitted:
                try:
                    comment_box.send_keys(Keys.ENTER)
                    submitted = True
                except Exception:
                    pass

            if not submitted:
                return False, "Could not find or activate the comment submit button"

            warning = self._wait_for_action_warning(previous_warnings)
            if warning:
                return False, f"Facebook báo lỗi khi bình luận: {warning}"
            if callback:
                callback(f"✓ Đã gửi bình luận: \"{content[:30]}...\"")
            return True, "Thành công"

        except Exception as e:
            logger.error(f"Error in execute_comment: {e}")
            return False, f"Lỗi bình luận: {str(e)[:80]}"

    # ─────────────────────────────────────────────────────────────
    # 3. ACTION: SHARE BÀI VIẾT (CHẾ ĐỘ PUBLIC)
    # ─────────────────────────────────────────────────────────────
    def _close_share_dialog(self):
        """Đóng hộp thoại chia sẻ (và menu đối tượng nếu đang mở) bằng phím ESC, không chia sẻ."""
        for _ in range(2):
            ActionChains(self.driver).send_keys(Keys.ESCAPE).perform()
            time.sleep(0.8)

    def _wait_for_action_warning(self, previous_warnings: set[str]) -> Optional[str]:
        """Đợi cảnh báo mới sau khi đã bấm gửi. Thiếu thông báo xác nhận không phải là lỗi."""
        deadline = time.monotonic() + 5
        while True:
            for warning in self.driver.execute_script(_ACTION_WARNINGS_JS):
                if warning not in previous_warnings:
                    return warning[:200]
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.25)

    def _click_until(self, find_js: str, ok_js: str,
                     methods=("chuột thật", "JS click", "click mạnh")) -> tuple[bool, str]:
        """Bấm phần tử do find_js tìm được rồi đợi ok_js trả về true (tối đa 3 giây).
        Mỗi lần chỉ bấm 1 kiểu (chuột thật -> JS click -> click mạnh): bấm dồn nhiều lần như perform_robust_click
        có thể mở rồi lại đóng menu, hoặc bấm trúng nút khác sau khi giao diện đã đổi."""
        for how in methods:
            target = self.driver.execute_script(find_js)
            if not target:
                return False, "không tìm thấy phần tử cần bấm"
            try:
                self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", target)
                if how == "chuột thật":
                    ActionChains(self.driver).move_to_element(target).click().perform()
                elif how == "JS click":
                    self.driver.execute_script("arguments[0].click();", target)
                else:
                    perform_robust_click(self.driver, target)
            except Exception as e:
                logger.debug(f"Bấm phần tử ({how}) lỗi: {e}")
            for _ in range(6):
                time.sleep(0.5)
                if self.driver.execute_script(ok_js):
                    return True, how
        return False, f"đã thử {len(methods)} cách bấm nhưng không có tác dụng"

    def execute_share(
        self,
        target_url: str,
        callback: Optional[Callable[[str], None]] = None
    ) -> tuple[bool, str]:
        """Thực hiện chia sẻ bài viết lên Bảng tin cá nhân ở chế độ Công khai (Public)."""
        try:
            if callback:
                callback("🔄 Chuẩn bị chia sẻ bài viết...")

            # Bình luận có thể để lại popup và vị trí cuộn trên cùng URL.
            self._open_post(target_url, callback, wait=(4.0, 6.0), reload=True)

            if "login" in (self.driver.current_url or "").lower():
                return False, "Chưa đăng nhập Facebook hoặc phiên đăng nhập hết hạn"

            self.bot.random_sleep(1.5, 2.5)

            # 1. Tìm nút Chia sẻ (Share)
            if callback:
                callback("🔍 Đang tìm nút Chia sẻ (Share) của bài viết...")

            def click_share_button(driver):
                button = driver.execute_script(PostLocators.JS_FIND_SHARE_BUTTON)
                if button is None:
                    return False
                button.click()
                return True

            try:
                WebDriverWait(self.driver, 8, ignored_exceptions=(
                    ElementClickInterceptedException,
                    ElementNotInteractableException,
                    StaleElementReferenceException,
                )).until(click_share_button)
            except TimeoutException:
                return False, "Không tìm thấy nút Chia sẻ có thể bấm trên bài viết"
            self.bot.random_sleep(2.5, 3.5)

            # Menu 'Share to Feed' nếu có
            self.driver.execute_script("""
                const feedOpts = Array.from(document.querySelectorAll('div[role="menuitem"], div[role="button"], span')).filter(el => {
                    const t = (el.innerText || el.textContent || '').trim().toLowerCase();
                    return t === 'share to feed' || t === 'chia sẻ lên bảng tin' || t === 'chia sẻ ngay lên bảng tin';
                });
                for (const opt of feedOpts) {
                    const b = opt.closest('div[role="menuitem"]') || opt.closest('div[role="button"]') || opt;
                    const r = b.getBoundingClientRect();
                    if (r.width > 20 && r.height > 10) {
                        b.click();
                        break;
                    }
                }
            """)
            time.sleep(1.5)

            # 2. Kiểm tra Audience pill
            if callback:
                callback("🔍 Đang kiểm tra đối tượng chia sẻ (Audience)...")

            js_check_pill_status = """
                const findPill = () => { """ + PostLocators.JS_GET_AUDIENCE_PILL + """ };
                const pill = findPill();
                if (!pill) {
                    return { found: false, isPublic: false, text: '' };
                }
                const text = (pill.innerText || pill.textContent || '').trim();
                const lowerText = text.toLowerCase();
                const img = pill.querySelector('img');
                // Đọc cả alt của icon và aria-label của nút (vd "Edit privacy. Sharing with Public.")
                const alt = ((img ? (img.getAttribute('alt') || '') : '') + ' ' + (pill.getAttribute('aria-label') || '')).toLowerCase();

                const hasPublicWord = lowerText.includes('public') || lowerText.includes('công khai') || alt.includes('public') || alt.includes('công khai');
                const hasFriendsWord = lowerText.includes('friends') || lowerText.includes('bạn bè') || alt.includes('friends') || alt.includes('bạn bè');
                const isPublic = hasPublicWord && !hasFriendsWord;

                return {
                    found: true,
                    isPublic: isPublic,
                    hasFriends: hasFriendsWord,
                    text: text,
                    alt: alt
                };
            """

            pill_status = None
            for _ in range(5):
                pill_status = self.driver.execute_script(js_check_pill_status)
                if pill_status and pill_status.get("found"):
                    break
                time.sleep(1.0)

            is_already_public = pill_status.get("isPublic", False) if pill_status else False

            # 3. Chuyển sang Public nếu chưa phải Public
            if not is_already_public:
                if callback:
                    callback("⚙️ Chế độ chia sẻ chưa phải Public (đang là Friends), đang bấm vào để chọn Public...")

                menu_opened, how = self._click_until(
                    PostLocators.JS_GET_AUDIENCE_CLICK_TARGET, PostLocators.JS_IS_AUDIENCE_MENU_OPEN
                )
                if not menu_opened:
                    self._close_share_dialog()
                    return False, f"Không mở được menu chọn đối tượng (Post audience): {how}. Đã hủy chia sẻ"
                if callback:
                    callback(f"✓ Đã mở menu chọn đối tượng (Post audience) bằng {how}")

                self.bot.random_sleep(1.0, 1.8)

                if callback:
                    callback("⚙️ Đang chọn tùy chọn: Public (Công khai)...")

                pub_target = self.driver.execute_script("""
                    const pubCandidates = Array.from(document.querySelectorAll('div[role="dialog"] span[dir="auto"], div[role="dialog"] span, div[role="menu"] span')).filter(el => {
                        const t = (el.innerText || el.textContent || '').trim().toLowerCase();
                        return t === 'public' || t === 'công khai';
                    });
                    for (const c of pubCandidates) {
                        const target = c.closest('div[role="radio"]') || c.closest('div[role="menuitem"]') || c.closest('div[role="button"]') || c.closest('.x1i10hfl') || c;
                        const rect = target.getBoundingClientRect();
                        if (rect.width > 20 && rect.height > 10) {
                            return target;
                        }
                    }
                    return null;
                """)

                if pub_target:
                    perform_robust_click(self.driver, pub_target)
                else:
                    pub_el = self.bot.safe_find_element(By.XPATH, "//div[@role='dialog']//span[normalize-space()='Public' or normalize-space()='Công khai']", timeout=2)
                    if pub_el:
                        perform_robust_click(self.driver, pub_el)
                    else:
                        return False, "Không tìm thấy tùy chọn Public trong menu đối tượng"

                self.bot.random_sleep(1.5, 2.2)

                # Tick "Set as default audience" để Public thành đối tượng mặc định của nick (lần share sau khỏi chọn lại).
                # Ô đã tick sẵn / bị khóa (Public đã là mặc định) thì bỏ qua. Không tick được thì vẫn share Public nhưng báo cảnh báo.
                box_state = self.driver.execute_script(PostLocators.JS_DEFAULT_AUDIENCE_CHECKBOX_STATE)
                if not box_state:
                    logger.warning("Không tìm thấy ô 'Set as default audience' trong menu đối tượng")
                    if callback:
                        callback("⚠️ Không tìm thấy ô 'Set as default audience', vẫn tiếp tục chia sẻ Public")
                elif box_state.get("checked"):
                    if callback:
                        callback("✓ Ô 'Set as default audience' đã được tick sẵn")
                elif box_state.get("disabled"):
                    if callback:
                        callback("⚠️ Ô 'Set as default audience' đang bị khóa, không tick được")
                else:
                    if callback:
                        callback("⚙️ Đang tick ô 'Set as default audience' để đặt Public làm mặc định...")
                    ticked, how = self._click_until(
                        PostLocators.JS_GET_DEFAULT_AUDIENCE_CHECKBOX, PostLocators.JS_IS_DEFAULT_AUDIENCE_CHECKED
                    )
                    if not ticked:
                        logger.warning(f"Không tick được 'Set as default audience': {how}")
                    if callback:
                        callback(f"✓ Đã tick 'Set as default audience' (bằng {how})" if ticked
                                 else f"⚠️ Không tick được 'Set as default audience': {how}. Vẫn tiếp tục chia sẻ Public")
                    self.bot.random_sleep(0.8, 1.4)

                if callback:
                    callback("⚙️ Đang bấm nút Done (Xong)...")

                # Bấm Done cho tới khi menu "Post audience" đóng lại
                done_ok, how = self._click_until(
                    PostLocators.JS_GET_AUDIENCE_DONE_BUTTON, PostLocators.JS_IS_AUDIENCE_MENU_CLOSED
                )
                if not done_ok:
                    self._close_share_dialog()
                    return False, f"Không bấm được nút Done của menu đối tượng: {how}. Đã hủy chia sẻ"
                if callback:
                    callback(f"✓ Đã bấm Done, menu đối tượng đã đóng (bằng {how})")

                self.bot.random_sleep(1.0, 1.8)

                if callback:
                    callback("🔍 Đang kiểm tra xác nhận đối tượng đã chuyển sang Public...")

                confirmed_public = False
                for attempt in range(6):
                    time.sleep(1.0)
                    recheck = self.driver.execute_script(js_check_pill_status)
                    if recheck and recheck.get("isPublic"):
                        confirmed_public = True
                        break

                if not confirmed_public:
                    still_done = self.bot.safe_find_element(By.XPATH, "//div[@role='dialog']//span[normalize-space()='Done' or normalize-space()='Xong']", timeout=1)
                    if still_done and still_done.is_displayed():
                        perform_robust_click(self.driver, still_done)
                        time.sleep(2.0)
                        recheck2 = self.driver.execute_script(js_check_pill_status)
                        if recheck2 and recheck2.get("isPublic"):
                            confirmed_public = True

                if confirmed_public:
                    if callback:
                        callback("✓ Đã xác nhận đối tượng đã chuyển sang Công khai (Public) thành công!")
                else:
                    # Không xác nhận được Public -> KHÔNG bấm Share now, tránh chia sẻ ở chế độ Bạn bè
                    logger.warning("Không xác nhận được đối tượng chia sẻ là Public, hủy chia sẻ.")
                    self._close_share_dialog()
                    return False, "Không chuyển được đối tượng chia sẻ sang Công khai (Public), đã hủy chia sẻ"
            else:
                if callback:
                    callback("✓ Đối tượng chia sẻ đã là Công khai (Public), tiến hành bấm Share now...")

            # 4. Tìm và bấm Share now
            if callback:
                callback("🚀 Đang tìm và bấm nút Share now (Chia sẻ ngay)...")

            share_now_obj = self.driver.execute_script(PostLocators.JS_FIND_SHARE_NOW_BUTTON)
            share_now_elem = None
            if share_now_obj:
                share_now_elem = share_now_obj.get("btn")
            else:
                share_now_xpaths = [
                    "//span[normalize-space()='Share now' or normalize-space()='Chia sẻ ngay']/ancestor::div[@role='button'][1]",
                    "//div[@role='dialog']//span[normalize-space()='Share now' or normalize-space()='Chia sẻ ngay']",
                    "//span[normalize-space()='Share now' or normalize-space()='Chia sẻ ngay']",
                ]
                for sxp in share_now_xpaths:
                    s_el = self.bot.safe_find_element(By.XPATH, sxp, timeout=2)
                    if s_el and s_el.is_displayed():
                        share_now_elem = s_el
                        break

            if not share_now_elem:
                return False, "Không tìm thấy nút Share now để hoàn tất chia sẻ"

            previous_warnings = set(self.driver.execute_script(_ACTION_WARNINGS_JS))
            try:
                ActionChains(self.driver).move_to_element(share_now_elem).click().perform()
            except Exception:
                share_now_elem.click()

            # 5. Chờ Facebook báo nếu lượt chia sẻ bị chặn hoặc không được đăng.
            if callback:
                callback("⏳ Đang chờ cảnh báo từ Facebook sau khi chia sẻ...")
            warning = self._wait_for_action_warning(previous_warnings)
            if warning:
                return False, f"Facebook báo lỗi khi chia sẻ: {warning}"

            if callback:
                callback("✓ Đã chia sẻ bài viết ở chế độ Công khai (Public) thành công!")
            return True, "Thành công (Chia sẻ Public)"

        except Exception as e:
            logger.error(f"Error in execute_share: {e}")
            return False, f"Lỗi chia sẻ: {str(e)[:80]}"


def execute_react(
    bot: BaseFacebookBot,
    target_url: str,
    reaction_type: Optional[str] = "LIKE",
    callback: Optional[Callable[[str], None]] = None
) -> tuple[bool, str]:
    """Helper hàm gọi nhanh PostSeedingFlow.execute_react."""
    return PostSeedingFlow(bot).execute_react(target_url, reaction_type, callback)


def execute_comment(
    bot: BaseFacebookBot,
    target_url: str,
    content: str,
    callback: Optional[Callable[[str], None]] = None
) -> tuple[bool, str]:
    """Helper hàm gọi nhanh PostSeedingFlow.execute_comment."""
    return PostSeedingFlow(bot).execute_comment(target_url, content, callback)


def execute_share(
    bot: BaseFacebookBot,
    target_url: str,
    callback: Optional[Callable[[str], None]] = None
) -> tuple[bool, str]:
    """Helper hàm gọi nhanh PostSeedingFlow.execute_share."""
    return PostSeedingFlow(bot).execute_share(target_url, callback)
