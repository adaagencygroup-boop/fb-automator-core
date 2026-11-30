"""
post_runner.py
Module 03 - Tab 2: Quản lý phiên và điều phối đa luồng chạy Đăng bài (Post Runner).
Hỗ trợ:
  - ThreadPoolExecutor theo đúng thread_count
  - Cờ Pause / Resume tức thời (freeze / unfreeze worker)
  - Cờ Emergency Stop (dừng khẩn cấp, dọn dẹp driver)
  - Bắn log theo định dạng chuẩn ra giao diện UI
"""
import os
import re
import time
import random
import logging
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, Any, List, Optional, Callable, Tuple

from modules.module_03_acc_farm import post_repository
from modules.module_03_acc_farm.post_flow import (
    publish_status_post,
    publish_reels_post,
    publish_story_post,
    check_account_health,
    PostAccountDead,
    PostFeatureBlocked,
    PublishUnconfirmed
)

logger = logging.getLogger(__name__)


def humanize_post_error(exc_or_msg: Any) -> str:
    """
    Việt hóa thông báo lỗi đăng bài cho UI / error_message.
    Bỏ stacktrace Selenium, map lỗi kỹ thuật → câu tiếng Việt ngắn.
    """
    if isinstance(exc_or_msg, BaseException):
        raw = f"{type(exc_or_msg).__name__}: {exc_or_msg}"
        exc_name = type(exc_or_msg).__name__
    else:
        raw = str(exc_or_msg or "").strip()
        exc_name = ""
        if ":" in raw:
            exc_name = raw.split(":", 1)[0].strip()

    # Cắt stacktrace / heap địa chỉ Chrome
    text = raw
    for sep in ("Stacktrace:", "Stack trace:", "(Session info:", "Backtrace:"):
        if sep in text:
            text = text.split(sep, 1)[0].strip()
    # Bỏ dòng địa chỉ "(No symbol)" dài
    lines = [ln for ln in text.splitlines() if ln.strip() and "No symbol" not in ln]
    text = " ".join(lines).strip() or raw
    low = text.lower()

    if isinstance(exc_or_msg, PostAccountDead) or "postaccountdead" in low:
        return str(exc_or_msg) if isinstance(exc_or_msg, PostAccountDead) else (
            text.split(":", 1)[-1].strip() or "Tài khoản Facebook đã chết / checkpoint."
        )
    if isinstance(exc_or_msg, PostFeatureBlocked) or "postfeatureblocked" in low:
        return str(exc_or_msg) if isinstance(exc_or_msg, PostFeatureBlocked) else (
            text.split(":", 1)[-1].strip() or "Tài khoản bị hạn chế chức năng đăng bài."
        )
    if isinstance(exc_or_msg, PublishUnconfirmed) or "publishunconfirmed" in low:
        msg = str(exc_or_msg) if isinstance(exc_or_msg, PublishUnconfirmed) else text
        # Giữ câu tiếng Việt sẵn có, bỏ prefix class
        if ":" in msg and msg.lower().startswith("publishunconfirmed"):
            msg = msg.split(":", 1)[-1].strip()
        return msg or "Không xác nhận được bài đã đăng lên Facebook (hết thời gian chờ)."

    # Cửa sổ/tab Chrome đã bị đóng (user đóng tay, stop, hoặc crash tab)
    if (
        "no such window" in low
        or "target window already closed" in low
        or "web view not found" in low
        or exc_name == "NoSuchWindowException"
    ):
        return (
            "Cửa sổ Chrome đã bị đóng trong lúc đăng bài "
            "(tab/window không còn tồn tại). "
            "Không đóng cửa sổ Chrome khi đang chạy; hãy chạy lại bài này."
        )

    # Mất kết nối ChromeDriver / trình duyệt đã đóng
    if any(
        k in low
        for k in (
            "maxretryerror",
            "newconnectionerror",
            "winerror 10061",
            "actively refused",
            "connection refused",
            "httpconnectionpool",
            "failed to establish a new connection",
            "connectionreseterror",
            "remotedisconnected",
            "invalid session id",
            "chrome not reachable",
            "disconnected: not connected to devtools",
        )
    ) or exc_name in ("MaxRetryError", "NewConnectionError", "WebDriverException"):
        return (
            "Mất kết nối với trình duyệt Chrome trong lúc đăng bài "
            "(Chrome/ChromeDriver đã đóng hoặc không phản hồi). "
            "Hãy chạy lại bài này; tránh đóng cửa sổ Chrome khi đang đăng."
        )

    if "staleelement" in low or exc_name == "StaleElementReferenceException":
        return (
            "Giao diện Facebook vừa thay đổi khi đang thao tác (phần tử DOM bị cũ). "
            "Hệ thống không bấm được nút đúng lúc — hãy thử đăng lại bài này."
        )

    if "nosuchelement" in low or exc_name == "NoSuchElementException":
        return (
            "Không tìm thấy nút/ô nhập trên Facebook (giao diện đổi hoặc trang chưa tải xong). "
            "Hãy thử đăng lại hoặc kiểm tra phiên đăng nhập."
        )

    if "timeoutexception" in low or exc_name == "TimeoutException" or "timed out" in low:
        return (
            "Hết thời gian chờ phần tử trên Facebook phản hồi. "
            "Mạng chậm hoặc trang tải lâu — hãy thử đăng lại."
        )

    if "elementclickintercepted" in low or "element not interactable" in low:
        return (
            "Không thể bấm nút vì bị lớp giao diện khác che (popup/dialog). "
            "Hãy thử đăng lại bài này."
        )

    if "không tìm thấy" in low or text.startswith("Không ") or "cảnh báo" in low[:20]:
        # Đã là tiếng Việt từ RuntimeError trong post_flow
        return text[:500]

    # Rút gọn lỗi lạ: bỏ prefix ExceptionType nếu còn
    short = text
    if exc_name and short.startswith(exc_name):
        short = short[len(exc_name):].lstrip(": ").strip() or short
    if len(short) > 280:
        short = short[:277] + "..."
    return f"Lỗi đăng bài: {short}"


class PostLoginFailed(RuntimeError):
    """Mất phiên đăng nhập (cookie hết hạn / profile bị đăng xuất) và đăng nhập lại không được.
    KHÔNG phải acc chết → không đánh dấu die ở Module 2."""


# Lý do từ check_account_health cho thấy acc thật sự bị khóa/checkpoint (không đăng nhập lại được)
_REAL_DEAD_HINTS = ("khóa", "checkpoint", "xác minh", "vô hiệu")
# Nick đang bận ở module khác (giữ khoá profile): chờ tối đa bấy nhiêu giây rồi báo lỗi bài đó
PROFILE_BUSY_WAIT_SECONDS = 180


def classify_error(exc: Exception) -> tuple[str, str]:
    if isinstance(exc, PostLoginFailed):
        return "FAILED", str(exc)[:500]
    if isinstance(exc, PostAccountDead):
        return "DIE", humanize_post_error(exc)
    if isinstance(exc, PostFeatureBlocked):
        return "BLOCKED", humanize_post_error(exc)
    if isinstance(exc, PublishUnconfirmed):
        return "FAILED", humanize_post_error(exc)
    return "FAILED", humanize_post_error(exc)


class PostRunner:
    def __init__(self):
        self._lock = threading.Lock()
        self._active_session_id: Optional[str] = None
        self._post_type: Optional[str] = "status"
        self._session_accounts: List[str] = []
        self._pause_event = threading.Event()
        self._pause_event.set() # Mặc định set = đang chạy, clear = tạm dừng
        # Luồng đã thực sự đứng yên khi tạm dừng (đã ghi checkpoint / đang chờ ở đầu vòng lặp).
        # FE chỉ mở nút "Tiếp tục" khi mọi luồng còn sống đã vào đây.
        self._parked_threads: set = set()
        self._stop_event = threading.Event()
        self._schedule_event = threading.Event()
        self._schedule_event.set() # Mặc định set = không hẹn giờ hoặc đã đến giờ
        self._scheduler_thread: Optional[threading.Thread] = None
        self._schedule_enabled: bool = False
        self._scheduled_time_str: Optional[str] = None
        self._executor: Optional[ThreadPoolExecutor] = None
        self._active_drivers: Dict[str, Any] = {} # thread_id -> driver
        self._active_threads: Dict[str, Dict[str, Any]] = {} # thread_id -> worker slot (nội bộ)
        # Danh sách tiến trình theo BÀI VIẾT (không theo số luồng) — UI đọc từ đây
        self._progress_posts: Dict[str, Dict[str, Any]] = {}  # post_id -> row
        self._progress_order: List[str] = []
        # Giữ session_id để get_status vẫn rehydrate đủ bài sau khi phiên DONE
        self._ui_session_id: Optional[str] = None
        self._finished_thread_count: int = 0
        self._total_thread_count: int = 1
        self._account_credentials: Dict[str, Dict[str, Any]] = {}
        self._metrics = {
            "running": 0,
            "paused": 0,
            "waiting": 0,
            "completed": 0,
            "systemError": 0,
            "deadAccount": 0,
            "stopped": 0,
        }
        # Đồng hồ tiến trình: không đếm thời gian khi đang tạm dừng (giống Farm ProgressMonitor)
        self._paused_at: Optional[float] = None
        self._paused_seconds: float = 0.0
        self._logs: List[Dict[str, Any]] = []
        self._log_listeners: List[Callable[[Dict[str, Any]], None]] = []
        # Khoảng nghỉ giữa 2 bài của phiên hiện tại (để ước tính giờ xong)
        self._delay_range: Tuple[int, int] = (600, 900)

    def _pause_clock_reset(self) -> None:
        self._paused_at = None
        self._paused_seconds = 0.0

    def _pause_clock_seconds(self) -> float:
        """Tổng giây đã tạm dừng (kể cả đang pause dở)."""
        total = float(self._paused_seconds or 0.0)
        if self._paused_at is not None:
            total += max(0.0, time.time() - self._paused_at)
        return total

    _WAITING_CLOCK = ("Chờ thực thi", "Đang chờ")
    _TERMINAL_CLOCK = ("Hoàn thành", "Lỗi hệ thống", "Acc chết", "Đã dừng")

    @staticmethod
    def _format_elapsed(start_t: float, end_t: float, pause_secs: float) -> str:
        elapsed = int(max(0.0, end_t - start_t - pause_secs))
        mins, secs = divmod(elapsed, 60)
        return f"{mins}:{str(secs).zfill(2)}"

    def _row_elapsed_label(self, row: Dict[str, Any], pause_secs: float) -> str:
        """Chờ = 0:00. Đang chạy = từ lúc nhận bài. Xong/lỗi = đứng tại thời điểm kết thúc."""
        frozen = row.get("elapsedFrozen")
        if frozen:
            return str(frozen)
        status = row.get("status")
        start_t = row.get("startTime")
        if status in self._WAITING_CLOCK or not start_t:
            return "0:00"
        if status in self._TERMINAL_CLOCK:
            self._freeze_row_clock(row, pause_secs)
            return str(row.get("elapsedFrozen") or "0:00")
        return self._format_elapsed(float(start_t), time.time(), pause_secs)

    def _freeze_row_clock(self, row: Optional[Dict[str, Any]], pause_secs: Optional[float] = None) -> None:
        if not row or row.get("elapsedFrozen"):
            return
        status = row.get("status")
        start_t = row.get("startTime")
        if status in self._WAITING_CLOCK or not start_t:
            row["elapsedFrozen"] = "0:00"
            return
        if status not in self._TERMINAL_CLOCK:
            return
        end_t = time.time()
        row["endTime"] = end_t
        row["elapsedFrozen"] = self._format_elapsed(
            float(start_t),
            end_t,
            self._pause_clock_seconds() if pause_secs is None else pause_secs,
        )

    @staticmethod
    def _content_preview_from_post(post: Dict[str, Any], post_type: str = "status") -> str:
        m_file = os.path.basename(post.get("media_path") or "")
        c_text = (post.get("content") or "").strip().replace("\n", " ")
        if m_file and c_text:
            content_preview = f"[{m_file}] {c_text}"
        elif m_file:
            content_preview = f"[{m_file}]"
        else:
            content_preview = c_text or f"Đang chuẩn bị {post_type.upper()}..."
        if len(content_preview) > 45:
            content_preview = content_preview[:45] + "..."
        return content_preview

    @staticmethod
    def _post_content_fields(post: Dict[str, Any], post_type: Optional[str] = None) -> Dict[str, Any]:
        """Full content + media paths for locked progress preview (not truncated)."""
        ptype = (post_type or post.get("post_type") or "status") or "status"
        content = (post.get("content") or "").strip()
        image_paths = post_repository.normalize_image_paths(
            post.get("image_paths"),
            post.get("image_path"),
        )
        media_path = (post.get("media_path") or "").strip() or None
        post_url = (post.get("facebook_post_url") or post.get("postUrl") or "").strip() or None
        return {
            "content": content,
            "imagePaths": image_paths,
            "mediaPath": media_path,
            "mediaName": os.path.basename(media_path) if media_path else "",
            "postType": ptype,
            "postUrl": post_url,
        }

    @staticmethod
    def _coerce_publish_url(result: Any) -> Tuple[Optional[str], bool]:
        """Chuẩn hóa StatusUrlResult | (url, is_permalink) | str → (url_cleaned, is_permalink)."""
        from modules.module_03_acc_farm.post_flow import (
            _clean_facebook_url,
            is_status_permalink,
        )

        def _norm(url: Optional[str], is_perm: bool) -> Tuple[Optional[str], bool]:
            if not url:
                return None, False
            cleaned = _clean_facebook_url(str(url).strip())
            if not cleaned:
                return None, False
            # Profile / không có mã bài → không được đánh dấu permalink
            if not is_status_permalink(cleaned):
                return cleaned, False
            return cleaned, bool(is_perm)

        if result is None:
            return None, False
        if hasattr(result, "is_permalink") and hasattr(result, "url"):
            url_attr = getattr(result, "url", None)
            return _norm(
                (str(url_attr).strip() or None) if url_attr is not None else None,
                bool(getattr(result, "is_permalink", False)),
            )
        if isinstance(result, tuple) and len(result) >= 1:
            url = result[0]
            if hasattr(url, "url") and hasattr(url, "is_permalink"):
                return _norm(
                    (str(url.url).strip() or None) if url.url is not None else None,
                    bool(url.is_permalink),
                )
            is_perm = bool(result[1]) if len(result) > 1 else True
            if isinstance(url, str) and url.strip():
                return _norm(url.strip(), is_perm)
            return None, False
        if isinstance(result, str) and result.strip():
            if result.startswith("StatusUrlResult("):
                m = re.search(r"url=['\"]([^'\"]+)['\"]", result)
                is_perm = "is_permalink=True" in result
                return _norm(m.group(1) if m else None, is_perm)
            return _norm(result.strip(), True)
        return None, False

    @staticmethod
    def _db_status_to_ui(db_status: Optional[str]) -> str:
        s = (db_status or "").upper()
        if s == "PUBLISHED":
            return "Hoàn thành"
        if s == "DIE":
            return "Acc chết"
        if s in ("STOPPED", "CANCELLED"):
            return "Đã dừng"
        if s in ("FAILED", "ERROR", "BLOCKED"):
            return "Lỗi hệ thống"
        if s == "RUNNING":
            return "Đang chạy"
        return "Chờ thực thi"

    def _rehydrate_progress_from_db(self, session_id: Optional[str]) -> None:
        """Đảm bảo list tiến trình đủ mọi bài của session (không phụ thuộc số luồng)."""
        sid = str(session_id or "").strip()
        if not sid:
            return
        try:
            posts = post_repository.list_session_posts(sid)
        except Exception as e:
            logger.debug(f"rehydrate progress bỏ qua: {e}")
            return
        if not posts:
            return
        # Merge: giữ activity in-memory nếu đã có, bổ sung bài thiếu từ DB
        for post in posts:
            pid = str(post.get("id") or "")
            if not pid:
                continue
            detail = self._post_content_fields(post, self._post_type or post.get("post_type"))
            ui_status = self._db_status_to_ui(post.get("status"))
            preview = self._content_preview_from_post(post, self._post_type or "status")
            existing = self._progress_posts.get(pid)
            if existing:
                # Đồng bộ status từ DB nếu bài đã kết thúc
                if ui_status in ("Hoàn thành", "Lỗi hệ thống", "Acc chết", "Đã dừng"):
                    existing["status"] = ui_status
                    self._freeze_row_clock(existing)
                    if post.get("error_message"):
                        existing["currentActivity"] = post.get("error_message")
                    elif ui_status == "Hoàn thành" and not (existing.get("currentActivity") or "").startswith("XUẤT BẢN"):
                        existing["currentActivity"] = existing.get("currentActivity") or "Đăng bài hoàn tất."
                for k, v in detail.items():
                    if v and not existing.get(k):
                        existing[k] = v
                if detail.get("postUrl") and not existing.get("postUrl"):
                    existing["postUrl"] = detail["postUrl"]
                    existing["isPermalink"] = existing.get("isPermalink")
                    if existing.get("isPermalink") is None and detail["postUrl"]:
                        u = detail["postUrl"]
                        existing["isPermalink"] = (
                            "/posts/" in u
                            or "permalink.php" in u
                            or "story_fbid=" in u
                            or "pfbid" in u
                        )
                if preview and (
                    not existing.get("contentPreview")
                    or existing.get("contentPreview", "").startswith("Đang chuẩn bị")
                ):
                    existing["contentPreview"] = preview
                continue
            post_url = detail.get("postUrl")
            is_perm = None
            if post_url:
                is_perm = (
                    "/posts/" in post_url
                    or "permalink.php" in post_url
                    or "story_fbid=" in post_url
                    or "pfbid" in post_url
                )
            self._progress_order.append(pid)
            self._progress_posts[pid] = {
                "id": pid,
                "threadId": "—",
                "accountUid": str(post.get("account_uid") or "-"),
                "accountName": post.get("account_name") or post.get("account_uid") or "Tài khoản",
                "status": ui_status,
                "contentPreview": preview,
                "currentActivity": (post.get("error_message") or "").strip()
                or (
                    "XUẤT BẢN THÀNH CÔNG!"
                    if ui_status == "Hoàn thành"
                    else "Đang chờ trong hàng đợi..."
                ),
                "isPermalink": is_perm,
                **detail,
            }

    def _seed_progress_posts(
        self,
        session_id: str,
        *,
        initial_status: str = "Chờ thực thi",
        initial_activity: str = "Đang chờ trong hàng đợi...",
        content_override: Optional[str] = None,
    ) -> None:
        """Khởi tạo 1 dòng tiến trình cho mỗi bài PENDING/đã tạo trong session."""
        posts = post_repository.list_session_posts(session_id)
        self._progress_posts.clear()
        self._progress_order.clear()
        for post in posts:
            pid = str(post.get("id") or "")
            if not pid:
                continue
            uid = str(post.get("account_uid") or "")
            name = post.get("account_name") or uid or "Tài khoản"
            detail = self._post_content_fields(post, self._post_type or post.get("post_type"))
            self._progress_order.append(pid)
            self._progress_posts[pid] = {
                "id": pid,
                "threadId": "—",
                "accountUid": uid or "-",
                "accountName": name,
                "status": initial_status,
                "contentPreview": content_override
                or self._content_preview_from_post(post, self._post_type or "status"),
                "currentActivity": initial_activity,
                **detail,
            }

    def _update_progress_post(self, post_id: Any, **fields: Any) -> None:
        pid = str(post_id or "")
        if not pid:
            return
        row = self._progress_posts.get(pid)
        if not row:
            return
        row.update(fields)
        self._freeze_row_clock(row)

    def _set_checkpoint(
        self,
        thread_name: str,
        post_id: Any,
        step: str,
        activity: Optional[str] = None,
    ) -> None:
        """Ghi bước pipeline hiện tại (in-memory) để pause/resume và UI giám sát."""
        step_name = str(step or "").strip() or "UNKNOWN"
        pid = str(post_id or "")
        activity_text = activity or f"Checkpoint: {step_name}"
        with self._lock:
            if thread_name in self._active_threads:
                self._active_threads[thread_name]["checkpoint"] = step_name
                self._active_threads[thread_name]["currentActivity"] = activity_text
                if pid:
                    self._active_threads[thread_name]["id"] = pid
            if pid and pid in self._progress_posts:
                self._progress_posts[pid]["checkpoint"] = step_name
                self._progress_posts[pid]["currentActivity"] = activity_text
                if thread_name:
                    self._progress_posts[pid]["threadId"] = thread_name

    def _mark_waiting_posts_stopped_for_uid(self, uid: str, activity: str) -> None:
        uid_str = str(uid)
        for row in self._progress_posts.values():
            if (
                str(row.get("accountUid") or "") == uid_str
                and row.get("status") in ("Chờ thực thi", "Đang chờ")
            ):
                row["status"] = "Đã dừng"
                row["currentActivity"] = activity
                row["threadId"] = row.get("threadId") or "—"
                row.pop("startTime", None)
                row["elapsedFrozen"] = "0:00"

    def get_account_credentials(self, uid: str) -> Dict[str, str]:
        """Lấy mật khẩu, 2FA, cookie từ cache hoặc từ Module 02 qua adapters."""
        uid_str = str(uid)
        cached = self._account_credentials.get(uid_str)
        if cached and (cached.get("cookie") or cached.get("password")):
            return cached

        try:
            from modules.module_03_acc_farm.adapters import get_account, get_credentials
            acc = get_account(uid_str)
            if acc:
                pwd, two_fa = get_credentials(uid_str)
                creds = {
                    "uid": uid_str,
                    "password": pwd or "",
                    "two_fa": two_fa or "",
                    "cookie": acc.get("cookie") or "",
                    "proxy": acc.get("proxy") or "",
                    "user_id": acc.get("user_id"),
                    "profile_path": acc.get("profile_path"),
                }
                self._account_credentials[uid_str] = creds
                return creds
        except Exception as e:
            logger.debug(f"Không thể đọc credentials qua adapter cho UID {uid_str}: {e}")

        try:
            from core.database.connection import db
            row = db.fetch_one("SELECT uid, password, two_fa, cookie, proxy, profile_path, user_id FROM accounts WHERE uid = %s LIMIT 1", (uid_str,))
            if row:
                creds = {
                    "uid": uid_str,
                    "password": row.get("password") or "",
                    "two_fa": row.get("two_fa") or "",
                    "cookie": row.get("cookie") or "",
                    "proxy": row.get("proxy") or "",
                    "user_id": str(row.get("user_id")) if row.get("user_id") is not None else None,
                    "profile_path": row.get("profile_path"),
                }
                self._account_credentials[uid_str] = creds
                return creds
        except Exception as e:
            logger.debug(f"Không thể đọc credentials từ db accounts cho UID {uid_str}: {e}")

        return {}

    def add_log_listener(self, listener: Callable[[Dict[str, Any]], None]):
        self._log_listeners.append(listener)

    def log(self, thread_name: str, level: str, message: str):
        entry = {
            "id": f"{time.time()}_{uuid.uuid4().hex[:6]}",
            "timestamp": time.strftime("%H:%M:%S"),
            "thread": thread_name,
            "type": level.lower(),
            "message": message
        }
        with self._lock:
            self._logs.append(entry)
            if len(self._logs) > 500:
                self._logs.pop(0)

        for listener in self._log_listeners:
            try:
                listener(entry)
            except Exception:
                pass
        try:
            print(f"[{entry['timestamp']}] [{thread_name}] [{level.upper()}] {message}")
        except Exception:
            pass

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            # Đủ số bài theo session — chỉ rehydrate khi list trống/thiếu so với metrics
            sid = self._active_session_id or self._ui_session_id
            if sid:
                metric_total = sum(
                    int(self._metrics.get(k) or 0)
                    for k in (
                        "running",
                        "paused",
                        "waiting",
                        "completed",
                        "systemError",
                        "deadAccount",
                        "stopped",
                    )
                )
                if (not self._progress_posts) or (
                    metric_total > 0 and len(self._progress_posts) < metric_total
                ):
                    self._rehydrate_progress_from_db(sid)

            threads_list = []
            # Ưu tiên danh sách theo bài viết — KHÔNG fallback _active_threads (sẽ cắt theo số luồng)
            if self._progress_posts:
                source_rows = [
                    self._progress_posts[pid]
                    for pid in self._progress_order
                    if pid in self._progress_posts
                ]
            else:
                source_rows = []
            pause_secs = self._pause_clock_seconds()
            for t_info in source_rows:
                threads_list.append({
                    **t_info,
                    "elapsedTime": self._row_elapsed_label(t_info, pause_secs),
                })
            all_done = (self._finished_thread_count >= self._total_thread_count) if self._total_thread_count > 0 else False
            is_finished = all_done or (
                self._active_session_id is None and bool(self._ui_session_id)
            ) or self._stop_event.is_set()
            # Idle hoàn toàn (đã reset): đừng báo session_finished=true khiến FE kẹt
            if self._active_session_id is None and not self._ui_session_id and not self._progress_posts:
                is_finished = False
            return {
                "session_id": self._active_session_id or self._ui_session_id,
                "post_type": self._post_type or "status",
                "session_accounts": list(self._session_accounts),
                "is_running": (self._active_session_id is not None) and (not self._stop_event.is_set()) and (not all_done),
                "is_paused": not self._pause_event.is_set(),
                "pause_settled": (not self._pause_event.is_set()) and (
                    len(self._parked_threads)
                    >= max(0, int(self._total_thread_count or 0) - int(self._finished_thread_count or 0))
                ),
                "is_stopped": self._stop_event.is_set(),
                "is_waiting_schedule": not self._schedule_event.is_set(),
                "schedule_time": self._scheduled_time_str if self._schedule_enabled else None,
                "session_finished": is_finished,
                "metrics": self._live_metrics(source_rows, is_finished),
                "threads": threads_list,
                "recent_logs": list(self._logs[-50:])
            }

    # Thời gian ước tính cho 1 bài (mở Chrome, đăng nhập, đăng) — chưa tính thời gian nghỉ giữa 2 bài
    ESTIMATED_SECONDS_PER_POST = 120

    def is_busy(self) -> bool:
        """Có phiên đang chạy / đang chờ giờ hẹn (chưa dừng, chưa xong hết luồng)."""
        with self._lock:
            return (
                self._active_session_id is not None
                and not self._stop_event.is_set()
                and self._finished_thread_count < self._total_thread_count
            )

    def is_paused(self) -> bool:
        """Phiên đang bị tạm dừng (nút Tạm dừng hoặc chiến dịch tạm dừng giữa chừng)."""
        return not self._pause_event.is_set()

    def active_session_id(self) -> Optional[str]:
        with self._lock:
            return self._active_session_id

    def estimate_remaining_seconds(self) -> Optional[int]:
        """Ước tính số giây còn lại của phiên đang chạy (bài chờ + đang chạy, chia theo số luồng)."""
        with self._lock:
            sid = self._active_session_id
            threads = max(1, self._total_thread_count)
            running = int(self._metrics.get("running") or 0)
            lo, hi = self._delay_range
        if not sid:
            return None
        try:
            pending = int(post_repository.count_pending_posts(sid))
        except Exception:
            return None
        remaining = pending + min(running, threads)
        if remaining <= 0:
            return 0
        rounds = -(-remaining // threads)
        per_post = self.ESTIMATED_SECONDS_PER_POST + (min(lo, hi) + max(lo, hi)) / 2
        return int(rounds * per_post)

    def start_session(
        self,
        post_type: str,
        accounts: List[Dict[str, Any]],
        thread_count: int = 1,
        min_delay: int = 600,
        max_delay: int = 900
    ) -> str:
        """Bắt đầu một phiên đăng bài mới (tạo session + khởi chạy threads)."""
        with self._lock:
            if self._active_session_id and not self._stop_event.is_set():
                raise RuntimeError("Đang có một phiên đăng bài khác đang chạy. Hãy dừng trước khi bắt đầu mới.")

            session_id = post_repository.create_post_session(post_type)
            self._active_session_id = session_id
            self._ui_session_id = session_id
            self._post_type = post_type
            self._session_accounts = [str(a.get("uid", "")) for a in (accounts or []) if a.get("uid")]
            self._pause_event.set()
            self._stop_event.clear()
            self._active_threads.clear()
            self._progress_posts.clear()
            self._progress_order.clear()
            self._finished_thread_count = 0
            self._total_thread_count = max(1, thread_count)
            self._metrics = {
                "running": 0,
                "paused": 0,
                "waiting": len(accounts),
                "completed": 0,
                "systemError": 0,
                "deadAccount": 0,
                "stopped": 0,
            }
            self._pause_clock_reset()
            self._logs.clear()

        self.log("System", "info", f"Khởi chạy phiên đăng {post_type.upper()} ({session_id}) với {len(accounts)} tài khoản.")

        # Khởi chạy Executor
        self._executor = ThreadPoolExecutor(max_workers=self._total_thread_count, thread_name_prefix="PostWorker")
        for i in range(self._total_thread_count):
            self._executor.submit(self._worker_loop, session_id, f"Thread-{str(i+1).zfill(2)}", post_type, min_delay, max_delay)

        return session_id

    def start_session_with_existing(
        self,
        session_id: str,
        post_type: str,
        account_count: int,
        thread_count: int = 1,
        min_delay: int = 600,
        max_delay: int = 900,
        accounts: Optional[List[Dict[str, Any]]] = None,
        schedule_enabled: bool = False,
        schedule_time: Optional[str] = None
    ) -> str:
        """
        Kích hoạt runner threads cho một session_id đã có sẵn trong DB.
        Điều kiện tiên quyết: Toàn bộ bài viết PENDING đã được commit vào bảng posts.
        Nếu schedule_enabled = True và schedule_time hợp lệ (HH:mm),
        các luồng sẽ chuyển sang trạng thái "Chờ thực thi" và tự động đếm ngược đến giờ hẹn.
        """
        import datetime

        target_dt = None
        delay_seconds = 0
        is_scheduled = bool(schedule_enabled and schedule_time)

        if is_scheduled:
            try:
                now = datetime.datetime.now()
                parts = str(schedule_time).strip().split(":")
                sched_h = int(parts[0])
                sched_m = int(parts[1])
                target = now.replace(hour=sched_h, minute=sched_m, second=0, microsecond=0)
                diff = int((target - now).total_seconds())
                if diff <= 0:
                    # BR-M03-PUB-01: Giờ hẹn đã ở quá khứ -> Không tự động chuyển sang ngày mai làm treo session!
                    # Ghi log cảnh báo và kích nổ đăng ngay lập tức.
                    self.log("System", "warn", f"[CẢNH BÁO] Khung giờ hẹn {schedule_time} đã qua so với thời gian hiện tại ({now.strftime('%H:%M:%S')}) -> Tự động chuyển sang kích nổ đăng ngay!")
                    is_scheduled = False
                    delay_seconds = 0
                else:
                    delay_seconds = diff
                    target_dt = target
                    self.log("System", "info", f"Đã lên lịch thành công: Đang chờ đến {schedule_time} (còn {delay_seconds} giây) để kích nổ...")
            except Exception as e:
                logger.warning(f"Lỗi tính khung giờ hẹn {schedule_time}: {e}")

        with self._lock:
            # Kiểm tra xem có thread nào thực sự đang chạy không
            has_running_threads = any(
                t.get("status") in ("Đang chạy", "Đang chờ")
                for t in self._active_threads.values()
            )
            if self._active_session_id and has_running_threads and not self._stop_event.is_set():
                raise RuntimeError("Đang có một phiên đăng bài khác đang chạy. Hãy dừng trước khi bắt đầu mới.")

            self._active_session_id = session_id
            self._ui_session_id = session_id
            self._post_type = post_type
            self._session_accounts = [str(a.get("uid", "")) for a in (accounts or []) if a.get("uid")]
            self._pause_event.set()
            self._stop_event.clear()
            self._active_threads.clear()
            self._progress_posts.clear()
            self._progress_order.clear()
            self._finished_thread_count = 0
            self._total_thread_count = max(1, thread_count)
            self._delay_range = (int(min_delay or 0), int(max_delay or 0))
            self._schedule_enabled = is_scheduled and (delay_seconds > 0)
            self._scheduled_time_str = schedule_time if self._schedule_enabled else None

            if self._schedule_enabled:
                self._schedule_event.clear()
                self._metrics = {
                    "running": 0,
                    "paused": 0,
                    "waiting": account_count,
                    "completed": 0,
                    "systemError": 0,
                    "deadAccount": 0,
                    "stopped": 0,
                }
            else:
                self._schedule_event.set()
                self._metrics = {
                    "running": self._total_thread_count,
                    "paused": 0,
                    "waiting": max(0, account_count - self._total_thread_count),
                    "completed": 0,
                    "systemError": 0,
                    "deadAccount": 0,
                    "stopped": 0,
                }
            self._pause_clock_reset()
            self._logs.clear()

            # Cache thông tin credentials từ danh sách accounts nếu có
            if accounts:
                for acc in accounts:
                    u = str(acc.get("uid", "")).strip()
                    if u:
                        self._account_credentials[u] = {
                            "uid": u,
                            "password": acc.get("password", "") or "",
                            "two_fa": acc.get("twoFactorSecret", "") or acc.get("two_fa", "") or "",
                            "cookie": acc.get("cookie", "") or "",
                            "proxy": acc.get("proxy", "") or "",
                        }

            # Worker slots nội bộ (số luồng)
            for i in range(self._total_thread_count):
                t_name = f"Thread-{str(i+1).zfill(2)}"
                if self._schedule_enabled and target_dt:
                    self._active_threads[t_name] = {
                        "id": t_name,
                        "threadId": t_name,
                        "accountUid": "-",
                        "accountName": "Chờ đến giờ hẹn",
                        "status": "Chờ thực thi",
                        "contentPreview": f"Hẹn giờ đăng lúc {schedule_time}",
                        "currentActivity": f"Đang chờ đến khung giờ {schedule_time} để kích nổ...",
                        "startTime": time.time(),
                    }
                else:
                    self._active_threads[t_name] = {
                        "id": t_name,
                        "threadId": t_name,
                        "accountUid": "-",
                        "accountName": "Đang chuẩn bị...",
                        "status": "Đang chạy",
                        "contentPreview": f"Đang chuẩn bị {post_type.upper()}...",
                        "currentActivity": "Đang khởi tạo luồng worker & kết nối Chrome...",
                        "startTime": time.time(),
                    }

            # Danh sách tiến trình UI = 1 dòng / 1 bài viết (không giới hạn theo số luồng)
            if self._schedule_enabled and target_dt:
                self._seed_progress_posts(
                    session_id,
                    initial_status="Chờ thực thi",
                    initial_activity=f"Đang chờ đến khung giờ {schedule_time} để kích nổ...",
                )
            else:
                self._seed_progress_posts(
                    session_id,
                    initial_status="Chờ thực thi",
                    initial_activity="Đang chờ luồng worker nhận bài...",
                )

        if self._schedule_enabled and target_dt:
            self.log("System", "info", f"Đang chờ đến khung giờ {schedule_time} để kích nổ...")
            self.log("System", "info", f"Đã ghi nhận {account_count} bài viết PENDING trong CSDL sẵn sàng xuất bản khi đến giờ hẹn.")

            def _scheduler_loop():
                while not self._stop_event.is_set():
                    while not self._pause_event.is_set():
                        if self._stop_event.is_set():
                            return
                        time.sleep(1)

                    now_curr = datetime.datetime.now()
                    if now_curr >= target_dt:
                        self.log("System", "info", f"Đã đến khung giờ {schedule_time}, Engine kích nổ và bắt đầu mở Chrome Profile đăng bài...")
                        with self._lock:
                            self._metrics["running"] = self._total_thread_count
                            self._metrics["waiting"] = max(0, account_count - self._total_thread_count)
                            for t_info in self._active_threads.values():
                                if t_info.get("status") == "Chờ thực thi":
                                    t_info["status"] = "Đang chạy"
                                    t_info["accountName"] = "Đang chuẩn bị..."
                                    t_info["currentActivity"] = "Bắt đầu khởi tạo luồng worker & kết nối Chrome..."
                            for p_info in self._progress_posts.values():
                                if p_info.get("status") == "Chờ thực thi":
                                    p_info["currentActivity"] = "Đang chờ luồng worker nhận bài..."
                        self._schedule_event.set()
                        break

                    diff_now = int((target_dt - now_curr).total_seconds())
                    hrs = diff_now // 3600
                    mins = (diff_now % 3600) // 60
                    secs = diff_now % 60
                    if hrs > 0:
                        rem_text = f"{hrs}h {mins}m {secs}s"
                    elif mins > 0:
                        rem_text = f"{mins}m {secs}s"
                    else:
                        rem_text = f"{secs}s"

                    with self._lock:
                        wait_msg = f"Đang chờ đến khung giờ {schedule_time} để kích nổ (còn {rem_text})..."
                        for t_info in self._active_threads.values():
                            if t_info.get("status") == "Chờ thực thi":
                                t_info["currentActivity"] = wait_msg
                        for p_info in self._progress_posts.values():
                            if p_info.get("status") == "Chờ thực thi":
                                p_info["currentActivity"] = wait_msg

                    time.sleep(1)

            self._scheduler_thread = threading.Thread(target=_scheduler_loop, daemon=True, name="PostScheduler")
            self._scheduler_thread.start()
        else:
            self.log("System", "info", f"Khởi chạy phiên đăng {post_type.upper()} ({session_id}) với {account_count} tài khoản, {self._total_thread_count} luồng.")
            self.log("System", "info", f"Đã xác nhận {account_count} bài PENDING trong CSDL. Bắt đầu chạy worker threads...")

        # Khởi chạy Executor
        self._executor = ThreadPoolExecutor(max_workers=self._total_thread_count, thread_name_prefix="PostWorker")
        for i in range(self._total_thread_count):
            self._executor.submit(self._worker_loop, session_id, f"Thread-{str(i+1).zfill(2)}", post_type, min_delay, max_delay)

        return session_id

    def _live_metrics(self, rows, is_finished: bool) -> dict:
        """Metrics gửi FE. Khi đang tạm dừng: luồng bị dừng lúc đang nghỉ giữa 2 bài (status chưa là
        "Đang chạy") khiến paused=0 → FE tưởng phiên đã xong và ẩn nút Tạm dừng / Dừng khẩn cấp.
        Đếm lại từ trạng thái từng dòng + số luồng chưa xong."""
        m = dict(self._metrics)
        if is_finished or self._stop_event.is_set() or self._pause_event.is_set():
            return m
        live_paused = sum(1 for r in rows if r.get("status") in ("Tạm dừng", "Đang chạy"))
        unfinished = max(0, int(self._total_thread_count or 0) - int(self._finished_thread_count or 0))
        m["paused"] = max(int(m.get("paused") or 0), live_paused, unfinished)
        m["running"] = 0
        return m

    def pause_session(self):
        """Tạm dừng phiên chạy."""
        self._pause_event.clear()
        with self._lock:
            # Bắt đầu cộng dồn thời gian tạm dừng → cột THỜI GIAN đứng yên
            if self._paused_at is None:
                self._paused_at = time.time()
            self._metrics["paused"] = self._metrics["running"]
            self._metrics["running"] = 0
            for t_info in self._active_threads.values():
                if t_info.get("status") == "Đang chạy":
                    t_info["status"] = "Tạm dừng"
                    t_info["currentActivity"] = "Đã tạm dừng theo yêu cầu"
            for p_info in self._progress_posts.values():
                if p_info.get("status") == "Đang chạy":
                    p_info["status"] = "Tạm dừng"
                    p_info["currentActivity"] = "Đã tạm dừng theo yêu cầu"
        if self._active_session_id:
            post_repository.update_post_session(self._active_session_id, "PAUSED")
        self.log("System", "warn", "Tiến trình tạm ngưng bởi người dùng")

    def resume_session(self):
        """Tiếp tục phiên chạy sau khi tạm dừng."""
        self._pause_event.set()
        with self._lock:
            if self._paused_at is not None:
                self._paused_seconds += max(0.0, time.time() - self._paused_at)
                self._paused_at = None
            self._metrics["running"] = self._metrics["paused"]
            self._metrics["paused"] = 0
            for t_info in self._active_threads.values():
                if t_info.get("status") == "Tạm dừng":
                    t_info["status"] = "Đang chạy"
                    t_info["currentActivity"] = "Tiếp tục chạy..."
            for p_info in self._progress_posts.values():
                if p_info.get("status") == "Tạm dừng":
                    p_info["status"] = "Đang chạy"
                    p_info["currentActivity"] = "Tiếp tục chạy..."
        if self._active_session_id:
            post_repository.update_post_session(self._active_session_id, "RUNNING")
        self.log("System", "info", "Tiếp tục chạy nối tiếp...")

    def stop_session(self):
        """Dừng khẩn cấp toàn bộ luồng và dọn dẹp trình duyệt."""
        self._stop_event.set()
        self._pause_event.set() # Tháo pause để worker thoát vòng lặp
        self._schedule_event.set() # Tháo schedule để worker thoát vòng lặp nếu đang chờ hẹn
        if self._active_session_id:
            post_repository.update_post_session(self._active_session_id, "STOPPED", finished=True)
            post_repository.stop_all_session_posts(self._active_session_id)

        with self._lock:
            # Chốt đồng hồ pause nếu đang tạm dừng
            if self._paused_at is not None:
                self._paused_seconds += max(0.0, time.time() - self._paused_at)
                self._paused_at = None
            self._metrics["stopped"] += self._metrics["running"] + self._metrics["waiting"]
            self._metrics["running"] = 0
            self._metrics["waiting"] = 0
            self._metrics["paused"] = 0
            for t_info in self._active_threads.values():
                t_info["status"] = "Đã dừng"
                t_info["currentActivity"] = "Đã dừng theo yêu cầu"
            for p_info in self._progress_posts.values():
                if p_info.get("status") in (
                    "Đang chạy",
                    "Tạm dừng",
                    "Chờ thực thi",
                    "Đang chờ",
                ):
                    if p_info.get("status") in ("Chờ thực thi", "Đang chờ") or not p_info.get("startTime"):
                        p_info["elapsedFrozen"] = "0:00"
                    p_info["status"] = "Đã dừng"
                    p_info["currentActivity"] = "Đã dừng theo yêu cầu"
                    self._freeze_row_clock(p_info)

        self.log("System", "warn", "Đã nhận lệnh DỪNG KHẨN CẤP: Đang đóng toàn bộ Chrome profiles...")

        # Đóng toàn bộ drivers
        for t_name, driver in list(self._active_drivers.items()):
            try:
                from modules.module_03_acc_farm.browser.manager import safe_close_driver
                safe_close_driver(driver)
            except Exception:
                try:
                    driver.quit()
                except Exception:
                    pass
        self._active_drivers.clear()

        # Đánh dấu toàn bộ các bài PENDING/RUNNING trong session sang STOPPED
        if self._active_session_id:
            try:
                post_repository.stop_all_session_posts(self._active_session_id)
            except Exception as e:
                logger.error(f"Lỗi khi đánh dấu bài viết sang STOPPED: {e}")

    def reset_session(self):
        """Reset phiên đăng bài về trạng thái ban đầu để người dùng soạn bài mới."""
        with self._lock:
            self._active_session_id = None
            self._ui_session_id = None
            self._session_accounts = []
            self._active_threads.clear()
            self._progress_posts.clear()
            self._progress_order.clear()
            self._finished_thread_count = 0
            self._total_thread_count = 1
            self._parked_threads.clear()
            self._stop_event.clear()
            self._pause_event.set()
            self._schedule_event.set()
            self._schedule_enabled = False
            self._scheduled_time_str = None
            self._metrics = {
                "running": 0,
                "paused": 0,
                "waiting": 0,
                "completed": 0,
                "systemError": 0,
                "deadAccount": 0,
                "stopped": 0,
            }
            self._pause_clock_reset()
            self._logs.clear()

    def _check_all_threads_finished(self, session_id: str):
        """Kiểm tra và đóng session khi toàn bộ threads đã kết thúc."""
        with self._lock:
            self._finished_thread_count += 1
            all_done = self._finished_thread_count >= getattr(self, '_total_thread_count', 1)
            if all_done:
                for t_name, t_info in self._active_threads.items():
                    if t_info.get("status") in ("Đang chạy", "Đang chờ"):
                        t_info["status"] = "Hoàn thành"
                        t_info["currentActivity"] = "Phiên đăng bài đã hoàn tất."
                self._metrics["running"] = 0
                self._metrics["waiting"] = 0
                self._active_session_id = None

        if all_done:
            self.log("System", "info", "═══ TẤT CẢ CÁC LUỒNG ĐÃ HOÀN TẤT. PHIÊN KẾT THÚC. ═══")
            try:
                post_repository.update_post_session(session_id, "DONE", finished=True)
            except Exception as e:
                logger.error(f"Lỗi khi cập nhật post_session hoàn tất: {e}")

    def _worker_loop(self, session_id: str, thread_name: str, post_type: str, min_delay: int, max_delay: int):
        """Vòng lặp lấy bài từ hàng đợi posts và thực thi.

        Reels/Story: giữ 1 Chrome / account — đăng hết clip của nick rồi mới đóng.
        """
        driver = None
        held_uid = None
        held_owner = None
        # Khoá profile dùng chung mọi module (Quét page, Nuôi nick, Đăng nhập...): mở Chrome cho nick khi
        # module khác đang chạy nick đó thì open_browser sẽ ĐÓNG Chrome của module kia → giữ khoá suốt lúc dùng.
        held_lock = None

        def _release_profile_lock():
            nonlocal held_lock
            if held_lock is not None:
                try:
                    held_lock.release()
                except RuntimeError:
                    pass
                held_lock = None

        def _acquire_profile_lock(uid_: str, owner_: Any, on_progress_) -> None:
            nonlocal held_lock
            from core.browser import get_profile_lock

            lock = get_profile_lock(uid_, owner=owner_)
            deadline = time.time() + PROFILE_BUSY_WAIT_SECONDS
            announced = False
            while not lock.acquire(timeout=2):
                if self._stop_event.is_set():
                    raise RuntimeError("Đã dừng khi đang chờ nick rảnh.")
                if not announced:
                    on_progress_(
                        "Nick đang được dùng ở tác vụ khác (Quét page / Nuôi nick / Đăng nhập...) — "
                        f"chờ tối đa {PROFILE_BUSY_WAIT_SECONDS // 60} phút..."
                    )
                    announced = True
                if time.time() >= deadline:
                    raise RuntimeError(
                        "Nick đang được dùng ở tác vụ khác (Quét page / Nuôi nick / Đăng nhập...) nên không mở "
                        "Chrome để tránh tắt tác vụ đó. Chạy lại sau khi tác vụ kia xong."
                    )
            held_lock = lock

        def _close_held_driver(reason: str = ""):
            nonlocal driver, held_uid, held_owner
            if not driver:
                held_uid = None
                held_owner = None
                _release_profile_lock()
                return
            close_uid = held_uid
            close_owner = held_owner
            try:
                try:
                    driver.get("about:blank")
                    time.sleep(3)
                except Exception:
                    pass
                from modules.module_02_account_manager.context import owner_scope
                from modules.module_03_acc_farm.browser.manager import safe_close_driver
                with owner_scope(close_owner):
                    safe_close_driver(driver, uid=close_uid)
            except Exception:
                try:
                    driver.quit()
                except Exception:
                    pass
            self._active_drivers.pop(thread_name, None)
            if reason:
                self.log(
                    thread_name,
                    "info",
                    f"Đã đóng Chrome Profile UID {close_uid or '?'} ({reason}).",
                )
            driver = None
            held_uid = None
            held_owner = None
            _release_profile_lock()

        try:
            # Chờ đến giờ hẹn (nếu phiên có thiết lập hẹn giờ)
            while not self._schedule_event.is_set():
                if self._stop_event.is_set():
                    return
                time.sleep(1)

            while not self._stop_event.is_set():
                # Kiểm tra cờ Pause
                if not self._pause_event.is_set():
                    with self._lock:
                        self._parked_threads.add(thread_name)
                    try:
                        while not self._pause_event.is_set():
                            if self._stop_event.is_set():
                                return
                            time.sleep(1)
                    finally:
                        with self._lock:
                            self._parked_threads.discard(thread_name)

                # Ưu tiên clip cùng nick đang giữ browser — không đóng Chrome giữa các vid
                post = post_repository.claim_next_pending_post(
                    session_id, prefer_uid=held_uid
                )
                if not post and held_uid:
                    pending_same = post_repository.count_pending_posts(
                        session_id, account_uid=held_uid
                    )
                    if pending_same > 0:
                        # Transient: vẫn còn clip cùng nick → giữ browser, thử lại
                        self.log(
                            thread_name,
                            "info",
                            f"Còn {pending_same} clip PENDING cho UID {held_uid} — giữ Chrome, thử claim lại...",
                        )
                        time.sleep(1)
                        continue
                    # Hết clip của nick đang giữ → đóng 1 lần rồi nhận nick khác
                    _close_held_driver("hết clip của nick hiện tại")
                    post = post_repository.claim_next_pending_post(session_id)

                if not post:
                    pending_cnt = post_repository.count_pending_posts(session_id)
                    if pending_cnt > 0:
                        _close_held_driver("chờ tài khoản khác sẵn sàng")
                        with self._lock:
                            if thread_name in self._active_threads:
                                self._active_threads[thread_name]["status"] = "Đang chờ"
                                self._active_threads[thread_name]["currentActivity"] = (
                                    "Đang chờ tài khoản sẵn sàng để nhận bài tiếp theo..."
                                )
                        time.sleep(3)
                        continue

                    self.log(thread_name, "info", "Hàng đợi bài viết đã hết. Luồng hoàn tất nhiệm vụ.")
                    with self._lock:
                        if thread_name in self._active_threads:
                            self._active_threads[thread_name]["status"] = "Hoàn thành"
                            self._active_threads[thread_name]["currentActivity"] = (
                                "Đã xử lý xong toàn bộ bài viết được giao."
                            )
                    break

                uid = post["account_uid"]
                name = post.get("account_name", uid)
                content_preview = self._content_preview_from_post(post, post_type)
                content_fields = self._post_content_fields(post, post_type)
                current_post_id = str(post["id"])

                reuse_browser = bool(driver and held_uid == uid)
                if driver and held_uid and held_uid != uid:
                    _close_held_driver(f"đổi nick {held_uid} → {uid}")

                activity = (
                    f"Tái sử dụng Chrome — đăng clip tiếp theo cho {name}..."
                    if reuse_browser
                    else f"Bắt đầu khởi tạo Chrome Profile cho {name}..."
                )
                with self._lock:
                    self._active_threads[thread_name] = {
                        "id": current_post_id,
                        "threadId": thread_name,
                        "accountUid": uid,
                        "accountName": name,
                        "status": "Đang chạy",
                        "contentPreview": content_preview or f"Đang chuẩn bị {post_type.upper()}...",
                        "currentActivity": activity,
                        "startTime": time.time(),
                        **content_fields,
                    }
                    # Cập nhật dòng bài viết (giữ lịch sử các bài đã xong)
                    if current_post_id not in self._progress_posts:
                        self._progress_order.append(current_post_id)
                        self._progress_posts[current_post_id] = {
                            "id": current_post_id,
                            "threadId": thread_name,
                            "accountUid": uid,
                            "accountName": name,
                            "status": "Đang chạy",
                            "contentPreview": content_preview,
                            "currentActivity": activity,
                            "startTime": time.time(),
                            **content_fields,
                        }
                    else:
                        self._update_progress_post(
                            current_post_id,
                            threadId=thread_name,
                            accountUid=uid,
                            accountName=name,
                            status="Đang chạy",
                            contentPreview=content_preview,
                            currentActivity=activity,
                            startTime=time.time(),
                            **content_fields,
                        )
                    self._metrics["running"] = len(
                        [t for t in self._active_threads.values() if t.get("status") == "Đang chạy"]
                    )

                post_logs = []
                init_msg = (
                    f"Đăng clip tiếp theo cho {name} (UID: {uid}) — giữ nguyên Chrome Profile..."
                    if reuse_browser
                    else f"Bắt đầu xử lý bài đăng cho tài khoản {name} (UID: {uid})..."
                )
                self.log(thread_name, "info", init_msg)
                post_logs.append(
                    {
                        "timestamp": time.strftime("%H:%M:%S"),
                        "thread": thread_name,
                        "type": "info",
                        "message": init_msg,
                    }
                )

                def on_progress(msg: str):
                    self.log(thread_name, "info", msg)
                    post_logs.append(
                        {
                            "timestamp": time.strftime("%H:%M:%S"),
                            "thread": thread_name,
                            "type": "info",
                            "message": msg,
                        }
                    )
                    with self._lock:
                        if thread_name in self._active_threads:
                            self._active_threads[thread_name]["currentActivity"] = msg
                        self._update_progress_post(current_post_id, currentActivity=msg)

                close_browser_after = False
                same_uid_continue = False
                owner = held_owner
                try:
                    # Validate media trước khi mở / reuse Chrome
                    if post_type == "story":
                        m_path = post.get("media_path")
                        if not m_path or not os.path.isfile(m_path):
                            raise FileNotFoundError(f"File media Story không tồn tại: {m_path}")
                        m_ext = os.path.splitext(m_path)[1].lower()
                        if m_ext not in {".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov"}:
                            raise ValueError(
                                f"Chế độ Story chỉ hỗ trợ video (.mp4, .mov) hoặc ảnh (.jpg, .png, .webp). "
                                f"File '{os.path.basename(m_path)}' không đúng định dạng."
                            )
                    elif post_type == "reels":
                        m_path = post.get("media_path")
                        if not m_path or not os.path.isfile(m_path):
                            raise FileNotFoundError(f"File video Reels không tồn tại: {m_path}")
                        m_ext = os.path.splitext(m_path)[1].lower()
                        if m_ext not in {".mp4", ".mov"}:
                            raise ValueError(
                                f"Chế độ Reels chỉ hỗ trợ video (.mp4, .mov). "
                                f"File '{os.path.basename(m_path)}' không đúng định dạng video."
                            )

                    creds = self.get_account_credentials(uid)
                    proxy = creds.get("proxy") or None
                    owner = creds.get("user_id")

                    # Không importlib.reload(post_flow) trong worker — race khi ≥2 luồng.
                    import modules.module_03_acc_farm.post_flow as _post_flow_mod

                    if not reuse_browser:
                        _release_profile_lock()
                        _acquire_profile_lock(uid, owner, on_progress)
                        # Thread-01 → slot 0, Thread-02 → slot 1: lệch giờ + tách màn (đôi màn không focus war)
                        try:
                            window_slot = max(0, int(str(thread_name).split("-")[-1]) - 1)
                        except Exception:
                            window_slot = 0
                        if window_slot > 0:
                            stagger = 4.0 + window_slot * 2.0
                            on_progress(
                                f"Đợi lệch {stagger:.0f}s trước khi mở Chrome "
                                f"(slot={window_slot}, tránh 2 luồng đụng audience cùng lúc)..."
                            )
                            time.sleep(stagger)

                        on_progress("Đang mở Chrome Profile (hiển thị trực tiếp)...")
                        from modules.module_02_account_manager.context import owner_scope

                        with owner_scope(owner):
                            try:
                                from modules.module_03_acc_farm.browser.manager import (
                                    create_driver as farm_create_driver,
                                )

                                driver = farm_create_driver(
                                    uid,
                                    headless=False,
                                    proxy=proxy,
                                    scope="post",
                                    window_slot=window_slot,
                                )
                            except Exception as b_err:
                                self.log(
                                    thread_name,
                                    "warn",
                                    f"Browser Manager ({b_err}) fallback sang Chrome trực tiếp...",
                                )
                                from selenium import webdriver
                                from modules.module_02_account_manager.automation.browser_manager import (
                                    get_profile_path,
                                )

                                opts = webdriver.ChromeOptions()
                                profile_dir = creds.get("profile_path") or get_profile_path(uid)
                                opts.add_argument(f"--user-data-dir={profile_dir}")
                                opts.add_argument("--disable-blink-features=AutomationControlled")
                                opts.add_argument("--disable-infobars")
                                opts.add_argument("--no-first-run")
                                driver = webdriver.Chrome(options=opts)
                                try:
                                    from core.browser.driver import place_chrome_window_for_slot
                                    place_chrome_window_for_slot(driver, slot=window_slot)
                                except Exception:
                                    pass

                        held_uid = uid
                        held_owner = owner
                        self._active_drivers[thread_name] = driver
                        try:
                            from core.browser.driver import bring_chrome_to_front, place_chrome_window_for_slot

                            place_chrome_window_for_slot(driver, slot=window_slot)
                            bring_chrome_to_front(driver)  # CDP-only, không cướp OS focus
                        except Exception:
                            pass

                        on_progress("Kiểm tra phiên đăng nhập Facebook từ Chrome Profile...")
                        session_ok = False
                        dead_reason = ""
                        try:
                            session_ok = bool(
                                _post_flow_mod.ensure_facebook_session(
                                    driver=driver,
                                    uid=uid,
                                    password=creds.get("password", ""),
                                    two_fa_secret=creds.get("two_fa", ""),
                                    cookie_str=creds.get("cookie", ""),
                                    account_name=name,
                                    log_cb=on_progress,
                                )
                            )
                        except _post_flow_mod.PostAccountDead as _dead:
                            dead_reason = str(_dead)
                        if not session_ok:
                            if dead_reason and any(h in dead_reason.lower() for h in _REAL_DEAD_HINTS):
                                raise PostAccountDead(f"Tài khoản bị khóa/checkpoint: {dead_reason}")
                            # Mất cookie / bị đăng xuất → đăng nhập lại bằng luồng của Quản lý tài khoản
                            # (cookie → UID + mật khẩu + 2FA) ngay trên Chrome đang mở rồi đăng tiếp.
                            on_progress(
                                "Mất phiên đăng nhập"
                                + (f" ({dead_reason})" if dead_reason else "")
                                + " — đang đăng nhập lại (cookie → mật khẩu + 2FA)..."
                            )
                            fresh = self.get_account_credentials(uid)
                            from modules.module_02_account_manager.automation.login_flow import (
                                ensure_logged_in as _m2_ensure_logged_in,
                            )
                            try:
                                relog = _m2_ensure_logged_in(
                                    driver,
                                    uid,
                                    password=fresh.get("password", ""),
                                    two_fa=fresh.get("two_fa") or None,
                                    cookie=fresh.get("cookie") or None,
                                ) or {}
                            except Exception as _rl_err:
                                relog = {"success": False, "error": str(_rl_err)}
                            if relog.get("success"):
                                # Cookie mới đã được Module 2 ghi vào DB → bỏ cache cũ
                                self._account_credentials.pop(str(uid), None)
                                on_progress("Đăng nhập lại thành công — tiếp tục đăng bài...")
                            elif relog.get("checkpoint"):
                                raise PostAccountDead(
                                    f"Tài khoản dính checkpoint khi đăng nhập lại: {relog.get('error') or ''}".strip()
                                )
                            else:
                                raise PostLoginFailed(
                                    "Lỗi đăng nhập: mất phiên đăng nhập và đăng nhập lại không thành công"
                                    + (f" — {relog.get('error')}" if relog.get("error") else "")
                                    + ". Kiểm tra mật khẩu / 2FA ở Quản lý tài khoản."
                                )
                        on_progress("Phiên đăng nhập hợp lệ — bắt đầu đăng bài...")
                    else:
                        on_progress(
                            f"Giữ Chrome Profile UID {uid} — đăng clip tiếp theo không mở browser mới..."
                        )

                    def check_pause(step_log_cb=None):
                        """Đóng băng ngay lập tức các thao tác tự động nếu người dùng nhấn Tạm dừng."""
                        if not self._pause_event.is_set():
                            with self._lock:
                                cp = None
                                if thread_name in self._active_threads:
                                    cp = self._active_threads[thread_name].get("checkpoint")
                                if not cp and current_post_id in self._progress_posts:
                                    cp = self._progress_posts[current_post_id].get("checkpoint")
                            pause_msg = (
                                f"Tiến trình tạm ngưng bởi người dùng"
                                + (f" tại checkpoint: {cp}" if cp else "")
                            )
                            if step_log_cb:
                                step_log_cb(pause_msg)
                            self.log(thread_name, "warn", pause_msg)
                            with self._lock:
                                if thread_name in self._active_threads:
                                    self._active_threads[thread_name]["status"] = "Tạm dừng"
                                    self._active_threads[thread_name]["currentActivity"] = pause_msg
                                self._update_progress_post(
                                    current_post_id,
                                    status="Tạm dừng",
                                    currentActivity=pause_msg,
                                )
                            with self._lock:
                                self._parked_threads.add(thread_name)
                            try:
                                while not self._pause_event.is_set():
                                    if self._stop_event.is_set():
                                        return
                                    time.sleep(0.5)
                            finally:
                                with self._lock:
                                    self._parked_threads.discard(thread_name)
                            with self._lock:
                                cp = None
                                if thread_name in self._active_threads:
                                    cp = self._active_threads[thread_name].get("checkpoint")
                                if not cp and current_post_id in self._progress_posts:
                                    cp = self._progress_posts[current_post_id].get("checkpoint")
                            resume_msg = (
                                f"Tiếp tục từ checkpoint: {cp} (post {current_post_id})"
                                if cp
                                else "Tiếp tục chạy nối tiếp..."
                            )
                            if step_log_cb:
                                step_log_cb(resume_msg)
                            self.log(thread_name, "info", resume_msg)
                            with self._lock:
                                if thread_name in self._active_threads:
                                    self._active_threads[thread_name]["status"] = "Đang chạy"
                                    self._active_threads[thread_name]["currentActivity"] = resume_msg
                                self._update_progress_post(
                                    current_post_id,
                                    status="Đang chạy",
                                    currentActivity=resume_msg,
                                )

                    def on_checkpoint(step: str, activity: Optional[str] = None):
                        self._set_checkpoint(
                            thread_name,
                            current_post_id,
                            step,
                            activity=activity,
                        )

                    is_permalink = True
                    if post_type == "status":
                        status_content = (post.get("content") or "").strip()
                        if not status_content:
                            raise ValueError(
                                "Nội dung bài Status trống — bỏ qua đăng để tránh bài chỉ còn ảnh."
                            )
                        status_result = _post_flow_mod.publish_status_post(
                            driver,
                            status_content,
                            post.get("image_path"),
                            on_progress,
                            check_pause=check_pause,
                            uid=uid,
                            image_paths=post.get("image_paths"),
                            on_checkpoint=on_checkpoint,
                        )
                        res_url, is_permalink = self._coerce_publish_url(status_result)
                    elif post_type == "reels":
                        res_url = _post_flow_mod.publish_reels_post(
                            driver,
                            post["media_path"],
                            post.get("content", ""),
                            on_progress,
                            check_pause=check_pause,
                            uid=uid,
                            on_checkpoint=on_checkpoint,
                        )
                        res_url, is_permalink = self._coerce_publish_url(res_url)
                        if res_url and _post_flow_mod._reel_id_from_url(res_url):
                            is_permalink = True
                        else:
                            res_url = None
                            is_permalink = False
                    elif post_type == "story":
                        res_url = _post_flow_mod.publish_story_post(
                            driver,
                            post["media_path"],
                            post.get("content"),
                            on_progress,
                            check_pause=check_pause,
                            uid=uid,
                            on_checkpoint=on_checkpoint,
                        )
                        res_url, is_permalink = self._coerce_publish_url(res_url)
                        if res_url:
                            is_permalink = True
                    else:
                        res_url = None

                    if not res_url and uid and post_type != "reels":
                        if post_type == "story":
                            res_url = f"https://www.facebook.com/stories/{uid}"
                            is_permalink = False
                        else:
                            res_url = (
                                f"https://www.facebook.com/profile.php?id={uid}"
                                if str(uid).isdigit()
                                else f"https://www.facebook.com/{uid}"
                            )
                            is_permalink = False

                    # Activity ngắn — URL tách field postUrl để FE hiện nút "Xem bài viết"
                    if post_type == "status" and res_url and not is_permalink:
                        success_msg = "XUẤT BẢN THÀNH CÔNG STATUS! (chưa lấy được permalink)"
                        log_link_msg = f"Chưa lấy được permalink — link trang cá nhân: {res_url}"
                    elif post_type == "reels" and not res_url:
                        success_msg = "XUẤT BẢN THÀNH CÔNG REELS!"
                        log_link_msg = "Chưa lấy được link /reel/{id} — không gắn nút Xem reels."
                    else:
                        success_msg = f"XUẤT BẢN THÀNH CÔNG {post_type.upper()}!"
                        log_link_msg = f"Link bài: {res_url or 'N/A'}"
                    post_logs.append(
                        {
                            "timestamp": time.strftime("%H:%M:%S"),
                            "thread": thread_name,
                            "type": "success",
                            "message": f"{success_msg} {log_link_msg}",
                        }
                    )
                    try:
                        post_repository.finish_post(
                            post["id"], uid, "PUBLISHED", url=res_url, logs=post_logs
                        )
                    except Exception as db_err:
                        self.log(
                            thread_name,
                            "error",
                            f"Không ghi được trạng thái bài ID {post['id']} vào DB: {db_err}",
                        )
                    try:
                        from modules.module_02_account_manager.database.connection import SessionLocal
                        from modules.module_02_account_manager.database.repository import (
                            AccountRepository,
                        )
                        from modules.module_02_account_manager.context import owner_scope

                        with SessionLocal() as db_session:
                            with owner_scope(owner):
                                AccountRepository.update_profile_statuses(
                                    db_session, {uid: "live"}, owner_username=owner
                                )
                    except Exception:
                        pass
                    with self._lock:
                        self._metrics["completed"] += 1
                        if thread_name in self._active_threads:
                            self._active_threads[thread_name]["status"] = "Hoàn thành"
                            self._active_threads[thread_name]["currentActivity"] = success_msg
                            if res_url:
                                self._active_threads[thread_name]["postUrl"] = res_url
                                self._active_threads[thread_name]["isPermalink"] = is_permalink
                        self._update_progress_post(
                            current_post_id,
                            status="Hoàn thành",
                            currentActivity=success_msg,
                            threadId=thread_name,
                            postUrl=res_url,
                            isPermalink=is_permalink,
                        )
                        self._metrics["running"] = len(
                            [
                                t
                                for t in self._active_threads.values()
                                if t.get("status") == "Đang chạy"
                            ]
                        )
                    self.log(
                        thread_name,
                        "info",
                        f"XUẤT BẢN THÀNH CÔNG {post_type.upper()} cho UID {uid}. {log_link_msg}",
                    )
                    self.log(
                        thread_name,
                        "info",
                        f"Đã cập nhật trạng thái bài viết ID {post['id']} sang SUCCESS trong CSDL.",
                    )
                    # Reels + Story: còn clip cùng nick → giữ Chrome, đăng tiếp
                    remaining_same = post_repository.count_pending_posts(
                        session_id, account_uid=uid
                    )
                    same_uid_continue = remaining_same > 0
                    clip_label = "Story" if post_type == "story" else "video"
                    if same_uid_continue:
                        self.log(
                            thread_name,
                            "info",
                            f"Còn {remaining_same} {clip_label} cho UID {uid} — giữ Chrome, đăng tiếp (không đóng browser)...",
                        )
                    else:
                        self.log(
                            thread_name,
                            "info",
                            f"Đã hết {clip_label} trong hàng đợi của UID {uid}.",
                        )

                except Exception as e:
                    if self._stop_event.is_set():
                        status = "STOPPED"
                        err_msg = "Tiến trình đã dừng theo yêu cầu của người dùng (Dừng khẩn cấp)."
                    else:
                        status, err_msg = classify_error(e)

                    # Mất ChromeDriver / cửa sổ đã đóng → đóng slot để bài sau mở lại profile sạch
                    err_low = f"{type(e).__name__} {e}".lower()
                    if any(
                        k in err_low
                        for k in (
                            "maxretryerror",
                            "newconnectionerror",
                            "winerror 10061",
                            "connection refused",
                            "httpconnectionpool",
                            "invalid session id",
                            "chrome not reachable",
                            "remotedisconnected",
                            "no such window",
                            "target window already closed",
                            "web view not found",
                            "nosuchwindowexception",
                        )
                    ):
                        try:
                            _close_held_driver("mất kết nối / cửa sổ Chrome đã đóng")
                        except Exception:
                            driver = None
                            held_uid = None
                            held_owner = None
                            self._active_drivers.pop(thread_name, None)
                            _release_profile_lock()

                    post_logs.append(
                        {
                            "timestamp": time.strftime("%H:%M:%S"),
                            "thread": thread_name,
                            "type": "warn" if status == "STOPPED" else "error",
                            "message": f"[{status}] {err_msg}",
                        }
                    )
                    self.log(
                        thread_name,
                        "warn" if status == "STOPPED" else "error",
                        f"[{status}] {err_msg}",
                    )
                    try:
                        post_repository.finish_post(
                            post["id"], uid, status, message=err_msg, logs=post_logs
                        )
                    except Exception as db_err:
                        self.log(
                            thread_name,
                            "error",
                            f"Không ghi được trạng thái bài ID {post['id']} vào DB: {db_err}",
                        )
                    if status == "DIE":
                        try:
                            from modules.module_02_account_manager.database.connection import (
                                SessionLocal,
                            )
                            from modules.module_02_account_manager.database.repository import (
                                AccountRepository,
                            )
                            from modules.module_02_account_manager.context import owner_scope

                            with SessionLocal() as db_session:
                                with owner_scope(owner):
                                    AccountRepository.update_profile_statuses(
                                        db_session, {uid: "die"}, owner_username=owner
                                    )
                        except Exception as e_status:
                            logger.error(
                                f"Failed to persist dead status for UID {uid}: {e_status}"
                            )
                    ui_status = (
                        "Acc chết"
                        if status == "DIE"
                        else ("Đã dừng" if status == "STOPPED" else "Lỗi hệ thống")
                    )
                    with self._lock:
                        if status == "DIE":
                            self._metrics["deadAccount"] += 1
                        elif status == "STOPPED":
                            self._metrics["stopped"] += 1
                        else:
                            self._metrics["systemError"] += 1
                        if thread_name in self._active_threads:
                            self._active_threads[thread_name]["status"] = ui_status
                            self._active_threads[thread_name]["currentActivity"] = err_msg
                        self._update_progress_post(
                            current_post_id,
                            status=ui_status,
                            currentActivity=err_msg,
                            threadId=thread_name,
                        )
                        if status in ("DIE", "BLOCKED"):
                            self._mark_waiting_posts_stopped_for_uid(
                                uid,
                                "Đã dừng vì acc chết/bị chặn trên cùng tài khoản.",
                            )
                        self._metrics["running"] = len(
                            [
                                t
                                for t in self._active_threads.values()
                                if t.get("status") == "Đang chạy"
                            ]
                        )

                    if status == "DIE":
                        self.log(thread_name, "error", f"ACC CHẾT: {err_msg}")
                    elif status == "BLOCKED":
                        self.log(thread_name, "error", f"BỊ CHẶN ĐĂNG BÀI: {err_msg}")
                    elif status == "STOPPED":
                        self.log(thread_name, "warn", f"TIẾN TRÌNH ĐÃ DỪNG: {err_msg}")
                    else:
                        self.log(
                            thread_name,
                            "error",
                            f"LỖI HỆ THỐNG ({type(e).__name__}): {err_msg}",
                        )
                    self.log(
                        thread_name,
                        "info",
                        f"Đã cập nhật trạng thái bài viết ID {post['id']} sang {status} trong CSDL.",
                    )
                    # Chỉ đóng browser khi DIE/BLOCKED/STOPPED.
                    # Lỗi 1 clip (Reels/Story): giữ Chrome nếu còn PENDING cùng nick.
                    remaining_after_err = post_repository.count_pending_posts(
                        session_id, account_uid=uid
                    )
                    if status in ("DIE", "BLOCKED", "STOPPED"):
                        close_browser_after = True
                        same_uid_continue = False
                    elif remaining_after_err > 0 and driver and held_uid == uid:
                        close_browser_after = False
                        same_uid_continue = True
                        self.log(
                            thread_name,
                            "warn",
                            f"Clip lỗi nhưng còn {remaining_after_err} PENDING cùng UID {uid} — giữ Chrome đăng tiếp...",
                        )
                    else:
                        close_browser_after = True
                        same_uid_continue = False

                if close_browser_after:
                    _close_held_driver("lỗi nặng / dừng / acc chết / hết clip")
                elif (
                    not close_browser_after
                    and not same_uid_continue
                    and driver
                    and held_uid == uid
                ):
                    # Hết clip của nick này sau khi đăng xong → đóng trước khi nghỉ đổi nick
                    _close_held_driver("hết clip sau khi đăng xong")

                # Delay: ngắn giữa 2 clip cùng nick (Reels/Story giữ Chrome); đầy đủ khi đổi nick
                if not self._stop_event.is_set():
                    if same_uid_continue and driver and held_uid == uid:
                        delay = random.randint(2, min(5, max(2, max_delay)))
                        self.log(
                            thread_name,
                            "info",
                            f"Nghỉ {delay}s rồi đăng {post_type} tiếp theo (cùng Chrome UID {uid})...",
                        )
                        time.sleep(delay)
                    else:
                        delay = random.randint(
                            min(min_delay, max_delay), max(min_delay, max_delay)
                        )
                        self.log(
                            thread_name,
                            "info",
                            f"Nghỉ giãn cách {delay}s trước khi chuyển nick tiếp theo...",
                        )
                        time.sleep(min(delay, 5))

            _close_held_driver("hết hàng đợi")

        except Exception as ex:
            self.log(thread_name, "error", f"Worker loop crashed: {type(ex).__name__}: {ex}")
            with self._lock:
                if thread_name in self._active_threads:
                    self._active_threads[thread_name]["status"] = "Lỗi hệ thống"
                    self._active_threads[thread_name]["currentActivity"] = f"Lỗi luồng: {ex}"
        finally:
            _close_held_driver("worker exit")
            with self._lock:
                if thread_name in self._active_threads:
                    if self._active_threads[thread_name]["status"] in ("Đang chạy", "Đang chờ"):
                        if self._stop_event.is_set():
                            self._active_threads[thread_name]["status"] = "Đã dừng"
                            self._active_threads[thread_name]["currentActivity"] = (
                                "Luồng đã dừng theo yêu cầu."
                            )
                        else:
                            self._active_threads[thread_name]["status"] = "Hoàn thành"
                            self._active_threads[thread_name]["currentActivity"] = (
                                "Luồng đã kết thúc xử lý."
                            )
            self._check_all_threads_finished(session_id)

runner = PostRunner()
