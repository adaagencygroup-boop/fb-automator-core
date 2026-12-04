"""
Điều phối tạo fanpage: đăng nhập nick có sẵn, Gemini, điền form Facebook, cấp admin.
Port từ project_auto_create_page_facebook. Không gồm import tài khoản.
"""
import asyncio
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from modules.module_02_account_manager.api.router import scoped_owner
from modules.module_02_account_manager.context import owner_context, owner_scope
from modules.module_02_account_manager.database.connection import get_db
from modules.module_02_account_manager.security.hwid_collector import get_hwid
from modules.module_02_account_manager.services.events import broadcast
from modules.module_02_account_manager.services.events import broadcast as _broadcast_global

logger = logging.getLogger(__name__)
router = APIRouter(
    prefix="/api/creator",
    tags=["Module 04: Page Creator"],
    dependencies=[Depends(scoped_owner)],
)
executor = ThreadPoolExecutor(max_workers=10, thread_name_prefix="page-creator")

try:
    HWID = get_hwid()
except Exception:
    HWID = ""


def get_owner_username(request=None, explicit_owner=None):
    current = owner_context.get()
    if current:
        return current
    if explicit_owner and str(explicit_owner).strip():
        return str(explicit_owner).strip()
    return None


def check_user_license_valid(owner=None):
    """Bản quyền đã được LicenseMiddleware chặn trước khi vào API này."""
    return True


class CreatePageItem(BaseModel):
    uid: str
    page_name: str
    phone: Optional[str] = None
    email: Optional[str] = None
    address: Optional[str] = None
    loop_round: Optional[int] = 1
    owner_username: Optional[str] = None


class CreatePageRequest(BaseModel):
    pages: list[CreatePageItem]
    target_admin_uid: str
    threads: int = 2
    delay_min: int = 120
    delay_max: int = 240
    repeat_count: int = 1
    country_code: str = "+84"
    batch_id: Optional[str] = None
    owner_username: Optional[str] = None


class SettingItem(BaseModel):
    key: str
    value: str


class ManualPageRequest(BaseModel):
    page_name: str
    manager_uid: str
    page_url: Optional[str] = ""
    page_category: Optional[str] = ""


async def _run_with_owner(owner, fn):
    with owner_scope(owner):
        await fn()


def _owned_page_worker(item, target_admin_uid, country_code="+84", owner_username=None):
    with owner_scope(owner_username or (item or {}).get("owner_username")):
        return _create_page_worker(item, target_admin_uid, country_code, owner_username)


stop_task_requested = False
pause_task_requested = False
_stop_broadcasted = False
_open_browser_pending = set()
_open_browser_pending_lock = threading.Lock()
active_creator_task: Optional[asyncio.Task] = None
# Hàng đợi page theo vòng (gán khi job chạy) — dừng khẩn cấp phải xả ngay
_active_round_queues: Optional[dict] = None
_active_round_queues_lock = threading.Lock()
_current_batch_logs: list = []
_current_batch_logs_lock = threading.Lock()
_MAX_BATCH_LOGS = 1000


def _record_batch_log(level: str, message: str, uid: Optional[str] = None, extra: Optional[dict] = None):
    from datetime import datetime, timezone
    now_iso = datetime.now(timezone.utc).isoformat()
    entry = {
        "time": now_iso,
        "timestamp": now_iso,
        "level": level,
        "type": level,
        "message": message,
        "uid": uid,
        "extra": dict(extra) if isinstance(extra, dict) else {},
    }
    with _current_batch_logs_lock:
        _current_batch_logs.append(entry)
        if len(_current_batch_logs) > _MAX_BATCH_LOGS:
            del _current_batch_logs[: len(_current_batch_logs) - _MAX_BATCH_LOGS]


def _broadcast_creator(level: str, message: str, uid: Optional[str] = None, extra: Optional[dict] = None, *, force: bool = False):
    if not force and stop_task_requested:
        return None
    _record_batch_log(level, message, uid=uid, extra=extra)
    return _broadcast_global(level, message, uid=uid, extra=extra)


broadcast = _broadcast_creator


def format_creator_error(raw_err) -> str:
    """Chuẩn hóa & Việt hóa thông báo lỗi kỹ thuật (Selenium/DB/mạng), loại bỏ Stacktrace và HTML."""
    import re
    text = str(raw_err or "").strip()
    if not text:
        return "Lỗi không xác định"

    low = text.lower()
    if "element click intercepted" in low or "is not clickable at point" in low:
        return "Không thể nhấn nút thao tác do bị phần tử khác trên giao diện Facebook che khuất."
    if "none of" in low and "locators matched" in low:
        return "Không tìm thấy nút hoặc biểu mẫu cần thao tác trên giao diện Facebook (hết thời gian chờ)."
    if "timeoutexception" in low or "timed out" in low:
        return "Quá thời gian chờ phản hồi từ Facebook hoặc trình duyệt."
    if "nosuchelementexception" in low:
        return "Không tìm thấy thành phần giao diện Facebook cần thao tác."
    if "staleelementreferenceexception" in low:
        return "Giao diện Facebook vừa thay đổi trong lúc thao tác."
    if "target window already closed" in low or "no such window" in low or "chrome not reachable" in low or "webdriverexception" in low:
        return "Trình duyệt Chrome đã bị đóng hoặc mất kết nối."
    if "invalid transaction is rolled back" in low or "pendingrollbackerror" in low:
        return "Kết nối cơ sở dữ liệu tạm thời bị gián đoạn."

    # Cắt bỏ phần Stacktrace, Session info, URL tài liệu Selenium và thẻ HTML thô
    cleaned = re.split(r"(?:Stacktrace:|For documentation on this error|\(Session info:)", text, maxsplit=1)[0]
    cleaned = re.sub(r"<[^>]+>", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:220] or "Lỗi không xác định"


class CreatorStopRequested(Exception):
    """Worker bị cắt bởi Dừng khẩn cấp."""


def raise_if_creator_stopped():
    if stop_task_requested:
        raise CreatorStopRequested("stopped")


def drain_active_round_queues():
    """Xóa toàn bộ page chưa chạy để worker không bốc thêm việc."""
    with _active_round_queues_lock:
        queues = _active_round_queues
        if not queues:
            return 0
        drained = 0
        for pages_list in queues.values():
            drained += len(pages_list)
            pages_list.clear()
        return drained

from modules.module_02_account_manager.automation.browser_manager import (
    register_active_driver,
    unregister_active_driver,
    close_all_active_drivers,
    close_scoped_active_drivers,
    close_driver_for_uid,
    get_profile_lock,
)


def wait_if_paused():
    """Chờ nếu tiến trình đang ở trạng thái Tạm dừng (Pause). Thoát ngay nếu Dừng khẩn cấp."""
    global pause_task_requested, stop_task_requested
    import time
    while pause_task_requested and not stop_task_requested:
        time.sleep(0.5)


# ── Tạo Page ──

def _create_page_worker(item: dict, target_admin_uid: str, country_code: str = "+84", owner_username: Optional[str] = None):
    """Worker tạo Page chạy trong thread pool."""
    from modules.module_02_account_manager.automation.browser_manager import create_driver, human_sleep, get_profile_lock, close_driver_for_uid
    from modules.module_04_page_creator.automation.page_flow import run_page_creation, finalize_page, clean_facebook_page_url
    from modules.module_04_page_creator.automation.share_admin_flow import run_share_admin
    from modules.module_04_page_creator.integrations.gemini_client import GeminiClient
    from modules.module_04_page_creator.integrations.media_downloader import generate_ai_page_media, create_placeholder_image, validate_image
    from modules.module_02_account_manager.database.connection import SessionLocal
    from modules.module_04_page_creator.database import AccountRepo, PageRepo, SettingRepo
    from modules.module_02_account_manager.services.credentials import decrypt

    if stop_task_requested:
        return {"success": False, "reason": "stopped"}
    wait_if_paused()
    if stop_task_requested:
        return {"success": False, "reason": "stopped"}

    owner = owner_username or item.get("owner_username")
    uid = item["uid"]
    page_name = item["page_name"]

    # Gom lại mọi dòng log của lần chạy này để lưu vào CreatedPage.run_log.
    # Hàm cục bộ này CỐ Ý trùng tên với broadcast toàn cục để che nó trong phạm vi
    # worker: ~30 chỗ gọi bên dưới không phải sửa một dòng, mà vẫn vừa lên SSE vừa
    # được lưu. Thiếu nó thì popup "Chi tiết lần tạo page" trống trơn sau mọi lần
    # tạo thành công, vì log_detail chỉ được ghi khi có lỗi.
    run_log_lines = []

    def broadcast(level, message, uid=None, extra=None):
        if stop_task_requested:
            return None
        from datetime import datetime, timedelta, timezone

        stamp = datetime.now(timezone(timedelta(hours=7))).strftime("%H:%M:%S")
        run_log_lines.append(f"[{stamp}] {message}")
        return _broadcast_creator(level, message, uid=uid, extra=extra)

    def run_log_text():
        """Chuỗi log để lưu; None khi rỗng để không ghi chuỗi trắng vào DB."""
        return "\n".join(run_log_lines) or None

    broadcast("info", f"🤖 [{uid}] Bắt đầu xử lý page: '{page_name}' (Mã quốc gia: {country_code})", uid=uid, extra={"action": "step", "page_name": page_name, "step": "Bước 1/6: Bắt đầu xử lý & kết nối tài khoản", "subStage": "Khởi tạo môi trường", "percent": 15})

    # Tự động đóng trình duyệt Live cũ của nick (nếu có) để nhường quyền ưu tiên cho tiến trình Tạo Page
    wait_if_paused()
    if stop_task_requested:
        return {"success": False, "reason": "stopped"}
    close_driver_for_uid(uid)

    profile_lock = get_profile_lock(uid)
    profile_lock.acquire()

    db = SessionLocal()
    driver = None
    admin_name = ""
    try:
        raise_if_creator_stopped()
        account = AccountRepo.get_by_uid(db, uid, owner_username=owner) or AccountRepo.get_by_uid(db, uid)
        if not account:
            broadcast("error", f"❌ [{uid}] Không tìm thấy tài khoản", uid=uid, extra={"action": "failed", "page_name": page_name, "percent": 100})
            return {"success": False, "reason": "not_found"}

        try:
            password = decrypt(account.password, HWID) if account.password else ""
        except Exception as dec_err:
            password = account.password or ""
            logger.warning(f"[{uid}] Decrypt password fallback note: {dec_err}")

        # Log thông tin đầu vào bóc tách được
        input_phone = item.get("phone", "")
        input_email = item.get("email", "")
        input_address = item.get("address", "")
        broadcast("info", f"📋 [{uid}] Dữ liệu bóc tách: Page='{page_name}' | SĐT='{input_phone}' | Mail='{input_email}' | Địa chỉ='{input_address}' | Mã QG='{country_code}'", uid=uid)

        # ── Bước AI: Gọi Gemini ──
        wait_if_paused()
        raise_if_creator_stopped()
        gemini_key = SettingRepo.get(db, "gemini_api_key")
        gemini_model = SettingRepo.get(db, "gemini_model") or "gemini-3.8-flash"
        ai_data = {}
        if gemini_key and not stop_task_requested:
            try:
                broadcast("info", f"🧠 [{uid}] Đang gọi Gemini AI (Mô hình: {gemini_model}) cho Page '{page_name}'...", uid=uid, extra={"action": "step", "page_name": page_name, "step": "Bước 2/6: Gemini AI đang sinh nội dung & mô tả", "subStage": "Sinh nội dung AI", "percent": 30})
                client = GeminiClient(gemini_key)
                ai_data = client.generate_page_content(page_name, preferred_model=gemini_model, stop_checker=lambda: stop_task_requested)
                raise_if_creator_stopped()
                used_model = ai_data.get("_used_model", gemini_model)
                if ai_data.get("_fallback_from"):
                    fb_from = ai_data.get("_fallback_from")
                    fb_reason = str(ai_data.get("_fallback_reason", "Quá tải hoặc không phản hồi"))
                    if "429" in fb_reason or "ResourceExhausted" in fb_reason:
                        short_reason = "Đạt giới hạn lượt gọi (429)"
                    elif "404" in fb_reason or "NotFound" in fb_reason:
                        short_reason = "Mô hình không tồn tại hoặc đã ngừng phục vụ (404)"
                    else:
                        short_reason = fb_reason[:70]
                    broadcast("warning", f"⚠️ [{uid}] Mô hình '{fb_from}' gặp sự cố ({short_reason}). Đã tự động chuyển sang '{used_model}' thành công!", uid=uid)
                broadcast("success", f"✨ [{uid}] Gemini AI ({used_model}) đã sinh thành công các trường:", uid=uid)
                broadcast("info", f"   ├── 📌 Hạng mục: {ai_data.get('category')}", uid=uid)
                broadcast("info", f"   ├── 📝 Tiểu sử: {ai_data.get('bio')}", uid=uid)
                broadcast("info", f"   ├── 📰 Nội dung bài viết: {ai_data.get('post_content')[:90]}...", uid=uid)
                broadcast("info", f"   ├── 🖼️ Mô tả ảnh đại diện: {ai_data.get('avatar_prompt')}", uid=uid)
                broadcast("info", f"   ├── 🏙️ Mô tả ảnh bìa: {ai_data.get('cover_prompt')}", uid=uid)
                broadcast("info", f"   └── 🖼️ Mô tả ảnh bài viết: {ai_data.get('post_image_prompt')}", uid=uid)
            except CreatorStopRequested:
                raise
            except InterruptedError:
                raise CreatorStopRequested("stopped")
            except Exception as e:
                raise_if_creator_stopped()
                logger.warning(f"[{uid}] Gemini AI error: {e}")
                broadcast("warning", f"⚠️ [{uid}] Gọi Gemini AI thất bại ({e}). Chuyển sang dữ liệu mặc định.", uid=uid)
        else:
            broadcast("info", f"ℹ️ [{uid}] Chưa cấu hình khóa Gemini API. Sử dụng nội dung mặc định.", uid=uid)

        raise_if_creator_stopped()

        category = ai_data.get("category", "Dịch vụ kinh doanh")
        bio = ai_data.get("bio", f"Chào mừng bạn đến với {page_name}!")
        post_content = ai_data.get("post_content", f"Chào mừng đến với {page_name}! 🎉")
        post_image_prompt = ai_data.get("post_image_prompt", f"High quality promotional poster illustration for {page_name} matching {category} concept")

        # ── Sinh/Tải ảnh AI chuyên nghiệp chuẩn tỉ lệ FB (Avatar 800x800, Cover Banner 1640x624, Post Banner 1080x1080) ──
        broadcast("info", f"🎨 [{uid}] Đang khởi tạo bộ nhận diện thương hiệu AI (Ảnh đại diện 800x800, Ảnh bìa 1640x624 & Ảnh bài viết 1080x1080)...", uid=uid, extra={"action": "step", "page_name": page_name, "step": "Bước 3/6: Tải & tối ưu Ảnh đại diện, Ảnh bìa AI", "subStage": "Khởi tạo hình ảnh AI", "percent": 50})
        raise_if_creator_stopped()
        avatar_path = generate_ai_page_media(
            uid=uid,
            kind="avatar",
            page_name=page_name,
            prompt=ai_data.get("avatar_prompt", ""),
            stop_checker=lambda: stop_task_requested,
        )
        raise_if_creator_stopped()
        cover_path = generate_ai_page_media(
            uid=uid,
            kind="cover",
            page_name=page_name,
            prompt=ai_data.get("cover_prompt", ""),
            stop_checker=lambda: stop_task_requested,
        )
        raise_if_creator_stopped()
        post_img_path = generate_ai_page_media(
            uid=uid,
            kind="post",
            page_name=page_name,
            prompt=post_image_prompt,
            stop_checker=lambda: stop_task_requested,
        )
        raise_if_creator_stopped()

        if not validate_image(avatar_path):
            avatar_path = create_placeholder_image(uid, "avatar", page_name)
        if not validate_image(cover_path):
            cover_path = create_placeholder_image(uid, "cover", page_name)

        # ── Mở Chrome & Tạo Page ──
        raise_if_creator_stopped()
        broadcast("info", f"🌐 [{uid}] Đang mở trình duyệt & tạo Page '{page_name}'...", uid=uid, extra={"action": "step", "page_name": page_name, "step": "Bước 4/6: Mở trình duyệt & điền thông tin tạo Page", "subStage": "Điền biểu mẫu tạo Page", "percent": 70})
        driver = create_driver(uid, proxy=account.proxy if account else None, scope="creator")
        if stop_task_requested:
            try:
                from core.browser.driver import force_kill_driver
                force_kill_driver(driver)
            except Exception:
                pass
            driver = None
            raise CreatorStopRequested("stopped")
        register_active_driver(driver, uid=uid, scope="creator")

        raise_if_creator_stopped()

        # ── ĐẢM BẢO ĐÃ ĐĂNG NHẬP (Tự động đăng nhập lại nếu phiên bị hết hạn) ──
        from modules.module_02_account_manager.automation.login_flow import ensure_logged_in
        try:
            two_fa_plain = decrypt(account.two_fa, HWID) if account.two_fa else None
        except Exception:
            two_fa_plain = account.two_fa or None
        login_check = ensure_logged_in(
            driver=driver,
            uid=uid,
            password=password,
            two_fa=two_fa_plain,
            cookie=account.cookie,
        )

        if not login_check["success"]:
            clean_login_err = format_creator_error(login_check.get("error"))
            broadcast("error", f"❌ [{uid}] Phiên đăng nhập không hợp lệ: {clean_login_err}", uid=uid, extra={"action": "failed", "page_name": page_name, "percent": 100})
            try:
                db.rollback()
            except Exception:
                pass
            AccountRepo.update_login_status(db, uid, "failed")
            PageRepo.create(db, {
                "owner_username": owner,
                "creator_fb_uid": uid,
                "shared_admin_uid": target_admin_uid,
                "page_name": page_name,
                "status": "FAILED",
                "log_detail": f"Lỗi đăng nhập: {clean_login_err}",
                "run_log": run_log_text(),
            }, owner_username=owner)
            return {"success": False, "reason": "login_failed", "error": clean_login_err}

        if login_check.get("reloaded"):
            AccountRepo.update_login_status(db, uid, "logged_in")
            broadcast("success", f"✅ [{uid}] Đã tự động phục hồi phiên đăng nhập thành công!", uid=uid)

        # Lưu lại cookies mới nhất vào database
        try:
            from modules.module_02_account_manager.automation.browser_manager import extract_cookies_as_string
            fresh_cookie = extract_cookies_as_string(driver)
            if fresh_cookie and "c_user" in fresh_cookie:
                AccountRepo.update_cookies(db, uid, fresh_cookie)
        except Exception:
            pass

        # ── Đảm bảo trình duyệt luôn ở tài khoản cá nhân gốc trước khi tạo Page (tránh kẹt profile Fanpage vòng trước) ──
        try:
            from modules.module_02_account_manager.automation.login_flow import ensure_personal_profile
            ensure_personal_profile(driver, uid)
        except Exception as pe:
            logger.debug(f"[{uid}] ensure_personal_profile note: {pe}")

        raise_if_creator_stopped()
        page_result = run_page_creation(
            driver=driver,
            page_name=page_name,
            category=category,
            bio=bio,
            phone=item.get("phone", ""),
            email=item.get("email", ""),
            address=item.get("address", ""),
            avatar_path=avatar_path,
            cover_path=cover_path,
            country_code=country_code,
        )

        wait_if_paused()
        raise_if_creator_stopped()

        if not page_result["success"]:
            raw_err = page_result.get("error") or ""
            if stop_task_requested or "dừng khẩn cấp" in raw_err.lower():
                raise CreatorStopRequested("stopped")
            err_msg = format_creator_error(raw_err)
            broadcast("error", f"❌ [{uid}] Tạo page thất bại: {err_msg}", uid=uid, extra={"action": "failed", "page_name": page_name, "percent": 100})
            try:
                db.rollback()
            except Exception:
                pass
            PageRepo.create(db, {
                "owner_username": owner,
                "creator_fb_uid": uid,
                "shared_admin_uid": target_admin_uid,
                "page_name": page_name,
                "status": "FAILED",
                "log_detail": err_msg,
                "run_log": run_log_text(),
            }, owner_username=owner)
            return {"success": False, "reason": "page_create_failed", "error": err_msg}

        # Hoàn tất (Skip WhatsApp, Done)
        actual_page_url = finalize_page(driver)
        if actual_page_url and "pages/creation" not in actual_page_url:
            page_result["page_url"] = actual_page_url
            logger.info(f"[{uid}] Finalized page URL: {actual_page_url}")
        else:
            cur = clean_facebook_page_url(driver.current_url or "")
            if cur:
                page_result["page_url"] = cur
                logger.info(f"[{uid}] Fallback captured page URL: {cur}")

        final_url_so_far = clean_facebook_page_url(page_result.get("page_url", ""))
        broadcast("info", f"📄 [{uid}] Tạo Page xong. Tiến hành cấp quyền Quản trị viên...", uid=uid, extra={
            "action": "step",
            "page_name": page_name,
            "page_url": final_url_so_far,
            "step": "Bước 5/6: Phân quyền Quản trị viên (Toàn quyền)",
            "subStage": "Phân quyền Quản trị viên",
            "percent": 85
        })

        wait_if_paused()
        if stop_task_requested:
            PageRepo.create(db, {
                "owner_username": owner,
                "creator_fb_uid": uid,
                "shared_admin_uid": target_admin_uid,
                "page_name": page_name,
                "page_category": category,
                "page_url": final_url_so_far,
                "status": "PARTIAL",
                "log_detail": "Đã dừng trước khi cấp quyền quản trị viên.",
                "run_log": run_log_text(),
            }, owner_username=owner)
            return {"success": False, "reason": "stopped"}

        # ── Phân quyền Admin & Đăng bài viết chào mừng (nội dung + ảnh AI) ──
        clean_admin = (target_admin_uid or "").strip()
        is_same_uid = bool(clean_admin and clean_admin == uid.strip())

        if is_same_uid:
            broadcast(
                "info",
                f"ℹ️ [{uid}] Tài khoản nhận Quản trị viên trùng với tài khoản tạo ({uid}). Đã có sẵn toàn quyền, bỏ qua bước phân quyền.",
                uid=uid,
                extra={
                    "action": "step",
                    "page_name": page_name,
                    "page_url": final_url_so_far,
                    "step": "Bước 5/6: Đã có sẵn quyền Quản trị viên (Toàn quyền)",
                    "subStage": "Đã có quyền Quản trị viên",
                    "percent": 88,
                }
            )

        def on_share_log(level, message, extra=None):
            merged_extra = {
                "page_name": page_name,
                "page_url": final_url_so_far,
                **(extra or {}),
            } if extra else None
            prefixed = message if str(message).startswith(f"[{uid}]") or f"[{uid}]" in str(message) else f"[{uid}] {message}"
            broadcast(level, prefixed, uid=uid, extra=merged_extra)

        raise_if_creator_stopped()
        admin_result = run_share_admin(
            driver=driver,
            target_admin_uid=target_admin_uid,
            creator_password=password,
            post_content=post_content,
            image_path=post_img_path or avatar_path or cover_path,
            creator_uid=uid,
            on_log=on_share_log,
        )
        if stop_task_requested or "dừng khẩn cấp" in (admin_result.get("error") or "").lower():
            raise CreatorStopRequested("stopped")
        if not admin_result.get("admin_success", admin_result.get("success", False)):
            clean_admin_err = format_creator_error(admin_result.get("error"))
            broadcast(
                "warning",
                f"⚠️ [{uid}] Gán Quản trị viên thất bại — vẫn đã chuyển sang bước đăng bài chào mừng. Chi tiết: {clean_admin_err}",
                uid=uid,
                extra={
                    "action": "step",
                    "page_name": page_name,
                    "page_url": final_url_so_far,
                    "step": "Bước 6/6: Quản trị viên lỗi — đã chạy bước đăng bài",
                    "subStage": "Hoàn tất đăng bài",
                    "percent": 96,
                },
            )
        admin_name = (admin_result.get("admin_name") or "").strip()
        if not admin_name and is_same_uid and account is not None:
            admin_name = (account.profile_name or "").strip()
        if admin_name:
            PageRepo.remember_admin_name(db, target_admin_uid, admin_name)

        if not final_url_so_far and admin_result.get("page_url"):
            final_url_so_far = clean_facebook_page_url(admin_result["page_url"])

        if not final_url_so_far and driver:
            try:
                from selenium.webdriver.common.by import By
                for meta_xp in ['//meta[@property="og:url"]', '//link[@rel="canonical"]', '//a[contains(@href, "/profile.php?id=")]']:
                    elems = driver.find_elements(By.XPATH, meta_xp)
                    for el in elems:
                        val = el.get_attribute("content") or el.get_attribute("href") or ""
                        c = clean_facebook_page_url(val)
                        if c:
                            final_url_so_far = c
                            break
                    if final_url_so_far:
                        break
            except Exception:
                pass

        # ── Phân loại trạng thái: Admin fail vẫn coi page đã tạo, không dừng nick ──
        admin_ok = bool(admin_result.get("admin_success", admin_result.get("success", False)))
        posted_ok = bool(admin_result.get("posted", False))
        if not final_url_so_far:
            status = "FAILED"
            log = "Không lấy được liên kết Fanpage sau khi tạo"
            worker_ok = False
        elif not admin_ok:
            status = "PARTIAL"
            admin_err = format_creator_error(admin_result.get("error"))
            if posted_ok:
                log = f"Tạo trang OK, cấp Admin thất bại ({admin_err}), đã tiếp tục đăng bài chào mừng."
            elif post_content:
                log = f"Tạo trang OK, cấp Admin thất bại ({admin_err}), bước đăng bài cũng không hoàn tất."
            else:
                log = f"Tạo trang OK nhưng cấp quyền Admin thất bại: {admin_err}"
            worker_ok = True
        else:
            status = "SUCCESS"
            log = None
            worker_ok = True

        # Phát dòng tổng kết TRƯỚC khi lưu, để bản run_log lưu xuống DB có cả dòng
        # cuối — không thì popup chi tiết luôn thiếu đúng dòng người ta tìm đầu tiên.
        url_msg = f" ({final_url_so_far})" if final_url_so_far else ""
        status_label = {"SUCCESS": "Thành công", "PARTIAL": "Hoàn tất một phần", "FAILED": "Thất bại"}.get(status, status)
        post_note = " | Đã đăng bài chào mừng" if posted_ok else (" | Đăng bài chưa thành công" if post_content else "")
        if status == "SUCCESS":
            broadcast("success", f"🎉 [{uid}] Hoàn tất! Page '{page_name}'{url_msg} — Trạng thái: {status_label}{post_note}", uid=uid, extra={"action": "completed", "page_name": page_name, "page_url": final_url_so_far, "percent": 100})
        elif status == "PARTIAL":
            broadcast(
                "warning",
                f"⚠️ [{uid}] Page '{page_name}'{url_msg} — {log}",
                uid=uid,
                extra={
                    "action": "partial",
                    "status": "PARTIAL",
                    "page_name": page_name,
                    "page_url": final_url_so_far,
                    "percent": 100,
                },
            )
        else:
            broadcast("error", f"❌ [{uid}] {log}{url_msg}", uid=uid, extra={"action": "failed", "page_name": page_name, "page_url": final_url_so_far, "percent": 100, "error": log})

        # ── Lưu kết quả vào DB ──
        PageRepo.create(db, {
            "owner_username": owner,
            "creator_fb_uid": uid,
            "shared_admin_uid": target_admin_uid,
            "shared_admin_name": admin_name,
            "page_name": page_name,
            "page_category": category,
            "page_url": final_url_so_far,
            "status": status,
            "log_detail": log,
            "run_log": run_log_text(),
        }, owner_username=owner)

        # PARTIAL vẫn tính là worker chạy xong (worker_ok), để nick không bị cắt
        # khỏi các vòng sau chỉ vì bước cấp quyền Admin hỏng.
        return {"success": worker_ok, "page_url": final_url_so_far, "status": status, "reason": log}

    except CreatorStopRequested:
        return {"success": False, "reason": "stopped"}
    except Exception as e:
        if stop_task_requested:
            return {"success": False, "reason": "stopped"}
        logger.exception(f"[{uid}] Create page worker crashed: {e}")
        clean_crash = format_creator_error(e)
        broadcast("error", f"💥 [{uid}] Lỗi nghiêm trọng: {clean_crash}", uid=uid, extra={"action": "failed", "page_name": page_name, "percent": 100})
        try:
            db.rollback()
            PageRepo.create(db, {
                "owner_username": owner,
                "creator_fb_uid": uid,
                "shared_admin_uid": target_admin_uid,
                "shared_admin_name": admin_name,
                "page_name": page_name,
                "status": "FAILED",
                "log_detail": clean_crash,
                "run_log": run_log_text(),
            }, owner_username=owner)
        except Exception:
            pass
        return {"success": False, "error": clean_crash, "reason": "error"}

    finally:
        if driver:
            unregister_active_driver(driver)
            try:
                driver.quit()
            except Exception:
                pass
        db.close()
        profile_lock.release()


@router.post("/tasks/pause")
async def pause_tasks():
    """API tạm dừng ngay: worker không bốc page mới và đứng tại checkpoint tiếp theo."""
    global pause_task_requested
    pause_task_requested = True
    broadcast(
        "warning",
        "⏸️ TẠM DỪNG THÀNH CÔNG! Toàn bộ luồng đã được tạm dừng. Bấm 'Chạy tiếp' để tiếp tục.",
        extra={"action": "paused", "paused": True},
    )
    return {"paused": True}


@router.post("/tasks/resume")
async def resume_tasks():
    """API tiếp tục chạy tất cả tác vụ đang tạm dừng."""
    global pause_task_requested
    pause_task_requested = False
    broadcast(
        "info",
        "▶️ ĐÃ TIẾP TỤC CHẠY! Các luồng tạo Page đang chạy lại.",
        extra={"action": "resumed", "paused": False},
    )
    return {"resumed": True}


# ── Biến theo dõi trạng thái tác vụ toàn cục ──
current_task_status = {
    "running": False,
    "total_pages": 0,
    "repeat_count": 1,
    "threads": 2,
    "target_admin_uid": "",
    "pages": [],
    "account_names": {},
    "start_time": 0,
    "batch_id": "",
    "finished_time": 0,
    "owner_username": "",
}


@router.get("/tasks/status")
async def get_task_status(request: Request = None, owner_username: Optional[str] = None):
    """Lấy trạng thái thực thi hiện tại của Local Engine."""
    global current_task_status, pause_task_requested, stop_task_requested
    owner = get_owner_username(request, owner_username)
    status_owner = current_task_status.get("owner_username", "")
    if owner and status_owner and status_owner != owner:
        return {
            "running": False,
            "total_pages": 0,
            "repeat_count": 1,
            "threads": 2,
            "target_admin_uid": "",
            "pages": [],
            "account_names": {},
            "logs": [],
            "start_time": 0,
            "batch_id": "",
            "finished_time": 0,
            "owner_username": owner,
            "paused": False,
            "stopped": False,
        }
    with _current_batch_logs_lock:
        logs_snapshot = list(_current_batch_logs)
    return {
        **current_task_status,
        "logs": logs_snapshot,
        "paused": pause_task_requested,
        "stopped": stop_task_requested,
    }


@router.post("/tasks/stop")
async def stop_tasks():
    """API dừng khẩn cấp: cắt ngay mọi luồng tạo Page (kill Chrome + xả queue + hủy asyncio)."""
    global stop_task_requested, pause_task_requested, _stop_broadcasted, current_task_status, active_creator_task
    stop_task_requested = True
    pause_task_requested = False
    now_finished = int(time.time() * 1000)
    batch_id = current_task_status.get("batch_id") or ""
    current_task_status["running"] = False
    current_task_status["finished_time"] = now_finished

    # 1. Xả hàng đợi — không cho worker bốc page mới
    drained = drain_active_round_queues()

    # 2. Kill Chrome trước để Selenium trong ThreadPool bị ngắt ngay
    closed_uids = close_scoped_active_drivers(scope="creator", force=True)

    # 3. Hủy asyncio orchestrator (delay / gather) — không chờ cleanup để API trả về ngay
    task = active_creator_task
    if task and not task.done():
        task.cancel()

    _stop_broadcasted = True
    _broadcast_creator(
        "warning",
        f"🛑 ĐÃ DỪNG KHẨN CẤP TOÀN BỘ TẠO PAGE. Đã đóng {len(closed_uids)} trình duyệt, hủy {drained} page còn trong hàng đợi.",
        extra={
            "action": "all_finished",
            "running": False,
            "stopped": True,
            "batch_id": batch_id,
            "finished_time": now_finished,
        },
        force=True,
    )
    return {"stopped": True, "closed_uids": closed_uids, "drained_pages": drained}


@router.post("/tasks/start")
async def start_create_pages(req: CreatePageRequest, background_tasks: BackgroundTasks, request: Request = None):
    """Bắt đầu tạo Page hàng loạt trong background với hỗ trợ dừng, delay ngẫu nhiên & số lần lặp."""
    global stop_task_requested, pause_task_requested, _stop_broadcasted, current_task_status, active_creator_task
    stop_task_requested = False
    pause_task_requested = False
    _stop_broadcasted = False
    with _current_batch_logs_lock:
        _current_batch_logs.clear()

    owner = get_owner_username(request, req.owner_username)
    if owner and not check_user_license_valid(owner):
        raise HTTPException(
            status_code=403,
            detail="Tài khoản của bạn đã hết hạn bản quyền! Vui lòng liên hệ Quản trị viên để gia hạn tiếp tục sử dụng."
        )
    req.threads = max(1, min(10, req.threads))
    total_pages_per_run = len(req.pages)
    now_ts = int(time.time() * 1000)
    batch_id = req.batch_id or f"batch_{now_ts}"

    account_names = {}
    try:
        from modules.module_02_account_manager.database.connection import SessionLocal
        from modules.module_04_page_creator.database import AccountRepo
        with SessionLocal() as name_db:
            for u in {p.uid for p in req.pages if p.uid}:
                acc = AccountRepo.get_by_uid(name_db, u, owner_username=owner) or AccountRepo.get_by_uid(name_db, u)
                if acc and acc.profile_name:
                    account_names[u] = acc.profile_name
    except Exception:
        pass

    current_task_status["running"] = True
    current_task_status["total_pages"] = total_pages_per_run
    current_task_status["repeat_count"] = req.repeat_count
    current_task_status["threads"] = req.threads
    current_task_status["target_admin_uid"] = req.target_admin_uid
    current_task_status["pages"] = [p.model_dump() for p in req.pages]
    current_task_status["account_names"] = account_names
    current_task_status["start_time"] = now_ts
    current_task_status["batch_id"] = batch_id
    current_task_status["finished_time"] = 0
    current_task_status["owner_username"] = owner or ""

    broadcast("info", f"🚀 Bắt đầu tạo {total_pages_per_run} Page ({req.repeat_count} vòng lặp, {req.threads} luồng, độ trễ ngẫu nhiên: {req.delay_min}-{req.delay_max}s)...")

    async def run():
        global stop_task_requested, pause_task_requested, current_task_status
        import random, time
        loop = asyncio.get_event_loop()
        semaphore = asyncio.Semaphore(req.threads)

        # Tách danh sách pages thành hàng đợi động theo từng vòng lặp (Round 1, Round 2, ...)
        pages_by_round = {}
        for idx, p in enumerate(req.pages):
            if getattr(p, "loop_round", None) and p.loop_round > 1:
                rnd = p.loop_round
            else:
                uid_seen_count = sum(1 for prev_p in req.pages[:idx] if prev_p.uid == p.uid)
                rnd = uid_seen_count + 1
            pages_by_round.setdefault(rnd, []).append(p)

        # Nếu danh sách truyền vào chưa đủ số vòng lặp theo req.repeat_count: nhân bản
        if len(pages_by_round) < req.repeat_count and not any((getattr(p, 'loop_round', 1) or 1) > 1 for p in req.pages):
            base_pages = list(pages_by_round.get(1, []))
            for rep in range(len(pages_by_round) + 1, req.repeat_count + 1):
                pages_by_round[rep] = [bp.model_copy(update={"loop_round": rep}) for bp in base_pages]

        max_rounds = max(req.repeat_count, max(pages_by_round.keys(), default=1))
        round_locks = {rnd: asyncio.Lock() for rnd in range(1, max_rounds + 1)}
        uids = list(dict.fromkeys(p.uid for p in req.pages))

        global _active_round_queues
        with _active_round_queues_lock:
            _active_round_queues = pages_by_round

        async def account_worker(uid):
            global stop_task_requested
            for r in range(1, max_rounds + 1):
                if stop_task_requested:
                    break
                while pause_task_requested and not stop_task_requested:
                    await asyncio.sleep(0.5)
                if stop_task_requested:
                    break

                if r not in pages_by_round:
                    break

                # ── KIỂM TRA BẢN QUYỀN TRƯỚC KHI BỐC PAGE MỚI: DỪNG AN TOÀN NẾU HẾT HẠN ──
                if owner and not check_user_license_valid(owner):
                    broadcast(
                        "warning",
                        f"🛑 Bản quyền tài khoản [{owner}] đã hết hạn! Dừng an toàn hàng đợi tạo Page để bảo vệ nick Facebook không bị Checkpoint.",
                        extra={"action": "license_expired_drain"}
                    )
                    stop_task_requested = True
                    break

                # Bốc page tiếp theo trong hàng đợi của vòng r
                page_item = None
                async with round_locks[r]:
                    if stop_task_requested:
                        break
                    if pages_by_round[r]:
                        page_item = pages_by_round[r].pop(0)

                # Nếu vòng này đã hết page để bốc -> nick này dừng
                if not page_item:
                    break
                if stop_task_requested:
                    break

                page_dict = page_item.model_dump() if hasattr(page_item, "model_dump") else page_item.dict()
                page_dict["uid"] = uid
                if owner:
                    page_dict["owner_username"] = owner
                page_name = page_item.page_name

                # Thông báo cho FE cập nhật dòng page này gán cho UID này
                broadcast(
                    "info",
                    f"🎬 [{uid}] Bốc page '{page_name}' (Vòng {r})...",
                    uid=uid,
                    extra={
                        "action": "claim",
                        "page_name": page_name,
                        "uid": uid,
                        "loop_round": r,
                    },
                )

                worker_succeeded = False
                async with semaphore:
                    if stop_task_requested:
                        break
                    while pause_task_requested and not stop_task_requested:
                        await asyncio.sleep(0.5)
                    if stop_task_requested:
                        break

                    try:
                        res = await loop.run_in_executor(
                            executor,
                            _owned_page_worker,
                            page_dict,
                            req.target_admin_uid,
                            req.country_code,
                            owner,
                        )
                        if isinstance(res, dict):
                            worker_succeeded = res.get("success", False)
                        else:
                            worker_succeeded = True
                    except asyncio.CancelledError:
                        return
                    except Exception as worker_err:
                        logger.info(f"Worker task error: {worker_err}")
                        worker_succeeded = False

                # Nếu dừng khẩn cấp hoặc nick gặp lỗi checkpoint/die/thất bại: dừng nick này
                if stop_task_requested:
                    break
                if not worker_succeeded:
                    broadcast("warning", f"🛑 [{uid}] Gặp lỗi khi tạo page, dừng nick này không tiếp tục các vòng sau.", uid=uid)
                    break

                # Nếu còn vòng tiếp theo và vòng tiếp theo còn page trong pool, nghỉ delay
                next_round = r + 1
                has_next_pages = False
                if next_round in pages_by_round:
                    async with round_locks[next_round]:
                        has_next_pages = len(pages_by_round[next_round]) > 0

                if not stop_task_requested and worker_succeeded and has_next_pages:
                    delay_sec = round(random.uniform(req.delay_min, req.delay_max), 1) if req.delay_max > 0 else 0
                    if delay_sec > 0:
                        broadcast("info", f"⏳ Nick [{uid}] hoàn tất Vòng {r}, tạm nghỉ {delay_sec}s trước khi bốc page Vòng {next_round}...")
                        slept = 0.0
                        while slept < delay_sec and not stop_task_requested:
                            while pause_task_requested and not stop_task_requested:
                                await asyncio.sleep(0.5)
                            step_sleep = min(0.5, delay_sec - slept)
                            await asyncio.sleep(step_sleep)
                            slept += step_sleep

        try:
            account_tasks = [account_worker(uid) for uid in uids]
            await asyncio.gather(*account_tasks)
        except asyncio.CancelledError:
            logger.info("Main create pages task was cancelled.")
        finally:
            with _active_round_queues_lock:
                if _active_round_queues is pages_by_round:
                    _active_round_queues = None
            # Dọn sạch và thông báo hủy cho toàn bộ các page còn tồn đọng trong hàng đợi chưa kịp chạy
            remaining_unprocessed_pages = []
            for rnd_key, pages_list in pages_by_round.items():
                while pages_list:
                    remaining_unprocessed_pages.append(pages_list.pop(0))

            for rem_page in remaining_unprocessed_pages:
                if stop_task_requested and _stop_broadcasted:
                    break
                rem_name = getattr(rem_page, 'page_name', '') or (rem_page.get('page_name') if isinstance(rem_page, dict) else '')
                rem_uid = getattr(rem_page, 'uid', '') or (rem_page.get('uid') if isinstance(rem_page, dict) else '')
                reason = "Bị hủy do người dùng dừng khẩn cấp" if stop_task_requested else "Bị hủy do tài khoản phụ trách gặp lỗi ở vòng trước"
                broadcast(
                    "warning",
                    f"⚠️ Page '{rem_name}' {reason}.",
                    uid=rem_uid,
                    extra={
                        "action": "failed",
                        "page_name": rem_name,
                        "uid": rem_uid,
                        "error": reason,
                        "percent": 100,
                    }
                )

            now_finished = int(time.time() * 1000)
            if not current_task_status.get("finished_time"):
                current_task_status["finished_time"] = now_finished
            is_stopped_run = bool(stop_task_requested)
            if is_stopped_run:
                if not _stop_broadcasted:
                    _broadcast_creator(
                        "warning",
                        "🛑 TẤT CẢ TÁC VỤ TẠO PAGE ĐÃ ĐƯỢC DỪNG HOÀN TOÀN.",
                        extra={
                            "action": "all_finished",
                            "running": False,
                            "stopped": True,
                            "batch_id": batch_id,
                            "finished_time": current_task_status["finished_time"],
                        },
                        force=True,
                    )
            else:
                broadcast(
                    "success",
                    "🏁 Hoàn tất tất cả tác vụ tạo Page!",
                    extra={
                        "action": "all_finished",
                        "running": False,
                        "stopped": False,
                        "batch_id": batch_id,
                        "finished_time": now_finished,
                    }
                )
            current_task_status["running"] = False
            close_scoped_active_drivers(scope="creator", force=is_stopped_run)
            # Giữ stop_task_requested=True đến khi /tasks/start job mới — worker thread còn đọc cờ
            pause_task_requested = False

    active_creator_task = asyncio.create_task(_run_with_owner(owner, run))
    return {"started": True, "count": total_pages_per_run, "repeat_count": req.repeat_count}


# ── Lịch sử Page ──

@router.get("/pages/history")
async def page_history(request: Request = None, owner_username: Optional[str] = None, db: Session = Depends(get_db)):
    """Lấy toàn bộ lịch sử Page đã tạo theo owner_username."""
    from modules.module_04_page_creator.automation.page_flow import clean_facebook_page_url
    from modules.module_04_page_creator.database import PageRepo, to_vn_iso
    owner = get_owner_username(request, owner_username)
    pages = PageRepo.get_all(db, owner_username=owner)
    # Tên nick đã tạo page, để bảng lịch sử hiện cột "Tài khoản tạo" chứ không chỉ UID.
    creator_names = _manager_names(db, {(p.creator_fb_uid or "").strip() for p in pages}, owner)
    return [
        {
            "id": p.id,
            "owner_username": p.owner_username,
            "creator_fb_uid": p.creator_fb_uid,
            "creator_name": creator_names.get((p.creator_fb_uid or "").strip(), ""),
            "shared_admin_uid": p.shared_admin_uid,
            "shared_admin_name": p.shared_admin_name or "",
            "page_name": p.page_name,
            "page_category": p.page_category,
            "page_url": clean_facebook_page_url(p.page_url) if p.page_url else None,
            "status": p.status,
            "log_detail": p.log_detail,
            # Toàn bộ log của lần chạy; log_detail chỉ là lý do lỗi ngắn hiện trên bảng.
            "run_log": p.run_log,
            "created_at": to_vn_iso(p.created_at),
        }
        for p in pages
    ]


def _manager_uid(page):
    admin = (page.shared_admin_uid or "").strip()
    return admin or (page.creator_fb_uid or "").strip()


def _manager_names(db, uids, owner):
    wanted = [uid for uid in uids if uid]
    if not wanted:
        return {}
    from modules.module_02_account_manager.database.models import Account

    names = {}
    for account in db.query(Account).filter(Account.uid.in_(wanted)).all():
        if owner and account.user_id and str(account.user_id) != str(owner):
            continue
        label = (account.profile_name or "").strip()
        if not label:
            continue
        current = names.get(account.uid)
        if current is None or (owner and str(account.user_id or "") == str(owner)):
            names[account.uid] = label
    return names


def _managed_row(page, names):
    from modules.module_04_page_creator.automation.facebook_urls import facebook_picture_url
    from modules.module_04_page_creator.automation.page_flow import clean_facebook_page_url
    from modules.module_04_page_creator.database import to_vn_iso

    manager = _manager_uid(page)
    page_url = clean_facebook_page_url(page.page_url) if page.page_url else ""
    return {
        "id": page.id,
        "page_name": page.page_name,
        "page_category": page.page_category or "",
        "page_url": page_url,
        "page_avatar_url": facebook_picture_url(page_url),
        "status": page.status,
        "creator_fb_uid": page.creator_fb_uid,
        "manager_uid": manager,
        "manager_name": names.get(manager) or (page.shared_admin_name or ""),
        "manager_avatar_url": facebook_picture_url(manager),
        "created_at": to_vn_iso(page.created_at),
    }


@router.get("/pages/managed")
def list_managed_pages(db: Session = Depends(get_db)):
    """Danh sách fanpage Module 4, kèm tài khoản đang quản lý."""
    from modules.module_04_page_creator.database import PageRepo

    owner = get_owner_username()
    pages = PageRepo.get_all(db, owner_username=owner)
    names = _manager_names(db, {_manager_uid(page) for page in pages}, owner)
    return {"pages": [_managed_row(page, names) for page in pages]}


@router.post("/pages/manual")
def add_manual_page(req: ManualPageRequest, db: Session = Depends(get_db)):
    """Thêm fanpage có sẵn vào danh sách, không tạo page trên Facebook."""
    from modules.module_04_page_creator.automation.page_flow import clean_facebook_page_url
    from modules.module_04_page_creator.database import PageRepo

    name = (req.page_name or "").strip()
    manager = (req.manager_uid or "").strip()
    if not name or len(name) > 255:
        raise HTTPException(status_code=400, detail="Nhập tên fanpage.")
    if not manager.isdigit() or not (4 <= len(manager) <= 20):
        raise HTTPException(status_code=400, detail="UID quản lý phải là số Facebook.")
    url = clean_facebook_page_url(req.page_url or "")
    if (req.page_url or "").strip() and not url:
        raise HTTPException(status_code=400, detail="Link fanpage không hợp lệ.")
    owner = get_owner_username()
    page = PageRepo.create(
        db,
        {
            "creator_fb_uid": manager,
            "shared_admin_uid": manager,
            "page_name": name,
            "page_category": (req.page_category or "").strip(),
            "page_url": url,
            "status": "SUCCESS",
            "log_detail": "Thêm tay từ danh sách Fanpage",
        },
        owner_username=owner,
    )
    names = _manager_names(db, {manager}, owner)
    return {"page": _managed_row(page, names)}


@router.delete("/pages/{page_id}")
def delete_managed_page(page_id: int, db: Session = Depends(get_db)):
    from modules.module_04_page_creator.database import PageRepo

    owner = get_owner_username()
    if not PageRepo.delete_owned(db, page_id, owner_username=owner):
        raise HTTPException(status_code=404, detail="Không tìm thấy fanpage.")
    return {"success": True}


class GeminiTestBody(BaseModel):
    api_key: str
    model_name: str = "gemini-3-flash-preview"


def _provider_message(response) -> str:
    try:
        body = response.json()
    except ValueError:
        return f"HTTP {response.status_code}"
    detail = body.get("error", body) if isinstance(body, dict) else body
    if isinstance(detail, dict):
        return str(detail.get("message") or detail.get("status") or f"HTTP {response.status_code}")
    return str(detail or f"HTTP {response.status_code}")


_KEY_BROKEN_TOKENS = ("api key not valid", "api_key_invalid", "invalid api key", "permission_denied")


@router.post("/gemini/test-key")
def test_gemini_key(body: GeminiTestBody, db: Session = Depends(get_db)):
    """Gọi Gemini thật để kiểm tra key + model; chỉ lưu khi dùng được."""
    import httpx

    from modules.module_04_page_creator.database import SettingRepo
    from modules.module_05_page_manager.vi_messages import suggested_replacement, vi_gemini_message

    from modules.module_04_page_creator.integrations.gemini_client import gemini_candidate_models

    api_key = (body.api_key or "").strip()
    if len(api_key) < 20:
        raise HTTPException(status_code=400, detail="Gemini API key quá ngắn hoặc đang để trống.")
    candidates = gemini_candidate_models(body.model_name)
    selected = candidates[0]
    last_error = ""
    for model in candidates:
        try:
            response = httpx.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                json={"contents": [{"parts": [{"text": "Reply with OK"}]}]},
                timeout=30,
            )
        except httpx.HTTPError as exc:
            last_error = str(exc) or "Không kết nối được Gemini."
            continue
        if response.status_code == 200:
            SettingRepo.set(db, "gemini_api_key", api_key)
            SettingRepo.set(db, "gemini_model", model)
            if model == selected:
                message = f"Gemini key dùng được với {model}. Đã lưu cho lần tạo page tiếp theo."
            else:
                message = (f"Gemini key dùng được. {selected} đang bận nên đã chuyển sang {model}. "
                           "Đã lưu cho lần tạo page tiếp theo.")
            return {"gemini": "ok", "model": model, "requested_model": selected, "message": message}
        last_error = _provider_message(response)
        if any(token in last_error.lower() for token in _KEY_BROKEN_TOKENS):
            raise HTTPException(status_code=400, detail=vi_gemini_message(last_error))
    detail = vi_gemini_message(last_error) if last_error else "Không kết nối được Gemini."
    hint = suggested_replacement(last_error)
    if hint and hint not in detail:
        detail = f"{detail} Gợi ý thử {hint}."
    raise HTTPException(status_code=400, detail=f"Đã thử {len(candidates)} model, không cái nào dùng được. {detail}")


@router.get("/settings")
async def get_settings(db: Session = Depends(get_db)):
    from modules.module_04_page_creator.database import SettingRepo
    return SettingRepo.get_all(db)


@router.post("/settings")
async def save_setting(item: SettingItem, db: Session = Depends(get_db)):
    from modules.module_04_page_creator.database import SettingRepo
    SettingRepo.set(db, item.key, item.value)
    return {"saved": True}
