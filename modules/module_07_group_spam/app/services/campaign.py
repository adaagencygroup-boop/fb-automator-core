"""In-memory campaign runtime and Selenium group poster for Module 7."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser
import logging
import inspect
import hashlib
import re
from pathlib import Path
import os
import random
import tempfile
import threading
import time
import unicodedata
import uuid
from typing import Any, Callable

from modules.module_02_account_manager.context import owner_scope
from ..core.constants import BLOCK_TAGS, DEFAULT_THREADS, MAX_THREADS, MIN_THREADS, TERMINAL_STATES, LogLevel
from .local_media import download_or_cache_media, upload_local_media
from .comment_routing import comment_routing_settings, comment_target_count, post_timestamp
from ..schemas.request import AccountDTO, GroupDTO
from ..schemas.response import GroupResponse

logger = logging.getLogger(__name__)

GroupItem = GroupDTO | GroupResponse | dict[str, Any]
AccountItem = AccountDTO | dict[str, Any]   


_SPINTAX_RE = re.compile(r"\{([^{}]+)\}")
EXECUTING_STATES = {"QUEUED", "RUNNING", "PAUSED", "STOPPING"}
MAX_CONCURRENT_GROUP_CAMPAIGNS = 3


def _parse_schedule_datetime(value: Any) -> datetime:
    """Parse an ISO schedule string into a timezone-aware datetime."""
    raw = str(value or "").strip()
    if not raw:
        raise ValueError("Thời gian hẹn không hợp lệ")
    normalized = f"{raw[:-1]}+00:00" if raw.endswith("Z") else raw
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError("Thời gian hẹn không hợp lệ") from exc
    if parsed.tzinfo is None:
        local_tz = datetime.now().astimezone().tzinfo or timezone.utc
        parsed = parsed.replace(tzinfo=local_tz)
    return parsed


def _extract_schedule_times(settings: dict[str, Any] | None, *, today_only: bool = False) -> list[datetime]:
    """Validate and sort configured schedule_times from campaign settings."""
    data = settings or {}
    raw_schedule_times = data.get("schedule_times")
    if raw_schedule_times is None:
        raw_schedule_times = [data["schedule_at"]] if data.get("schedule_at") else []
    if not isinstance(raw_schedule_times, list) or len(raw_schedule_times) > 12:
        raise ValueError("Danh sách khung giờ chạy không hợp lệ")
    parsed = sorted(_parse_schedule_datetime(value) for value in raw_schedule_times)
    if len({dt.astimezone(timezone.utc) for dt in parsed}) != len(parsed):
        raise ValueError("Các khung giờ chạy không được trùng nhau")
    if today_only:
        for dt in parsed:
            if dt.date() != datetime.now(dt.tzinfo).date():
                raise ValueError("Chỉ hỗ trợ hẹn giờ chạy trong ngày hôm nay")
    return parsed
_INVISIBLE_CHARS = ("\u200b", "\u200c")
_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".jfif", ".png", ".webp"}


def spin_text(text: str) -> str:
    """Resolve {option1|option2|...} spintax (including nested groups)."""
    if not text or "{" not in text:
        return text
    result = text
    for _ in range(10):
        updated = _SPINTAX_RE.sub(
            lambda m: random.choice(m.group(1).split("|")) if "|" in m.group(1) else m.group(0),
            result,
        )
        if updated == result:
            break
        result = updated
    return result


def _is_protected_token(token: str) -> bool:
    """Return True for URLs, hashtags, mentions, or blanks that zero-width chars should skip."""
    stripped = token.strip()
    if not stripped:
        return True
    lowered = stripped.lower()
    return (
        stripped.startswith("#")
        or stripped.startswith("@")
        or "://" in stripped
        or lowered.startswith("www.")
    )


def add_invisible_anti_duplicate_chars(text: str) -> str:
    """Insert subtle zero-width characters on safe words without altering URLs, hashtags, or line breaks."""
    if not text or not text.strip():
        return text
    lines = text.split("\n")
    candidates: list[tuple[int, int]] = []
    for line_idx, line in enumerate(lines):
        words = line.split(" ")
        for word_idx, word in enumerate(words):
            if not _is_protected_token(word):
                candidates.append((line_idx, word_idx))
    if not candidates:
        return text
    split_lines = [line.split(" ") for line in lines]
    total_words = sum(len(words) for words in split_lines)
    inject_count = min(4, max(1, total_words // 4), len(candidates))
    for line_idx, word_idx in random.sample(candidates, k=inject_count):
        split_lines[line_idx][word_idx] = split_lines[line_idx][word_idx] + random.choice(_INVISIBLE_CHARS)
    return "\n".join(" ".join(words) for words in split_lines)


def transform_media_hash(file_path: str) -> tuple[str, bool]:
    """Apply EXIF orientation, strip metadata, crop 1-3px edges, and preserve alpha."""
    path = Path(file_path)
    if path.suffix.lower() not in _IMAGE_EXTENSIONS or not path.exists():
        return file_path, False
    try:
        from PIL import Image, ImageOps

        with Image.open(path) as img:
            oriented = ImageOps.exif_transpose(img)
            has_alpha = (
                oriented.mode in ("RGBA", "LA")
                or (oriented.mode == "P" and "transparency" in oriented.info)
            )
            width, height = oriented.size
            if width >= 20 and height >= 20:
                left = random.randint(1, 3)
                top = random.randint(1, 3)
                right = width - random.randint(1, 3)
                bottom = height - random.randint(1, 3)
                cropped = oriented.crop((left, top, right, bottom))
            else:
                cropped = oriented.copy()

            if has_alpha and cropped.mode == "P":
                cropped = cropped.convert("RGBA")

            clean = Image.frombytes(cropped.mode, cropped.size, cropped.tobytes())

            use_png = path.suffix.lower() == ".png" or has_alpha
            suffix = ".png" if use_png else ".jpg"
            if not use_png and clean.mode not in ("RGB", "L"):
                clean = clean.convert("RGB")

            fd, temp_path = tempfile.mkstemp(prefix="m7_hash_", suffix=suffix)
            os.close(fd)
            if use_png:
                clean.save(temp_path, format="PNG")
            else:
                clean.save(temp_path, format="JPEG", quality=random.randint(91, 96))
            return temp_path, True
    except Exception as exc:
        logger.warning(f"Không thể biến đổi hash ảnh {file_path}: {exc}")
        return file_path, False


def plan_group_rotations(uids: list[str], groups: list[GroupItem], slot_count: int) -> list[dict[str, list[GroupItem]]]:
    """Shuffle once, split evenly, then rotate the fixed batches by time slot."""
    shuffled = list(groups)
    random.shuffle(shuffled)
    quotient, remainder = divmod(len(shuffled), len(uids))
    batches = []
    start = 0
    for index in range(len(uids)):
        end = start + quotient + (index < remainder)
        batches.append(shuffled[start:end])
        start = end
    return [
        {uid: batches[(index + slot) % len(uids)] for index, uid in enumerate(uids)}
        for slot in range(slot_count)
    ]


_CONTAINER_HTML_TAGS = {"p", "div", "h1", "h2", "h3", "blockquote", "li"}


class _TextExtractor(HTMLParser):
    """Extract plain text from HTML while preserving line breaks and paragraph spacing."""

    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self._open_blocks: list[dict[str, Any]] = []

    def handle_starttag(self, tag: str, attrs):
        tag_name = tag.lower()
        if tag_name in _CONTAINER_HTML_TAGS:
            if self._open_blocks:
                self._open_blocks[-1]["has_child_block"] = True
            if self.parts and not self.parts[-1].endswith("\n"):
                self.parts.append("\n")
            self._open_blocks.append({"tag": tag_name, "has_child_block": False, "pending_br": 0})
        elif tag_name == "br":
            if self._open_blocks:
                self._open_blocks[-1]["pending_br"] += 1
            else:
                self.parts.append("\n")
        elif tag_name == "hr":
            if self.parts and not self.parts[-1].endswith("\n"):
                self.parts.append("\n")
            self.parts.append("\n")

    def handle_data(self, data: str):
        if self._open_blocks and data:
            block = self._open_blocks[-1]
            if block["pending_br"]:
                self.parts.append("\n" * block["pending_br"])
                block["pending_br"] = 0
        self.parts.append(data)

    def handle_endtag(self, tag: str):
        tag_name = tag.lower()
        if tag_name not in _CONTAINER_HTML_TAGS or not self._open_blocks:
            return
        match_idx = None
        for idx in range(len(self._open_blocks) - 1, -1, -1):
            if self._open_blocks[idx]["tag"] == tag_name:
                match_idx = idx
                break
        if match_idx is None:
            return
        while len(self._open_blocks) > match_idx:
            block = self._open_blocks.pop()
            if not block["has_child_block"]:
                if block["pending_br"] > 1:
                    self.parts.append("\n" * (block["pending_br"] - 1))
                self.parts.append("\n")

    def text(self) -> str:
        raw = "".join(self.parts).replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ")
        return raw.strip()


def html_to_facebook_text(value: str) -> str:
    parser = _TextExtractor()
    parser.feed(value or "")
    parser.close()
    return "\n".join(line.rstrip() for line in parser.text().splitlines()).strip()

def _extract_group_field(group: GroupItem, *arg: str) -> str:
    for field in arg:
        if isinstance(group, dict):
            val = group.get(field)
        else:
            val = getattr(group, field, None)
        if val:
            return str(val).strip()
    return ""


def _group_key(group: GroupItem) -> str:
    return _extract_group_field(group, "key", "id", "url")


# xử lí URL nhóm
def _group_url(group: GroupItem) -> str:
    value = _extract_group_field(group, "url", "link", "key", "id")
    if value.startswith("http://") or value.startswith("https://"):
        return value.split("?", 1)[0].rstrip("/")
    if value.startswith("facebook.com/") or value.startswith("www.facebook.com/"):
        return f"https://{value.split('?', 1)[0].rstrip('/')}"
    if value:
        return f"https://www.facebook.com/groups/{value.strip('/')}"
    return ""


def _canonical_post_key(value: str) -> str:
    """Use the parent Facebook post ID rather than tracking/group URL aliases."""
    match = re.search(r"/(?:posts|permalink)/([^/?#]+)", value or "")
    if match:
        return f"post:{match.group(1)}"
    match = re.search(r"[?&](?:story_fbid|multi_permalinks)=([^&#]+)", value or "")
    if match:
        return f"post:{match.group(1)}"
    return str(value or "").rstrip("/")


def _normalize_post_match_text(value: str) -> str:
    """Normalize text for reliable post matching without invisible chars or diacritics."""
    text = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]", "", str(value or ""))
    text = unicodedata.normalize("NFKD", text)
    text = "".join(char for char in text if not unicodedata.category(char).startswith("M"))
    text = re.sub(r"[^\w]+", " ", text, flags=re.UNICODE)
    return " ".join(text.split()).casefold()


_FB_POST_TOKEN_RE = r"(?:\d+|pfbid[0-9a-zA-Z]+)"


def _extract_post_id_from_url(href: str) -> str | None:
    """Extract numeric or pfbid post ID from common Facebook group post URL shapes."""
    value = str(href or "")
    for pattern in (
        rf"/(?:posts|permalink)/({_FB_POST_TOKEN_RE})",
        rf"[?&](?:story_fbid|multi_permalinks)=({_FB_POST_TOKEN_RE})",
        r"set=gm\.(\d+)",
    ):
        match = re.search(pattern, value, flags=re.IGNORECASE)
        if match:
            return match.group(1)
    return None


def _canonical_group_base(group_url: str) -> str:
    base = str(group_url or "").split("?", 1)[0].rstrip("/")
    if not base:
        return ""
    return re.sub(
        r"^https?://(?:(?:www|m|web)\.)?facebook\.com/",
        "https://www.facebook.com/",
        base,
        flags=re.IGNORECASE,
    )


def _canonicalize_group_post_url(href: str, group_url: str) -> str | None:
    """Normalize a Facebook post permalink href into a canonical clean URL."""
    value = str(href or "").strip()
    if not value:
        return None
    group_base = _canonical_group_base(group_url)
    match = re.search(
        rf"/groups/([^/?#]+)/(posts|permalink)/({_FB_POST_TOKEN_RE})",
        value,
        flags=re.IGNORECASE,
    )
    if match:
        return f"https://www.facebook.com/groups/{match.group(1)}/{match.group(2).lower()}/{match.group(3)}/"
    for pattern in (
        rf"[?&]multi_permalinks=({_FB_POST_TOKEN_RE})",
        rf"[?&]story_fbid=({_FB_POST_TOKEN_RE})",
        r"set=gm\.(\d+)",
    ):
        id_match = re.search(pattern, value, flags=re.IGNORECASE)
        if id_match and group_base:
            return f"{group_base}/posts/{id_match.group(1)}/"
    share_match = re.search(
        r"https?://(?:(?:www|m|web)\.)?facebook\.com/share/(p|v)/([^/?#]+)",
        value,
        flags=re.IGNORECASE,
    )
    if share_match:
        return f"https://www.facebook.com/share/{share_match.group(1).lower()}/{share_match.group(2)}/"
    return None


def _friendly_automation_error(error: Exception | str) -> dict[str, str]:
    """Convert verbose Selenium errors into stable messages for logs/history."""
    raw = str(error or "").strip()
    lowered = raw.lower()
    mappings = (
        (
            ("element click intercepted", "not clickable at point", "other element would receive the click"),
            "ELEMENT_CLICK_INTERCEPTED",
            "Popup hoặc lớp phủ Facebook đang che ô thao tác; hệ thống đã thử đóng popup nhưng chưa thể tiếp tục.",
        ),
        (
            ("không tìm thấy ô bình luận", "không tìm thấy khung nhập bình luận"),
            "COMMENT_BOX_NOT_FOUND",
            "Không tìm thấy ô bình luận của bài viết đầu tiên; bài viết có thể đã tắt hoặc giới hạn bình luận.",
        ),
        (
            ("stale element reference",),
            "STALE_ELEMENT",
            "Giao diện Facebook vừa thay đổi trong lúc thao tác; vui lòng chạy lại nhóm này.",
        ),
        (
            ("invalid session id", "session deleted", "disconnected"),
            "BROWSER_SESSION_LOST",
            "Phiên Chrome đã mất kết nối trong lúc thực hiện tác vụ.",
        ),
    )
    for needles, code, message in mappings:
        if any(needle in lowered for needle in needles):
            return {"message": message, "error_code": code, "error_detail": message}

    if "checkpoint" in lowered or "xác minh danh tính" in lowered:
        concise_cp = raw.split("Stacktrace:", 1)[0].strip()
        concise_cp = " ".join(concise_cp.split())
        fallback_msg = (
            "Tài khoản Facebook đang bị yêu cầu xác minh danh tính / bảo mật. "
            "Vui lòng đăng nhập trình duyệt để xác minh thủ công trước khi chạy lại."
        )
        return {
            "message": concise_cp or fallback_msg,
            "error_code": "CHECKPOINT",
            "error_detail": concise_cp or fallback_msg,
        }

    # Selenium thường nối hàng trăm dòng Stacktrace vào message. Chỉ giữ phần
    # mô tả đầu tiên để lịch sử tác vụ không bị vỡ giao diện.
    concise = raw.split("Stacktrace:", 1)[0].strip()
    concise = concise.removeprefix("Message:").strip()
    concise = " ".join(concise.split())
    if len(concise) > 500:
        concise = f"{concise[:497]}..."
    concise = concise or "Không thể hoàn thành thao tác Facebook"
    return {"message": concise, "error_code": "AUTOMATION_ERROR", "error_detail": concise}


def _account_unavailable(error: Exception | str) -> bool:
    info = _friendly_automation_error(error)
    if info["error_code"] in {"CHECKPOINT", "BROWSER_SESSION_LOST"}:
        return True
    lowered = str(error).lower()
    return any(marker in lowered for marker in (
        "đăng xuất", "not logged in", "login required", "chrome not reachable",
        "invalidsessionid", "nosuchwindow", "session not created",
        "profile đang được một tác vụ khác sử dụng",
    ))


_SENSITIVE_CONFIG_KEYS = {
    "api_key",
    "access_token",
    "token",
    "cookie", 
    "password",
    "pass_mail",
    "two_fa",
    "two_factor_secret",
}


def _safe_config(value: Any) -> Any:
    """Copy campaign configuration without authentication secrets."""
    if isinstance(value, dict):
        return {
            str(key): _safe_config(item)
            for key, item in value.items()
            if str(key).lower() not in _SENSITIVE_CONFIG_KEYS
        }
    if isinstance(value, list):
        return [_safe_config(item) for item in value]
    if isinstance(value, tuple):
        return [_safe_config(item) for item in value]
    return value


@dataclass
class CampaignJob:
    id: str
    owner: str | None
    payload: dict[str, Any]
    status: str = "QUEUED"
    message: str = "Đang chờ khởi tạo chiến dịch"
    total: int = 0
    completed: int = 0
    total_steps: int = 0
    completed_steps: int = 0
    success: int = 0
    failed: int = 0
    skipped: int = 0
    pending_actions: int = 0
    joined: int = 0
    already_member: int = 0
    pending_approval: int = 0
    started_at: str | None = None
    finished_at: str | None = None
    next_run_at: str | None = None
    logs: list[dict[str, str]] = field(default_factory=list)
    results: list[dict[str, Any]] = field(default_factory=list)
    commented_posts: dict[str, set[str]] = field(default_factory=dict, repr=False)
    claimed_posts: set[str] = field(default_factory=set, repr=False)
    circuit_broken_accounts: set[str] = field(default_factory=set, repr=False)
    paused_at: float | None = field(default=None, repr=False)
    paused_seconds: float = field(default=0.0, repr=False)
    campaign_id: str | None = None
    run_number: int = 1
    cancel: threading.Event = field(default_factory=threading.Event, repr=False)
    resume_event: threading.Event = field(default_factory=threading.Event, repr=False)
    lock: threading.RLock = field(default_factory=threading.RLock, repr=False)

    def __post_init__(self):
        self.resume_event.set()

    def active_paused_seconds(self) -> float:
        """Return total paused duration in monotonic seconds, including any active pause."""
        with self.lock:
            extra = max(0.0, time.monotonic() - self.paused_at) if self.paused_at is not None else 0.0
            return self.paused_seconds + extra

    def log(self, level: LogLevel | str, message: str) -> None:
        try:
            lvl = level.value if isinstance(level, LogLevel) else LogLevel(str(level).upper()).value
        except (ValueError, AttributeError):
            return  # Chỉ ghi nhận các log level đã định nghĩa trong LogLevel
        with self.lock:
            entry = {
                "time": datetime.now().isoformat(timespec="seconds"),
                "level": lvl,
                "message": message,
            }
            self.logs.append(entry)
            self.message = message

    def public(self) -> dict[str, Any]:
        with self.lock:
            percent = round(self.completed_steps * 100 / self.total_steps) if self.total_steps else 0
            try:
                parsed_times = _extract_schedule_times(self.payload.get("settings"))
                schedule_times = [dt.isoformat(timespec="seconds") for dt in parsed_times] or None
            except ValueError:
                schedule_times = None
            return {
                "campaign_id": self.campaign_id,
                "campaign_name": str(self.payload.get("name") or self.payload.get("campaign_name") or "").strip(),
                "run_number": self.run_number,
                "action_type": str(self.payload.get("action_type") or "POST").upper(),
                "job_id": self.id,
                "status": self.status,
                "message": self.message,
                "schedule_times": schedule_times,
                "next_run_at": self.next_run_at,
                "total": self.total,
                "completed": self.completed,
                "total_steps": self.total_steps,
                "completed_steps": self.completed_steps,
                "success": self.success,
                "failed": self.failed,
                "skipped": self.skipped,
                "pending_actions": self.pending_actions,
                "joined": self.joined,
                "already_member": self.already_member,
                "pending_approval": self.pending_approval,
                "progress": percent,
                "started_at": self.started_at,
                "finished_at": self.finished_at,
                "logs": list(self.logs),
                "results": list(self.results[-50:]),
            }


class FacebookGroupPoster:
    """One account browser session; each instance is used by one worker thread."""

    def __init__(self, account: AccountItem, cancel: threading.Event, log: Callable[[str, str], None]):
        self.account = account
        self.cancel = cancel
        self.log = log
        self.driver = None
        self.profile_lock = None
        self.headless = False
        self.resume_event: threading.Event | None = None

    def _wait_if_paused(self) -> float:
        """Block while campaign is paused and return elapsed paused duration."""
        if self.resume_event is None or self.resume_event.is_set():
            self._raise_if_cancelled()
            return 0.0
        pause_started = time.monotonic()
        while not self.resume_event.wait(0.25):
            self._raise_if_cancelled()
        self._raise_if_cancelled()
        return max(0.0, time.monotonic() - pause_started)

    def _wait_pause_or_cancel(self, seconds: float) -> float:
        """Wait `seconds` of active time, pausing cleanly and returning paused duration."""
        if self.resume_event is None:
            if self.cancel.wait(max(0.0, seconds)):
                self._raise_if_cancelled()
            return 0.0
        paused_total = 0.0
        remaining = max(0.0, seconds)
        while True:
            paused_total += self._wait_if_paused()
            if remaining <= 0:
                break
            slice_start = time.monotonic()
            if self.cancel.wait(min(remaining, 0.25)):
                self._raise_if_cancelled()
            remaining -= max(0.0, time.monotonic() - slice_start)
        return paused_total

    def __enter__(self):
        from modules.module_02_account_manager.automation import create_driver, ensure_logged_in, get_profile_lock
        from modules.module_02_account_manager.security.encryption import decrypt_data

        uid = self.account["uid"]
        self.profile_lock = get_profile_lock(uid)
        if not self.profile_lock.acquire(blocking=False):
            raise RuntimeError("Profile đang được một tác vụ khác sử dụng")
        try:
            self.driver = create_driver(
                uid=uid, proxy=self.account.get("proxy"), scope="group-spam", headless=self.headless,
                on_log=lambda level, message: self.log(level, f"[{uid}] {message}"),
            )
            password = decrypt_data(self.account.get("password") or "")
            two_fa = decrypt_data(self.account.get("two_fa") or "")
            login = ensure_logged_in(
                self.driver, uid=uid, password=password, two_fa=two_fa,
                cookie=self.account.get("cookie") or "",
            )
            if not login.get("success"):
                raise RuntimeError(login.get("error") or "Không thể đăng nhập Facebook")
            return self
        except Exception:
            self.close()
            raise

    def __exit__(self, *_):
        self.close()

    def close(self):
        if self.driver is not None:
            try:
                from modules.module_02_account_manager.automation import close_driver_for_uid
                close_driver_for_uid(self.account["uid"])
            except Exception:
                try:
                    self.driver.quit()
                except Exception:
                    pass
            self.driver = None
        if self.profile_lock is not None:
            try:
                self.profile_lock.release()
            except RuntimeError:
                pass
            self.profile_lock = None

    def _dismiss_open_dialog(self) -> None:
        """Close a Facebook composer/dialog when a stop is requested mid-action."""
        if self.driver is None:
            return
        try:
            from selenium.webdriver.common.by import By
            from selenium.webdriver.common.keys import Keys

            body = self.driver.find_element(By.TAG_NAME, "body")
            body.send_keys(Keys.ESCAPE)
            time.sleep(0.2)
            # Facebook may show a second confirmation asking to discard the draft.
            discard_xpath = (
                "//*[@role='button' and (normalize-space(.)='Bỏ' or "
                "normalize-space(.)='Bỏ bài viết' or normalize-space(.)='Discard' or "
                "contains(@aria-label,'Bỏ bài viết') or contains(@aria-label,'Discard'))]"
            )
            buttons = [button for button in self.driver.find_elements(By.XPATH, discard_xpath) if button.is_displayed()]
            if buttons:
                self.driver.execute_script("arguments[0].click()", buttons[0])
            else:
                body.send_keys(Keys.ESCAPE)
        except Exception:
            pass

    def _dismiss_group_join_overlays(self) -> bool:
        """Advance and dismiss Facebook welcome overlays left after joining a group."""
        if self.driver is None:
            return False
        try:
            from selenium.webdriver.common.by import By
            from selenium.webdriver.common.keys import Keys

            driver = self.driver
            markers = (
                "welcome to", "chào mừng", "group rules", "quy tắc nhóm",
                "answer questions", "membership questions", "câu hỏi thành viên",
            )
            dismissed = False
            welcome_flow_active = False
            for _ in range(6):
                dialogs = [
                    item for item in driver.find_elements(By.XPATH, "//*[@role='dialog']")
                    if self._is_displayed(item)
                ]
                matching = []
                for dialog in dialogs:
                    try:
                        dialog_text = (dialog.text or "").lower()
                    except Exception:
                        dialog_text = ""
                    if any(marker in dialog_text for marker in markers):
                        matching.append((dialog, dialog_text))
                if not matching:
                    if welcome_flow_active and dialogs:
                        matching = [(dialogs[-1], (dialogs[-1].text or "").lower())]
                    else:
                        return dismissed

                dismissed = True
                dialog, dialog_text = matching[0]
                close_xpath = (
                    ".//*[@role='button' and (contains(@aria-label,'Đóng') or "
                    "contains(@aria-label,'Close') or contains(@aria-label,'Dismiss'))] | "
                    ".//button[contains(@aria-label,'Đóng') or contains(@aria-label,'Close')]"
                )
                close_button = next(
                    (button for button in dialog.find_elements(By.XPATH, close_xpath) if self._is_visible(button)),
                    None,
                )
                if close_button is not None:
                    driver.execute_script("arguments[0].click()", close_button)
                    if self.cancel.wait(0.4):
                        self._raise_if_cancelled()
                    continue

                if "welcome to" in dialog_text or "chào mừng" in dialog_text:
                    welcome_flow_active = True
                if welcome_flow_active:
                    # Facebook's post-join welcome flow is a short wizard. Escape
                    # does not close it; advance its pages until Facebook removes it.
                    next_xpath = (
                        ".//*[@role='button' and (normalize-space(.)='Next' or "
                        "normalize-space(.)='Tiếp' or normalize-space(.)='Tiếp theo' or "
                        "normalize-space(.)='Continue' or normalize-space(.)='Hoàn tất' or "
                        "normalize-space(.)='Xong' or normalize-space(.)='Done' or "
                        "normalize-space(.)='Finish')]"
                    )
                    next_button = next(
                        (button for button in dialog.find_elements(By.XPATH, next_xpath) if self._is_visible(button)),
                        None,
                    )
                    if next_button is not None:
                        driver.execute_script("arguments[0].click()", next_button)
                        if self.cancel.wait(0.4):
                            self._raise_if_cancelled()
                        continue

                driver.find_element(By.TAG_NAME, "body").send_keys(Keys.ESCAPE)
                if self.cancel.wait(0.4):
                    self._raise_if_cancelled()

            # Do not let the poster continue behind a blocking welcome/questions modal.
            still_open = any(
                self._is_displayed(item)
                and any(marker in ((item.text or "").lower()) for marker in markers)
                for item in driver.find_elements(By.XPATH, "//*[@role='dialog']")
            )
            if still_open:
                raise RuntimeError("Facebook vẫn còn popup chào mừng/câu hỏi nhóm sau khi thử đóng")
            return dismissed
        except InterruptedError:
            raise
        except RuntimeError:
            raise
        except Exception:
            return False

    def _raise_if_cancelled(self) -> None:
        if self.cancel.is_set():
            self._dismiss_open_dialog()
            self.log("WARNING", f"[{self.account['uid']}] Đã đóng popup và dừng thao tác hiện tại")
            raise InterruptedError("Chiến dịch đã được yêu cầu dừng")

    def _wait_until(self, condition: Callable[[], Any], timeout: float, error: str):
        """A cancellable replacement for long Selenium waits."""
        deadline = time.monotonic() + timeout
        last_error = None
        while time.monotonic() < deadline:
            self._raise_if_cancelled()
            try:
                value = condition()
                if value:
                    return value
            except Exception as exc:
                last_error = exc
            if self.cancel.wait(0.25):
                self._raise_if_cancelled()
        if last_error:
            raise RuntimeError(f"{error} ({last_error.__class__.__name__})") from last_error
        raise RuntimeError(error)

    @staticmethod
    def _is_visible(element) -> bool:
        try:
            return bool(element.is_displayed() and element.is_enabled())
        except Exception:
            return False

    @staticmethod
    def _is_displayed(element) -> bool:
        try:
            return bool(element.is_displayed())
        except Exception:
            return False

    @staticmethod
    def _element_is_hidden(element) -> bool:
        try:
            return not element.is_displayed()
        except Exception:
            # A stale dialog means Facebook removed it from the DOM.
            return True



    def join_group(self, group: GroupItem) -> dict[str, Any]:
        """Open a group, request membership if needed, and wait for Facebook's confirmation."""
        from selenium.webdriver.common.by import By

        self._raise_if_cancelled()
        url = _group_url(group)
        if not url:
            raise ValueError("Link nhóm không hợp lệ")
        driver = self.driver
        driver.get(url)
        self._wait_until(
            lambda: driver.execute_script("return document.readyState") == "complete",
            25,
            "Facebook tải trang nhóm quá lâu",
        )
        if any(part in (driver.current_url or "").lower() for part in ("checkpoint", "/login", "two_step")):
            raise RuntimeError("Tài khoản bị đăng xuất hoặc checkpoint")

        already_joined_xpath = (
            "//*[@role='button' and (normalize-space(.)='Đã tham gia' or "
            "normalize-space(.)='Joined' or contains(@aria-label,'Đã tham gia') or "
            "contains(@aria-label,'Joined'))]"
        )
        pending_xpath = (
            "//*[@role='button' and (contains(@aria-label,'Hủy yêu cầu') or "
            "contains(@aria-label,'Cancel request') or contains(@aria-label,'Cancel Request') or "
            "contains(.,'Đang chờ') or contains(.,'Đã gửi yêu cầu') or contains(.,'Yêu cầu đã gửi') or "
            "contains(.,'Đã yêu cầu') or contains(.,'Request sent') or contains(.,'Request Sent') or "
            "contains(.,'Requested') or contains(.,'Pending'))]"
        )
        join_xpath = (
            "//*[@role='button' and (contains(@aria-label,'Tham gia nhóm') or "
            "contains(@aria-label,'Join group') or contains(@aria-label,'Join Group') or "
            "normalize-space(.)='Tham gia nhóm' or normalize-space(.)='Tham gia' or "
            "normalize-space(.)='Join group' or normalize-space(.)='Join Group' or "
            "normalize-space(.)='Join' or "
            "translate(normalize-space(.), 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz')='join group')]"
        )

        def visible(xpath: str) -> list[Any]:
            return [element for element in driver.find_elements(By.XPATH, xpath) if self._is_displayed(element)]

        composer_xpath = (
            "//*[@role='button' and (contains(.,'Bạn viết gì đi') or "
            "contains(.,'Tạo bài viết công khai') or contains(.,'Write something') or "
            "contains(.,'Create a public post'))]"
        )

        # Chờ tối đa 6s để React/SPA của Facebook render xong các nút trạng thái nhóm
        # sau khi document.readyState == 'complete'.
        render_deadline = time.monotonic() + 6
        buttons: list[Any] = []
        while True:
            if visible(already_joined_xpath):
                return {"status": "ALREADY_MEMBER", "message": "Tài khoản đã là thành viên nhóm"}
            if visible(pending_xpath):
                return {"status": "PENDING_APPROVAL", "message": "Đã gửi yêu cầu, đang chờ quản trị viên duyệt"}
            buttons = visible(join_xpath)
            if buttons:
                break
            if visible(composer_xpath):
                return {"status": "ALREADY_MEMBER", "message": "Tài khoản đã là thành viên nhóm"}
            if time.monotonic() >= render_deadline:
                return {"status": "FAILED", "message": "Facebook không hiển thị nút tham gia hoặc trạng thái đã là thành viên"}
            if self.cancel.wait(0.35):
                self._raise_if_cancelled()

        try:
            driver.execute_script("arguments[0].click()", buttons[0])
        except Exception as js_error:
            try:
                buttons[0].click()
            except Exception as click_error:
                raise RuntimeError(
                    f"Không bấm được nút tham gia (JavaScript: {js_error}; click trực tiếp: {click_error})"
                ) from click_error

        deadline = time.monotonic() + 12
        while True:
            self._raise_if_cancelled()
            dialogs = visible("//div[@role='dialog']")
            if dialogs:
                dialog_text = " ".join((dialog.text or "").lower() for dialog in dialogs)
                question_markers = (
                    "trả lời câu hỏi", "answer questions", "câu hỏi thành viên", "membership questions",
                )
                if any(marker in dialog_text for marker in question_markers):
                    try:
                        self._dismiss_group_join_overlays()
                    except RuntimeError:
                        pass
                    return {"status": "REQUIRES_ANSWERS", "message": "Nhóm yêu cầu trả lời câu hỏi tham gia"}

            if visible(pending_xpath):
                return {"status": "PENDING_APPROVAL", "message": "Đã gửi yêu cầu, đang chờ quản trị viên duyệt"}
            if visible(already_joined_xpath):
                return {"status": "JOINED", "message": "Facebook đã xác nhận tham gia nhóm thành công"}
            if time.monotonic() >= deadline:
                break
            if self.cancel.wait(0.25):
                self._raise_if_cancelled()

        if visible(join_xpath):
            raise RuntimeError(
                "Facebook vẫn hiển thị nút Tham gia nhóm sau 12 giây; yêu cầu chưa được xác nhận. "
                "Có thể thao tác bị chặn, nút bị che, hoặc Facebook từ chối yêu cầu."
            )
        raise RuntimeError(
            "Nút Tham gia nhóm đã biến mất nhưng Facebook chưa hiển thị trạng thái đã tham gia hoặc chờ duyệt."
        )

    def warmup_feed(
        self,
        min_seconds: int = 20,
        max_seconds: int = 40,
        min_likes: int = 1,
        max_likes: int = 2,
    ) -> dict[str, int]:
        """Lướt bảng tin tự nhiên 20–40s và thả like 1–2 bài trước khi đăng nhóm."""
        from selenium.webdriver.common.by import By

        self._raise_if_cancelled()
        duration = random.randint(max(1, min_seconds), max(min_seconds, max_seconds))
        target_likes = random.randint(max(0, min_likes), max(min_likes, max_likes))
        uid = self.account.get("uid", "")
        self.log("INFO", f"[{uid}] Tương tác đệm: lướt bảng tin {duration}s và thả like {target_likes} bài trước khi đăng")

        driver = self.driver
        driver.get("https://www.facebook.com/")
        self._wait_until(
            lambda: driver.execute_script("return document.readyState") == "complete",
            20,
            "Facebook tải bảng tin quá lâu",
        )
        if any(part in (driver.current_url or "").lower() for part in ("checkpoint", "/login", "two_step")):
            raise RuntimeError("Tài khoản bị đăng xuất hoặc checkpoint")

        liked = 0
        clicked_buttons: set[str] = set()
        end_time = time.monotonic() + duration
        like_xpath = (
            "//div[@role='button' and ("
            "starts-with(@aria-label,'Bày tỏ cảm xúc Thích') or "
            "contains(@aria-label,'Thích về bài viết') or "
            "@aria-label='Thích' or @aria-label='Like'"
            ") and not(contains(@aria-label,'Gỡ')) "
            "and not(contains(@aria-label,'Remove')) "
            "and not(@aria-pressed='true')]"
        )
        while time.monotonic() < end_time:
            end_time += self._wait_if_paused()
            self._raise_if_cancelled()
            scroll_px = random.randint(350, 850)
            try:
                driver.execute_script("window.scrollBy({top: arguments[0], behavior: 'smooth'});", scroll_px)
            except Exception:
                pass
            if liked < target_likes:
                try:
                    for idx, btn in enumerate(driver.find_elements(By.XPATH, like_xpath)[:8]):
                        if not btn.is_displayed():
                            continue
                        btn_key = str(getattr(btn, "id", "") or f"{btn.get_attribute('aria-label') or ''}|{idx}")
                        if btn_key in clicked_buttons:
                            continue
                        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", btn)
                        end_time += self._wait_pause_or_cancel(random.uniform(0.4, 1.0))
                        driver.execute_script("arguments[0].click();", btn)
                        clicked_buttons.add(btn_key)
                        liked += 1
                        break
                except InterruptedError:
                    raise
                except Exception:
                    pass
            remaining = end_time - time.monotonic()
            if remaining <= 0:
                break
            end_time += self._wait_pause_or_cancel(min(remaining, random.uniform(2.5, 5.0)))

        self.log("SUCCESS", f"[{uid}] Hoàn tất tương tác đệm ({duration}s, đã thả like {liked}/{target_likes} bài)")
        return {"duration": duration, "liked": liked, "target_likes": target_likes}

    @staticmethod
    def _matches_composer_text(actual: str, expected: str) -> bool:
        clean_zw = lambda s: re.sub(r"[\u200b\u200c]", "", str(s or ""))
        actual_norm = clean_zw(actual).replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ").strip()
        expected_norm = clean_zw(expected).replace("\r\n", "\n").replace("\r", "\n").replace("\xa0", " ").strip()
        norm_lines = lambda value: [" ".join(line.split()) for line in value.split("\n") if line.strip()]
        expected_lines = norm_lines(expected_norm)
        if norm_lines(actual_norm) != expected_lines:
            return False
        if len(expected_lines) > 1 and "\n" not in actual_norm:
            return False
        return True

    def _insert_composer_text(self, textbox, content: str) -> bool:
        from selenium.webdriver.common.keys import Keys

        driver = self.driver
        normalized = str(content or "").replace("\r\n", "\n").replace("\r", "\n")

        def read_textbox_text() -> str:
            return str(
                driver.execute_script(
                    "return arguments[0].innerText || arguments[0].textContent || '';",
                    textbox,
                )
                or ""
            )

        def clear_textbox() -> None:
            try:
                textbox.click()
            except Exception:
                pass
            self._raise_if_cancelled()
            driver.execute_script(
                """
                arguments[0].focus();
                const selection = window.getSelection();
                const range = document.createRange();
                range.selectNodeContents(arguments[0]);
                selection.removeAllRanges();
                selection.addRange(range);
                document.execCommand('delete', false, null);
                range.selectNodeContents(arguments[0]);
                range.collapse(true);
                selection.removeAllRanges();
                selection.addRange(range);
                """,
                textbox,
            )

        def insert_chunk(chunk: str) -> None:
            if not chunk:
                return
            driver.execute_script(
                """
                arguments[0].focus();
                document.execCommand('insertText', false, arguments[1]);
                """,
                textbox,
                chunk,
            )

        if self._matches_composer_text(read_textbox_text(), normalized):
            return True

        if "\n" not in normalized:
            clear_textbox()
            insert_chunk(normalized)
            return self._matches_composer_text(read_textbox_text(), normalized)

        lines = normalized.split("\n")
        for key_combo in ((Keys.SHIFT, Keys.ENTER), (Keys.ENTER,)):
            clear_textbox()
            for idx, line in enumerate(lines):
                self._raise_if_cancelled()
                insert_chunk(line)
                if idx < len(lines) - 1:
                    textbox.send_keys(*key_combo)
            if self._matches_composer_text(read_textbox_text(), normalized):
                return True

        clear_textbox()
        driver.execute_script(
            """
            arguments[0].focus();
            const dt = new DataTransfer();
            dt.setData('text/plain', arguments[1]);
            const evt = new ClipboardEvent('paste', {
              bubbles: true,
              cancelable: true,
              clipboardData: dt,
            });
            arguments[0].dispatchEvent(evt);
            """,
            textbox,
            normalized,
        )
        return self._matches_composer_text(read_textbox_text(), normalized)

    def post(self, group: GroupItem, content: str, media: list[str]) -> dict[str, Any]:
        from selenium.webdriver.common.by import By

        self._raise_if_cancelled()
        url = _group_url(group)
        if not url:
            raise ValueError("Link nhóm không hợp lệ")
        driver = self.driver
        driver.get(url)
        self._wait_until(
            lambda: driver.execute_script("return document.readyState") == "complete",
            25,
            "Facebook tải trang nhóm quá lâu",
        )
        if any(part in (driver.current_url or "").lower() for part in ("checkpoint", "/login", "two_step")):
            raise RuntimeError("Tài khoản bị đăng xuất hoặc checkpoint")
        self._dismiss_group_join_overlays()
        existing_post_ids = self._collect_feed_post_ids()

        opener_xpath = (
            "//div[@role='button'][contains(@aria-label,'Bạn viết gì') or "
            "contains(@aria-label,'Write something') or contains(@aria-label,'Tạo bài viết') or "
            "contains(.,'Bạn viết gì') or contains(.,'Write something')]"
        )

        def open_dialog():
            try:
                elements = driver.find_elements(By.XPATH, opener_xpath)
                for el in elements:
                    if self._is_visible(el):
                        driver.execute_script("arguments[0].click()", el)
                        return True
            except Exception:
                pass
            return False

        self._wait_until(open_dialog, 25, "Không tìm thấy nút mở popup đăng bài")

        self._wait_until(
            lambda: next((element for element in driver.find_elements(By.XPATH, "//div[@role='dialog']")
                          if self._is_displayed(element)), None),
            15,
            "Popup đăng bài không xuất hiện",
        )

        # Facebook thường thay toàn bộ node dialog sau animation. Mỗi lần retry phải
        # query lại từ driver, không giữ WebElement dialog/textbox cũ.
        textbox_xpath = (
            "//div[@role='dialog']//*[@contenteditable='true' and ("
            "@role='textbox' or @data-lexical-editor='true' or "
            "contains(@aria-label,'Tạo bài viết') or "
            "contains(@aria-label,'Tạo bài viết công khai') or "
            "contains(@aria-label,'Create a public post') or "
            "contains(@aria-label,'Create a post') or "
            "contains(@aria-label,'Bạn đang nghĩ gì') or "
            "contains(@aria-label,\"What's on your mind\")"
            ")]"
        )

        def insert_content():
            try:
                textbox = next((element for element in driver.find_elements(By.XPATH, textbox_xpath)
                                if self._is_visible(element)), None)
                if textbox is None:
                    return False
                return self._insert_composer_text(textbox, content)
            except InterruptedError:
                raise
            except Exception:
                return False

        if content.strip():
            self._wait_until(insert_content, 20, "Không tìm thấy hoặc không thể nhập nội dung trong popup")

        if media:
            resolved_media = []
            for item in media:
                try:
                    resolved_media.append(str(download_or_cache_media(item)))
                except Exception:
                    resolved_media.append(str(item))

            def upload_media():
                try:
                    inputs = driver.find_elements(By.XPATH, "//div[@role='dialog']//input[@type='file']")
                    if not inputs:
                        return False
                    inputs[-1].send_keys("\n".join(resolved_media))
                    return True
                except Exception:
                    return False

            self._wait_until(upload_media, 15, "Không tìm thấy vùng tải media của Facebook")
            if self.cancel.wait(2 + min(len(resolved_media) * 2, 8)):
                self._raise_if_cancelled()

        post_xpath = (
            "//div[@role='dialog']//*[@role='button' and "
            "(@aria-label='Đăng' or @aria-label='Post' or normalize-space(.)='Đăng' or normalize-space(.)='Post') and "
            "not(@aria-disabled='true')]"
        )
        next_xpath = (
            "//div[@role='dialog']//*[@role='button' and "
            "(@aria-label='Next' or @aria-label='Tiếp' or @aria-label='Tiếp theo' or "
            "normalize-space(.)='Next' or normalize-space(.)='Tiếp' or normalize-space(.)='Tiếp theo') and "
            "not(@aria-disabled='true')]"
        )

        self._install_post_submit_hook()

        def click_submit():
            try:
                self._raise_if_cancelled()
                submit = next(
                    (element for element in driver.find_elements(By.XPATH, post_xpath)
                     if self._is_visible(element)),
                    None,
                )
                if submit is not None:
                    driver.execute_script("arguments[0].click()", submit)
                    return True
                nxt = next(
                    (element for element in driver.find_elements(By.XPATH, next_xpath)
                     if self._is_visible(element)),
                    None,
                )
                if nxt is not None:
                    driver.execute_script("arguments[0].click()", nxt)
                    return False
                return False
            except Exception:
                return False

        self._wait_until(click_submit, 45, "Nút Đăng/Post chưa sẵn sàng (sau bước Next)")

        dismiss_xpath = (
            "//*[@role='button' and (normalize-space(.)='Bỏ qua' or normalize-space(.)='Dismiss' or "
            "contains(@aria-label,'Bỏ qua') or contains(@aria-label,'Dismiss'))]"
        )

        def handle_video_processing_toast():
            try:
                for btn in driver.find_elements(By.XPATH, dismiss_xpath):
                    if self._is_displayed(btn):
                        driver.execute_script("arguments[0].click()", btn)
                        return True
            except Exception:
                pass
            return False

        def dialog_is_closed():
            handle_video_processing_toast()
            dialogs = driver.find_elements(By.XPATH, "//div[@role='dialog']")
            active_dialogs = []
            for d in dialogs:
                if not self._is_displayed(d):
                    continue
                d_text = (d.text or "").lower()
                if any(m in d_text for m in ("đang xử lý video", "video is processing", "video trong bài viết")):
                    handle_video_processing_toast()
                    continue
                active_dialogs.append(d)
            return len(active_dialogs) == 0

        self._wait_until(dialog_is_closed, 35, "Facebook chưa đóng popup sau khi gửi bài")
        handle_video_processing_toast()

        content_marker = _normalize_post_match_text(content)[:48].strip()
        uid = str(self.account.get("uid") or "").strip()
        profile_name = _normalize_post_match_text(self.account.get("profile_name") or "")

        def article_has_own_author(article) -> bool:
            try:
                for anchor in article.find_elements(By.XPATH, ".//a[@href]"):
                    href = str(anchor.get_attribute("href") or "")
                    if uid and (
                        f"/user/{uid}/" in href
                        or href.rstrip("/").endswith(f"/user/{uid}")
                        or f"profile.php?id={uid}" in href
                    ):
                        return True
                    if profile_name and ("/user/" in href or "profile.php" in href):
                        if profile_name in _normalize_post_match_text(anchor.text or ""):
                            return True
            except Exception:
                pass
            return False

        def is_comment_node(element) -> bool:
            try:
                aria = str(element.get_attribute("aria-label") or "").lower()
                return "bình luận" in aria or "comment" in aria
            except Exception:
                return False

        matched_article = None
        post_permalink = None
        capture_layer = None
        find_started = time.monotonic()
        story_xpath = (
            "//div[@role='feed']//div[@role='article'] | "
            "//div[@role='feed']//div[@aria-posinset] | "
            "//div[@role='article']"
        )

        def find_published_post():
            nonlocal matched_article, capture_layer
            hooked_url = self._extract_hooked_post_permalink(url, existing_post_ids)
            if hooked_url:
                capture_layer = "GraphQL"
                return (matched_article, hooked_url)

            fallback_article = None
            try:
                articles = driver.find_elements(By.XPATH, story_xpath)
                for article in articles:
                    if not self._is_displayed(article) or is_comment_node(article):
                        continue
                    article_ids: set[str] = set()
                    try:
                        for link in article.find_elements(By.XPATH, ".//a[@href]"):
                            pid = _extract_post_id_from_url(link.get_attribute("href") or "")
                            if pid:
                                article_ids.add(pid)
                    except Exception:
                        pass
                    if article_ids & existing_post_ids:
                        continue
                    normalized_text = _normalize_post_match_text(article.text or "")
                    is_own_author = article_has_own_author(article)
                    if content_marker:
                        if content_marker not in normalized_text:
                            continue
                    else:
                        has_new_id = bool(article_ids - existing_post_ids)
                        is_recent = any(
                            tok in normalized_text
                            for tok in ("vua xong", "just now", "1 phut", "1m")
                        )
                        if not (is_own_author and (has_new_id or is_recent)):
                            continue
                    permalink = self._extract_article_permalink(article, url, existing_post_ids)
                    if permalink:
                        capture_layer = "DOM"
                        return (article, permalink)
                    if fallback_article is None or is_own_author:
                        fallback_article = article
            except Exception:
                return None
            if fallback_article is not None:
                matched_article = fallback_article
                if time.monotonic() - find_started >= 6.0:
                    return (fallback_article, None)
            return None

        try:
            found = self._wait_until(find_published_post, 10, "Chưa lấy được liên kết bài vừa đăng")
            if isinstance(found, tuple) and len(found) == 2:
                matched_article, post_permalink = found
        except RuntimeError:
            pass

        try:
            page_text = (driver.find_element(By.TAG_NAME, "body").text or "").lower()
            blocked = ("tạm thời bị chặn", "temporarily blocked", "giới hạn tần suất", "try again later")
            if any(message in page_text for message in blocked):
                raise RuntimeError("Facebook đang giới hạn thao tác đăng bài của tài khoản")
        except InterruptedError:
            raise
        except RuntimeError:
            raise
        except Exception:
            page_text = ""

        copied_link = None
        if post_permalink:
            result_url = post_permalink
        else:
            if matched_article is not None:
                copied_link = self._extract_post_share_link(
                    content,
                    None,
                    article=matched_article,
                    existing_post_ids=existing_post_ids,
                )
            if copied_link:
                capture_layer = "Share"
                result_url = _canonicalize_group_post_url(copied_link, url) or copied_link
            else:
                reloaded_url = self._find_permalink_after_chronological_reload(
                    url,
                    content,
                    existing_post_ids,
                    page_text=locals().get("page_text", ""),
                )
                if reloaded_url:
                    capture_layer = "Chronological"
                    result_url = reloaded_url
                else:
                    result_url = url

        try:
            driver.execute_script(
                "if (window.__fbPostSubmitCapture) window.__fbPostSubmitCapture.active = false;"
            )
        except Exception:
            pass

        if capture_layer and result_url != url:
            self.log("INFO", f"[{self.account['uid']}] Đã lấy link bài đăng ({capture_layer}): {result_url}")
        else:
            self.log("WARNING", f"[{self.account['uid']}] Chưa trích xuất được permalink bài đăng, lưu tạm link nhóm: {url}")

        return {
            "status": "SUCCESS",
            "message": "Đăng bài thành công",
            "group_url": url,
            "result_url": result_url,
            "share_link_copied": bool(copied_link),
        }

    def _install_post_submit_hook(self) -> None:
        """Install an idempotent XHR/fetch hook to capture Facebook's post-creation GraphQL permalink."""
        try:
            self.driver.execute_script(
                """
                const cap = window.__fbPostSubmitCapture = {
                  active: true,
                  urls: [],
                  postIds: [],
                  pendingApproval: false,
                };
                const COMPOSER_REQ_RE = /Composer|StoryCreate|GroupPost|story_create|composer_story_create/i;
                const COMPOSER_RES_RE = /story_create|composer_story_create|group_composer|pending_post_status|is_pending_post/i;
                const URL_RE = /(?:https?:\\/\\/(?:www\\.|m\\.|web\\.)?facebook\\.com)?\\/groups\\/[^/"'?\\s\\\\]+\\/(?:posts|permalink)\\/(?:\\d+|pfbid[0-9a-zA-Z]+)/gi;
                const PERMALINK_FIELD_RE = /"(?:permalink_url|url)"\\s*:\\s*"([^"]+)"/gi;
                const POST_ID_RE = /"(?:post_id|legacy_story_hideable_id)"\\s*:\\s*"?(\\d{8,})"?/g;

                const bodyLooksComposer = (body) => {
                  try {
                    if (!body) return false;
                    if (typeof body === 'string') return COMPOSER_REQ_RE.test(body);
                    if (typeof URLSearchParams !== 'undefined' && body instanceof URLSearchParams) {
                      return COMPOSER_REQ_RE.test(body.get('fb_api_req_friendly_name') || body.toString());
                    }
                    if (typeof FormData !== 'undefined' && body instanceof FormData) {
                      return COMPOSER_REQ_RE.test(String(body.get('fb_api_req_friendly_name') || ''));
                    }
                  } catch (e) {}
                  return false;
                };

                const collectMatches = (rawText, reqLooksComposer) => {
                  const state = window.__fbPostSubmitCapture;
                  if (!state || !state.active || !rawText) return;
                  const text = String(rawText);
                  if (!reqLooksComposer && !COMPOSER_RES_RE.test(text)) return;
                  if (/"is_pending_post"\\s*:\\s*true/i.test(text) || /"pending_post_status"\\s*:\\s*"PENDING"/i.test(text)) {
                    state.pendingApproval = true;
                  }
                  const unescaped = text.replace(/\\\\\\//g, '/');
                  let match;
                  URL_RE.lastIndex = 0;
                  while ((match = URL_RE.exec(unescaped)) !== null) {
                    const candidate = match[0].startsWith('http') ? match[0] : ('https://www.facebook.com' + match[0]);
                    if (!state.urls.includes(candidate)) state.urls.push(candidate);
                  }
                  PERMALINK_FIELD_RE.lastIndex = 0;
                  while ((match = PERMALINK_FIELD_RE.exec(unescaped)) !== null) {
                    const candidate = match[1];
                    if (/\\/(?:posts|permalink)\\/|story_fbid=/i.test(candidate) && !state.urls.includes(candidate)) {
                      state.urls.push(candidate);
                    }
                  }
                  POST_ID_RE.lastIndex = 0;
                  while ((match = POST_ID_RE.exec(unescaped)) !== null) {
                    if (!state.postIds.includes(match[1])) state.postIds.push(match[1]);
                  }
                };

                if (!window.__fbPostSubmitHooked) {
                  window.__fbPostSubmitHooked = true;
                  const origOpen = XMLHttpRequest.prototype.open;
                  const origSend = XMLHttpRequest.prototype.send;
                  XMLHttpRequest.prototype.open = function(method, url) {
                    this.__fbReqUrl = String(url || '');
                    return origOpen.apply(this, arguments);
                  };
                  XMLHttpRequest.prototype.send = function(body) {
                    const reqUrl = String(this.__fbReqUrl || '');
                    if (reqUrl.includes('/api/graphql')) {
                      const reqLooksComposer = bodyLooksComposer(body);
                      this.addEventListener('load', function() {
                        try {
                          if (!this.responseType || this.responseType === 'text') {
                            collectMatches(this.responseText, reqLooksComposer);
                          }
                        } catch (e) {}
                      });
                    }
                    return origSend.apply(this, arguments);
                  };

                  if (typeof window.fetch === 'function') {
                    const origFetch = window.fetch.bind(window);
                    window.fetch = function(input, init) {
                      const reqUrl = typeof input === 'string' ? input : String((input && input.url) || '');
                      const isGraphql = reqUrl.includes('/api/graphql');
                      const reqLooksComposer = isGraphql && bodyLooksComposer(init && init.body);
                      const promise = origFetch(input, init);
                      if (isGraphql) {
                        promise.then((response) => {
                          try {
                            if (response && typeof response.clone === 'function') {
                              response.clone().text().then((txt) => collectMatches(txt, reqLooksComposer)).catch(() => {});
                            }
                          } catch (e) {}
                        }).catch(() => {});
                      }
                      return promise;
                    };
                  }
                }
                """
            )
        except Exception:
            pass

    def _extract_hooked_post_permalink(self, group_url: str, existing_post_ids: set[str]) -> str | None:
        """Read captured post-creation GraphQL URL/ID and normalize it for the target group."""
        try:
            capture = self.driver.execute_script("return window.__fbPostSubmitCapture || null;")
        except Exception:
            return None
        if not isinstance(capture, dict):
            return None

        group_slug_match = re.search(r"/groups/([^/?#]+)", str(group_url or ""), flags=re.IGNORECASE)
        target_slug = group_slug_match.group(1).casefold() if group_slug_match else ""
        fallback_match = None

        for raw_url in capture.get("urls") or []:
            canonical = _canonicalize_group_post_url(str(raw_url or ""), group_url)
            if not canonical:
                continue
            post_id = _extract_post_id_from_url(canonical)
            if post_id and post_id in existing_post_ids:
                continue
            if target_slug and f"/groups/{target_slug}/" in canonical.casefold():
                return canonical
            if fallback_match is None:
                fallback_match = canonical

        if fallback_match:
            return fallback_match

        group_base = _canonical_group_base(group_url)
        if group_base:
            for raw_id in capture.get("postIds") or []:
                pid = str(raw_id or "").strip()
                if pid and pid not in existing_post_ids:
                    return f"{group_base}/posts/{pid}/"
        return None

    def _collect_feed_post_ids(self) -> set[str]:
        """Collect existing feed post IDs before opening the post composer."""
        from selenium.webdriver.common.by import By

        ids: set[str] = set()
        try:
            articles = self.driver.find_elements(
                By.XPATH,
                "//div[@role='feed']//div[@role='article'] | //div[@role='feed']//div[@aria-posinset] | //div[@role='article']",
            )
            for article in articles:
                for link in article.find_elements(By.XPATH, ".//a[@href]"):
                    post_id = _extract_post_id_from_url(link.get_attribute("href") or "")
                    if post_id:
                        ids.add(post_id)
        except Exception:
            pass
        return ids

    def _extract_article_permalink(self, article, group_url: str, existing_post_ids: set[str]) -> str | None:
        """Extract a new canonical permalink strictly from links or markup inside the verified article."""
        from selenium.webdriver.common.action_chains import ActionChains
        from selenium.webdriver.common.by import By

        def normalize_candidate(href: str) -> str | None:
            canonical = _canonicalize_group_post_url(href or "", group_url)
            if not canonical:
                return None
            post_id = _extract_post_id_from_url(canonical)
            if post_id and post_id in existing_post_ids:
                return None
            return canonical

        def scan_links() -> str | None:
            try:
                links = article.find_elements(By.XPATH, ".//a[@href]")
            except Exception:
                return None
            for link in links:
                try:
                    href = link.get_attribute("href")
                except Exception:
                    continue
                canonical = normalize_candidate(href or "")
                if canonical:
                    return canonical
            return None

        def scan_article_markup() -> str | None:
            try:
                html = self.driver.execute_script(
                    "return arguments[0] && arguments[0].innerHTML ? arguments[0].innerHTML : '';",
                    article,
                )
            except Exception:
                return None
            if not isinstance(html, str) or not html:
                return None
            unescaped = html.replace("\\/", "/")
            for match in re.finditer(
                rf"(?:https?://(?:(?:www|m|web)\.)?facebook\.com)?/groups/[^/\"'?\s]+/(?:posts|permalink)/{_FB_POST_TOKEN_RE}",
                unescaped,
                flags=re.IGNORECASE,
            ):
                canonical = normalize_candidate(match.group(0))
                if canonical:
                    return canonical
            return None

        found = scan_links()
        if found:
            return found

        try:
            anchors = article.find_elements(By.XPATH, ".//a")
            timestamp_anchors = []
            for anchor in anchors:
                href = str(anchor.get_attribute("href") or "")
                aria_label = str(anchor.get_attribute("aria-label") or "")
                text_norm = _normalize_post_match_text(getattr(anchor, "text", "") or "")
                if "/user/" in href or "profile.php" in href:
                    continue
                is_time_text = any(
                    tok in text_norm
                    for tok in ("vua xong", "just now", "giay", "phut", "gio", "1m", "2m", "now")
                )
                if href.endswith("#") or aria_label or is_time_text:
                    timestamp_anchors.append(anchor)
            if timestamp_anchors:
                for anchor in timestamp_anchors[:2]:
                    try:
                        ActionChains(self.driver).move_to_element(anchor).perform()
                    except Exception:
                        break
                self.driver.execute_script(
                    """
                    for (const el of arguments[0]) {
                      el.dispatchEvent(new PointerEvent('pointerover', { bubbles: true }));
                      el.dispatchEvent(new PointerEvent('pointerenter', { bubbles: false }));
                      el.dispatchEvent(new MouseEvent('mouseover', { bubbles: true }));
                      el.dispatchEvent(new FocusEvent('focus', { bubbles: true }));
                    }
                    """,
                    timestamp_anchors[:4],
                )
                if self.cancel.wait(0.35):
                    self._raise_if_cancelled()
        except InterruptedError:
            raise
        except Exception:
            pass
        return scan_links() or scan_article_markup()

    def _extract_post_share_link(
        self,
        content: str,
        post_url: str | None = None,
        *,
        article=None,
        existing_post_ids: set[str] | None = None,
    ) -> str | None:
        """Click Share -> Sao chép liên kết strictly inside the verified post article."""
        from selenium.webdriver.common.by import By

        driver = self.driver
        content_marker = _normalize_post_match_text(content)[:48].strip()
        excluded_ids = set(existing_post_ids or ())
        article_xpath = "//div[@role='feed']//div[@role='article'] | //div[@role='feed']//div[@aria-posinset] | //div[@role='article']"

        def find_post_article():
            if not content_marker:
                return None
            try:
                for candidate in driver.find_elements(By.XPATH, article_xpath):
                    if not self._is_visible(candidate):
                        continue
                    candidate_ids = {
                        pid
                        for link in candidate.find_elements(By.XPATH, ".//a[@href]")
                        if (pid := _extract_post_id_from_url(link.get_attribute("href") or ""))
                    }
                    if candidate_ids & excluded_ids:
                        continue
                    article_text = _normalize_post_match_text(candidate.text or "")
                    if content_marker in article_text:
                        return candidate
            except Exception:
                pass
            return None

        try:
            target_article = article if article is not None else find_post_article()
            share_xpath = (
                ".//*[@role='button' and (normalize-space(.)='Share' or "
                "normalize-space(.)='Chia sẻ' or "
                "contains(translate(@aria-label,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'share') or "
                "contains(translate(@aria-label,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'chia sẻ') or "
                "contains(translate(@aria-label,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'send this') or "
                "contains(@aria-label,'Gửi') or contains(@aria-label,'Chia sẻ'))]"
            )
            share_button = None
            if target_article is not None:
                try:
                    share_button = next(
                        (button for button in target_article.find_elements(By.XPATH, share_xpath) if self._is_visible(button)),
                        None,
                    )
                except Exception:
                    share_button = None
            if share_button is None:
                self.log("WARNING", f"[{self.account['uid']}] Không tìm thấy nút Chia sẻ trong bài vừa đăng (đã đối chiếu nội dung bài)")
                return None

            # Capture the link passed to the browser clipboard when Facebook
            # handles the Copy link menu action.
            driver.execute_script(
                """
                window.__fbCopiedPostLink = null;
                if (typeof Clipboard !== 'undefined' && Clipboard.prototype && Clipboard.prototype.writeText && !window.__fbPostProtoCopyHooked) {
                  const protoWriteText = Clipboard.prototype.writeText;
                  Clipboard.prototype.writeText = async function(text) {
                    window.__fbCopiedPostLink = String(text || '');
                    try { return await protoWriteText.call(this, text); } catch (e) { return; }
                  };
                  window.__fbPostProtoCopyHooked = true;
                }
                if (navigator.clipboard && navigator.clipboard.writeText && !window.__fbPostCopyHooked) {
                  const originalWriteText = navigator.clipboard.writeText.bind(navigator.clipboard);
                  navigator.clipboard.writeText = async function(text) {
                    window.__fbCopiedPostLink = String(text || '');
                    try { return await originalWriteText(text); } catch (e) { return; }
                  };
                  window.__fbPostCopyHooked = true;
                }
                if (document.execCommand && !window.__fbPostCopyExecHooked) {
                  const originalExecCommand = document.execCommand.bind(document);
                  document.execCommand = function(command, ...args) {
                    if (String(command).toLowerCase() === 'copy') {
                      const selection = (window.getSelection && window.getSelection().toString()) || '';
                      const active = document.activeElement;
                      const value = (active && typeof active.value === 'string') ? active.value : '';
                      window.__fbCopiedPostLink = selection || value || window.__fbCopiedPostLink;
                    }
                    return originalExecCommand(command, ...args);
                  };
                  window.__fbPostCopyExecHooked = true;
                }
                """
            )
            driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", share_button)
            driver.execute_script("arguments[0].click();", share_button)

            copy_labels = ("Sao ch\u00e9p li\u00ean k\u1ebft", "Copy link")
            copy_label_predicate = " or ".join(
                f"normalize-space(.)='{label}' or contains(@aria-label,'{label}')"
                for label in copy_labels
            )
            copy_action_xpath = (
                ".//*[@role='button' or @role='menuitem' or self::button or self::a]"
                f"[{copy_label_predicate} or .//span[{copy_label_predicate}]]"
            )
            popup_xpath = "//*[@role='dialog' or @role='menu' or @aria-modal='true']"

            def find_share_popup():
                try:
                    for popup in reversed(driver.find_elements(By.XPATH, popup_xpath)):
                        if not self._is_visible(popup):
                            continue
                        copy_actions = popup.find_elements(By.XPATH, copy_action_xpath)
                        if any(self._is_visible(action) for action in copy_actions):
                            return popup
                except Exception:
                    pass
                return None

            share_popup = self._wait_until(
                find_share_popup,
                7,
                "Popup Chia sẻ không hiển thị mục Sao chép liên kết",
            )

            def find_copy_action():
                try:
                    return next(
                        (
                            action
                            for action in share_popup.find_elements(By.XPATH, copy_action_xpath)
                            if self._is_visible(action)
                        ),
                        None,
                    )
                except Exception:
                    return None

            copy_action = self._wait_until(
                find_copy_action,
                5,
                "Popup Chia sẻ không có mục Sao chép liên kết",
            )
            copy_action = driver.execute_script(
                "return arguments[0].closest('[role=menuitem], [role=button], button, a') || arguments[0];",
                copy_action,
            )
            driver.execute_script("arguments[0].click();", copy_action)

            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                self._raise_if_cancelled()
                copied = driver.execute_script("return window.__fbCopiedPostLink;")
                if isinstance(copied, str) and copied.strip().startswith(("http://", "https://")):
                    return copied.strip()
                if self.cancel.wait(0.15):
                    self._raise_if_cancelled()
        except InterruptedError:
            raise
        except Exception as exc:
            self.log("WARNING", f"[{self.account['uid']}] Không lấy được link đã sao chép của bài đăng: {exc}")
        return None

    def _find_permalink_after_chronological_reload(
        self,
        group_url: str,
        content: str,
        existing_post_ids: set[str],
        *,
        page_text: str = "",
    ) -> str | None:
        """Fallback: reload group sorted chronologically and extract permalink from the published card."""
        from selenium.webdriver.common.by import By

        pending_markers = ("chờ quản trị viên", "pending approval", "waiting for admin", "chờ phê duyệt")
        lowered_page = str(page_text or "").lower()
        try:
            capture = self.driver.execute_script("return window.__fbPostSubmitCapture || null;")
        except Exception:
            capture = None
        if any(marker in lowered_page for marker in pending_markers) or (
            isinstance(capture, dict) and capture.get("pendingApproval")
        ):
            return None

        driver = self.driver
        content_marker = _normalize_post_match_text(content)[:48].strip()
        uid = str(self.account.get("uid") or "").strip()
        profile_name = _normalize_post_match_text(self.account.get("profile_name") or "")
        separator = "&" if "?" in group_url else "?"
        chrono_url = f"{group_url}{separator}sorting_setting=CHRONOLOGICAL"

        try:
            driver.get(chrono_url)
            self._wait_until(
                lambda: driver.execute_script("return document.readyState") == "complete",
                15,
                "Tải lại nhóm theo bài mới nhất quá lâu",
            )
        except InterruptedError:
            raise
        except Exception:
            return None

        story_xpath = (
            "//div[@role='feed']//div[@role='article'] | "
            "//div[@role='feed']//div[@aria-posinset] | "
            "//div[@role='article']"
        )

        def is_own_author(article) -> bool:
            try:
                for anchor in article.find_elements(By.XPATH, ".//a[@href]"):
                    href = str(anchor.get_attribute("href") or "")
                    if uid and (
                        f"/user/{uid}/" in href
                        or href.rstrip("/").endswith(f"/user/{uid}")
                        or f"profile.php?id={uid}" in href
                    ):
                        return True
                    if profile_name and ("/user/" in href or "profile.php" in href):
                        if profile_name in _normalize_post_match_text(anchor.text or ""):
                            return True
            except Exception:
                pass
            return False

        def scan_chrono_feed() -> str | None:
            try:
                articles = driver.find_elements(By.XPATH, story_xpath)
                for article in articles[:8]:
                    if not self._is_displayed(article):
                        continue
                    try:
                        aria = str(article.get_attribute("aria-label") or "").lower()
                    except Exception:
                        aria = ""
                    if "bình luận" in aria or "comment" in aria:
                        continue
                    article_ids = {
                        pid
                        for link in article.find_elements(By.XPATH, ".//a[@href]")
                        if (pid := _extract_post_id_from_url(link.get_attribute("href") or ""))
                    }
                    if article_ids & existing_post_ids:
                        continue
                    normalized_text = _normalize_post_match_text(article.text or "")
                    if content_marker:
                        if content_marker not in normalized_text:
                            continue
                    else:
                        has_new_id = bool(article_ids - existing_post_ids)
                        is_recent = any(tok in normalized_text for tok in ("vua xong", "just now", "1 phut", "1m"))
                        if not (is_own_author(article) and (has_new_id or is_recent)):
                            continue
                    permalink = self._extract_article_permalink(article, group_url, existing_post_ids)
                    if permalink:
                        return permalink
            except Exception:
                return None
            return None

        try:
            return self._wait_until(scan_chrono_feed, 8, "Chưa thấy bài mới trên trang sắp xếp theo thời gian")
        except InterruptedError:
            raise
        except RuntimeError:
            return None


    def comment(
        self,
        group: GroupItem,
        content: str,
        media: list[str],
        *,
        auto_like: bool = False,
        excluded_post_keys: set[str] | None = None,
        claim_post: Callable[[str], bool] | None = None,
        release_post: Callable[[str], None] | None = None,
        recent_post_minutes: int | None = None,
        require_stable_post_key: bool = False,
    ) -> dict[str, Any]:
        reservation: dict[str, Any] = {"key": None, "submitted": False}

        def reserve(key):
            if claim_post is not None and not claim_post(key):
                return False
            reservation["key"] = key
            return True

        try:
            result = self._comment_impl(
                group, content, media, auto_like=auto_like,
                excluded_post_keys=excluded_post_keys, claim_post=reserve,
                recent_post_minutes=recent_post_minutes, reservation=reservation,
                require_stable_post_key=require_stable_post_key,
            )
            return result
        finally:
            # Enter can reach Facebook even if Selenium times out afterwards.
            # Retain that reservation so another account cannot submit again.
            if reservation["key"] and not reservation["submitted"] and release_post is not None:
                release_post(reservation["key"])

    def _comment_impl(
        self,
        group: GroupItem,
        content: str,
        media: list[str],
        *,
        auto_like: bool = False,
        excluded_post_keys: set[str] | None = None,
        claim_post: Callable[[str], bool] | None = None,
        recent_post_minutes: int | None = None,
        reservation: dict[str, Any] | None = None,
        require_stable_post_key: bool = False,
    ) -> dict[str, Any]:
        """Comment on the first visible post not already handled by this campaign."""
        from selenium.webdriver.common.by import By
        from selenium.webdriver.common.keys import Keys

        self._raise_if_cancelled()
        url = _group_url(group)
        if not url:
            raise ValueError("Link nhóm không hợp lệ")
        driver = self.driver
        driver.get(f"{url}?sorting_setting=CHRONOLOGICAL" if recent_post_minutes is not None else url)
        self._wait_until(
            lambda: driver.execute_script("return document.readyState") == "complete",
            25,
            "Facebook tải trang nhóm quá lâu",
        )
        if any(part in (driver.current_url or "").lower() for part in ("checkpoint", "/login", "two_step")):
            raise RuntimeError("Tài khoản bị đăng xuất hoặc checkpoint")
        self._dismiss_group_join_overlays()
        excluded_post_keys = {_canonical_post_key(key) for key in (excluded_post_keys or set())}
        observed_times: dict[str, float] = {}

        def post_key(candidate):
            permalink = self._extract_group_post_permalink(candidate, url)
            if permalink:
                return _canonical_post_key(permalink)
            # Visible like/comment counts change, so text fingerprints cannot
            # safely coordinate accounts. Require a stable parent post ID.
            for attr in ("data-ft", "data-store"):
                value = candidate.get_attribute(attr) or ""
                match = re.search(r'"(?:top_level_post_id|mf_story_key|story_fbid)"\s*:\s*"?(\d+)', value)
                if match:
                    return f"post:{match.group(1)}"
            if not require_stable_post_key:
                # The balanced strategy still supports DOMs without permalinks.
                # Hash message text only; reaction counts/editor text are mutable.
                message = driver.execute_script(
                    """
                    const root = arguments[0];
                    const messages = root.querySelectorAll('[data-ad-preview="message"],[data-ad-rendering-role="story_message"]');
                    return [...messages].filter(node => node.closest('[role="article"],article') === root)
                        .map(node => node.textContent).join('\\n');
                    """, candidate,
                ) or ""
                if not message:
                    lines = [line.strip() for line in (candidate.text or "").splitlines() if line.strip()]
                    message = "\n".join(line for line in lines[:8] if not re.fullmatch(
                        r"[\d\s.,]+|like|comment|share|thích|bình luận|chia sẻ|(?:\d+\s*)?(?:phút|giờ|minutes?|hours?)(?:\s*(?:ago|trước))?", line, re.I,
                    ))
                if message.strip():
                    normalized = " ".join(message.split())[:2000]
                    return f"{url}#message-{hashlib.sha256(normalized.encode('utf-8')).hexdigest()}"
            return ""

        def reveal_header_links(candidate):
            try:
                anchors = driver.execute_script(
                    """
                    const root = arguments[0];
                    const nodes = [...root.querySelectorAll('a[role="link"]')]
                      .filter(node => !node.closest('[role="article"]') || node.closest('[role="article"]') === root)
                      .slice(0, 2);
                    for (const el of nodes) {
                      el.dispatchEvent(new PointerEvent('pointerover', { bubbles: true }));
                      el.dispatchEvent(new PointerEvent('pointerenter', { bubbles: false }));
                      el.dispatchEvent(new MouseEvent('mouseover', { bubbles: true }));
                      el.dispatchEvent(new FocusEvent('focus', { bubbles: true }));
                    }
                    return nodes;
                    """,
                    candidate,
                ) or []
                if anchors:
                    try:
                        from selenium.webdriver.common.action_chains import ActionChains

                        for anchor in anchors[:2]:
                            ActionChains(driver).move_to_element(anchor).perform()
                    except Exception:
                        pass
                self.cancel.wait(0.15)
            except Exception:
                pass

        def candidate_timestamp(candidate, key):
            if key in observed_times:
                return observed_times[key]
            values = driver.execute_script(
                """
                const root = arguments[0];
                const nodes = root.querySelectorAll('time,abbr,[data-utime],a[href*="/posts/"],a[href*="/permalink/"],a[href*="story_fbid="],a[role="link"]');
                return [...nodes].filter(node => !node.closest('[role="article"]') || node.closest('[role="article"]') === root)
                    .slice(0, 25).flatMap(node => [
                        {value:node.getAttribute('data-utime'), explicit:true},
                        {value:node.getAttribute('datetime'), explicit:true},
                        {value:node.getAttribute('title'), explicit:false},
                        {value:node.getAttribute('aria-label'), explicit:false},
                        {value:node.textContent, explicit:false}
                    ]);
                """, candidate,
            ) or []
            now = datetime.now(timezone.utc)
            parsed = []
            for item in values:
                value = str(item.get("value") or "").strip()
                if not value:
                    continue
                if not item.get("explicit") and re.fullmatch(r"\d+(?:\.\d+)?", value):
                    continue
                stamp = post_timestamp(value, now)
                if stamp is not None:
                    parsed.append(stamp)
            # Timestamp attributes describe the parent post; ignore future clocks.
            stamp = max((value for value in parsed if value <= now.timestamp()), default=None)
            if stamp is not None:
                observed_times[key] = stamp
            return stamp

        def eligible(candidate):
            try:
                if driver.execute_script("return !!arguments[0].parentElement?.closest('[role=article], article');", candidate):
                    return False
                text = (candidate.text or "").lower()
                if any(marker in text for marker in ("turned off commenting", "comments are turned off", "đã tắt bình luận", "bình luận đã bị tắt")):
                    return False
                key = post_key(candidate)
                if not key and recent_post_minutes is not None:
                    reveal_header_links(candidate)
                    key = post_key(candidate)
                if not key or key in excluded_post_keys:
                    return False
                if recent_post_minutes is not None:
                    stamp = candidate_timestamp(candidate, key)
                    if stamp is None or not 0 <= time.time() - stamp <= recent_post_minutes * 60:
                        return False
                return True
            except Exception:
                return False

        article_xpath = "//div[@role='feed']//div[@role='article'] | //div[@role='article']"
        post_marker_xpath = (
            ".//a[contains(@href,'/posts/') or contains(@href,'/permalink/') or "
            "contains(@href,'story_fbid=')] | "
            ".//*[@role='button' and (contains(@aria-label,'Bình luận') or "
            "contains(@aria-label,'Comment') or normalize-space(.)='Bình luận' or "
            "normalize-space(.)='Comment')]"
        )
        public_comment_xpaths = (
            "//*[@aria-label='Write a public comment…']",
            "//*[starts-with(translate(normalize-space(@aria-label), "
            "'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), "
            "'write a public comment')]",
        )

        def find_public_comment_editor():
            for xpath in public_comment_xpaths:
                try:
                    editor = next(
                        (
                            item
                            for item in driver.find_elements(By.XPATH, xpath)
                            if self._is_visible(item)
                        ),
                        None,
                    )
                    if editor is not None:
                        return editor
                except Exception:
                    continue
            return None

        def find_first_article():
            public_comment_editor = find_public_comment_editor()
            if public_comment_editor is not None and recent_post_minutes is None:
                container = driver.execute_script(
                    "return arguments[0].closest('[role=article], article') || arguments[0];",
                    public_comment_editor,
                )
                if container is not None and eligible(container):
                    return container

            # Ưu tiên bài nằm trong feed. Facebook có thể bỏ permalink/nút
            # Bình luận khỏi DOM accessibility dù bài và ô comment vẫn hiển thị.
            feed_articles = [
                item
                for item in driver.find_elements(
                    By.XPATH, "//div[@role='feed']//div[@role='article']"
                )
                if self._is_displayed(item)
            ]
            if recent_post_minutes is not None:
                candidates = [item for item in feed_articles if eligible(item)]
                if candidates:
                    return max(candidates, key=lambda item: observed_times.get(post_key(item), 0))
            for item in feed_articles:
                try:
                    if eligible(item) and item.find_elements(By.XPATH, post_marker_xpath):
                        return item
                except Exception:
                    continue
            if feed_articles:
                return next((item for item in feed_articles if eligible(item)), None)

            visible = [item for item in driver.find_elements(By.XPATH, article_xpath) if self._is_displayed(item)]
            if recent_post_minutes is not None:
                candidates = [item for item in visible if eligible(item)]
                return max(candidates, key=lambda item: observed_times.get(post_key(item), 0), default=None)
            # role=article còn được Facebook dùng cho thẻ giới thiệu và một số khối
            # phụ. Chỉ lấy article có permalink hoặc điều khiển bình luận để lấy
            # đúng bài viết đầu tiên trong feed.
            for item in visible:
                try:
                    if eligible(item) and item.find_elements(By.XPATH, post_marker_xpath):
                        return item
                except Exception:
                    continue

            # Một số layout mới không gắn role=article/feed. Nếu ô public
            # comment đã render, dùng nó làm điểm neo để tiếp tục thao tác.
            try:
                editors = driver.find_elements(
                    By.XPATH,
                    "//*[@contenteditable='true' or @role='textbox' or self::textarea]",
                )
                for editor in editors:
                    if not self._is_visible(editor):
                        continue
                    labels = " ".join(
                        str(editor.get_attribute(attr) or "")
                        for attr in ("aria-label", "aria-placeholder", "placeholder", "data-placeholder")
                    ).lower()
                    if "comment" not in labels and "bình luận" not in labels:
                        continue
                    container = driver.execute_script(
                        "return arguments[0].closest('[role=article], article') || arguments[0];",
                        editor,
                    )
                    if container is not None and eligible(container):
                        return container
            except Exception:
                pass
            return None

        article = None
        render_deadline = time.monotonic() + 4
        while article is None:
            article = find_first_article()
            if article is not None or time.monotonic() >= render_deadline:
                break
            if self.cancel.wait(0.4):
                self._raise_if_cancelled()
        stagnant_scrolls = 0
        previous_count = 0
        max_scrolls = 2 if recent_post_minutes is not None else 10
        scroll_count = 0
        while True:
            if article is not None:
                selected_post_key = post_key(article)
                if claim_post is None or claim_post(selected_post_key):
                    break
                excluded_post_keys.add(selected_post_key)
                article = find_first_article()
                continue
            if scroll_count >= max_scrolls or stagnant_scrolls >= 2:
                return {"status": "SKIPPED", "message": "Không có bài viết hợp lệ, đủ mới và chưa được bình luận trong nhóm"}
            driver.execute_script("window.scrollBy(0, Math.max(window.innerHeight, 700));")
            if self.cancel.wait(0.6):
                self._raise_if_cancelled()
            article = find_first_article()
            count = len(driver.find_elements(By.XPATH, "//div[@role='feed']//div[@role='article']"))
            stagnant_scrolls = stagnant_scrolls + 1 if count <= previous_count else 0
            previous_count = count
            scroll_count += 1
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", article)
        self._raise_if_cancelled()

        permalink = self._extract_group_post_permalink(article, url)
        selected_post_key = post_key(article)

        if auto_like:
            try:
                like_xpath = (
                    ".//*[@role='button' and @aria-pressed='false' and "
                    "(@aria-label='Thích' or @aria-label='Like' or "
                    "starts-with(@aria-label,'Thích ') or starts-with(@aria-label,'Like '))]"
                )
                like_button = next(
                    (item for item in article.find_elements(By.XPATH, like_xpath) if item.is_displayed()),
                    None,
                )
                if like_button:
                    driver.execute_script("arguments[0].click()", like_button)
                    if self.cancel.wait(0.5):
                        self._raise_if_cancelled()
            except InterruptedError:
                raise
            except Exception:
                self.log("WARNING", f"[{self.account['uid']}] Không thể tự động thích bài đầu tiên")

        textbox_xpaths = (
            ".//*[@data-lexical-editor='true' and @role='textbox']",
            ".//*[@role='textbox' and (contains(@aria-label,'Viết bình luận') or "
            "contains(@aria-label,'Bình luận dưới tên') or contains(@aria-label,'Bình luận') or "
            "contains(@aria-label,'Write a comment') or contains(@aria-label,'Comment as') or "
            "contains(@aria-placeholder,'Bình luận') or contains(@aria-placeholder,'Comment'))]",
            ".//*[@role='textbox' and @contenteditable='true']",
            ".//*[@contenteditable='true' and @data-lexical-editor='true']",
            ".//form[contains(@action,'comment')]//*[@contenteditable='true']",
            ".//textarea[contains(@placeholder,'Bình luận') or contains(@placeholder,'comment') or "
            "contains(@aria-label,'Bình luận') or contains(@aria-label,'Comment')]",
        )

        def resolve_article():
            try:
                if self._is_displayed(article):
                    return article
            except Exception:
                pass
            try:
                return next(
                    (item for item in driver.find_elements(By.XPATH, article_xpath)
                     if self._is_displayed(item) and post_key(item) == selected_post_key),
                    None,
                )
            except Exception:
                return None

        def find_textbox():
            current_article = resolve_article()
            if current_article is None:
                return None
            public_comment_editor = find_public_comment_editor()
            if public_comment_editor is not None:
                container = driver.execute_script(
                    "return arguments[0].closest('[role=article], article');", public_comment_editor,
                )
                if container is None or container == current_article:
                    return public_comment_editor
            try:
                is_editor = (
                    current_article.get_attribute("contenteditable") == "true"
                    or current_article.get_attribute("role") == "textbox"
                )
                if is_editor and self._is_visible(current_article):
                    labels = " ".join(
                        str(current_article.get_attribute(attr) or "")
                        for attr in ("aria-label", "aria-placeholder", "placeholder", "data-placeholder")
                    ).lower()
                    if "comment" in labels or "bình luận" in labels:
                        return current_article
            except Exception:
                pass
            for textbox_xpath in textbox_xpaths:
                try:
                    textbox = next(
                        (item for item in current_article.find_elements(By.XPATH, textbox_xpath)
                         if self._is_visible(item)),
                        None,
                    )
                    if textbox is not None:
                        return textbox
                except Exception:
                    continue
            # Một số phiên bản Facebook render editor bình luận qua portal nên
            # textbox không còn là con trực tiếp của role=article.
            global_comment_xpath = (
                "//*[@role='textbox' and (contains(@aria-label,'Viết bình luận') or "
                "contains(@aria-label,'Bình luận dưới tên') or contains(@aria-label,'Write a comment') or "
            "contains(@aria-label,'public comment') or contains(@aria-label,'Public comment') or "
                "contains(@aria-label,'Comment as') or contains(@aria-placeholder,'Bình luận') or "
            "contains(@aria-placeholder,'Comment') or contains(@aria-placeholder,'comment'))] | "
                "//div[@role='dialog']//*[@data-lexical-editor='true' and (@role='textbox' or @contenteditable='true')] | "
                "//textarea[contains(@placeholder,'Bình luận') or contains(@placeholder,'comment')]"
            )
            try:
                global_textbox = next(
                    (item for item in driver.find_elements(By.XPATH, global_comment_xpath) if self._is_visible(item)),
                    None,
                )
                if global_textbox is not None:
                    container = driver.execute_script(
                        "return arguments[0].closest('[role=article], article');", global_textbox,
                    )
                    if container is None or container == current_article:
                        return global_textbox
            except Exception:
                pass
            # Fallback cho các biến thể DOM mới của Lexical Editor không còn
            # role=textbox hoặc aria-label như trước.
            try:
                return driver.execute_script(
                    """
                    const root = arguments[0];
                    const selectors = [
                      '[data-lexical-editor="true"][contenteditable="true"]',
                      '[role="textbox"][contenteditable="true"]',
                      '[role="textbox"][aria-placeholder]',
                      'form[action*="comment"] [contenteditable="true"]',
                      'textarea[placeholder]'
                    ];
                    for (const selector of selectors) {
                      const element = root.querySelector(selector);
                      if (element && element.getClientRects().length) return element;
                    }
                    return null;
                    """,
                    current_article,
                )
            except Exception:
                return None

        textbox = find_textbox()
        if textbox is None:
            article = resolve_article() or article
            comment_button_xpath = (
                ".//*[@role='button' and "
                "(contains(@aria-label,'Bình luận') or contains(@aria-label,'Comment') or "
                "contains(@aria-label,'Viết bình luận') or contains(@aria-label,'Write a comment') or "
                "contains(@aria-label,'Để lại bình luận') or normalize-space(.)='Bình luận' or "
                "normalize-space(.)='Comment')] | "
                ".//span[normalize-space(.)='Bình luận' or normalize-space(.)='Comment']"
                "/ancestor::*[@role='button'][1]"
            )
            button = next(
                (item for item in article.find_elements(By.XPATH, comment_button_xpath)
                 if item.is_displayed() and item.is_enabled()),
                None,
            )
            if button:
                driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", button)
                driver.execute_script("arguments[0].click()", button)
            try:
                textbox = self._wait_until(find_textbox, 4, "Không tìm thấy ô bình luận")
            except InterruptedError:
                raise
            except RuntimeError:
                return {"status": "SKIPPED", "message": "Bài viết đã tắt hoặc giới hạn bình luận", "post_key": selected_post_key}

        try:
            textbox.click()
        except Exception:
            # Popup chào mừng sau khi vừa tham gia nhóm có thể phủ lên editor
            # dù Selenium vẫn tìm thấy textbox phía sau lớp overlay.
            if not self._dismiss_group_join_overlays():
                self._dismiss_open_dialog()
            try:
                textbox = self._wait_until(
                    find_textbox,
                    5,
                    "Ô bình luận không còn khả dụng sau khi đóng popup",
                )
                driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", textbox)
                try:
                    textbox.click()
                except Exception:
                    driver.execute_script("arguments[0].click(); arguments[0].focus();", textbox)
            except Exception as exc:
                raise RuntimeError(
                    "Popup hoặc lớp phủ Facebook đang che ô bình luận, không thể thao tác"
                ) from exc
        def textbox_value(element) -> str:
            try:
                return str(
                    element.text
                    or element.get_attribute("textContent")
                    or element.get_attribute("value")
                    or ""
                ).strip()
            except Exception:
                return ""

        def replace_textbox_content(element) -> None:
            """Replace editor content once using keyboard events understood by Lexical."""
            try:
                element.click()
            except Exception:
                driver.execute_script("arguments[0].focus();", element)
            try:
                element.send_keys(Keys.CONTROL + "a")
                element.send_keys(Keys.BACKSPACE)
                element.send_keys(content)
            except Exception as exc:
                raise RuntimeError("Không thể nhập nội dung vào ô bình luận") from exc

        self._raise_if_cancelled()
        if content.strip():
            replace_textbox_content(textbox)
            if textbox_value(textbox) != content.strip():
                raise RuntimeError("Facebook không nhận nội dung bình luận")

        if media:
            media_paths: list[str] = []
            for item in media:
                try:
                    media_path = download_or_cache_media(item)
                except Exception:
                    media_path = Path(str(item)).expanduser().resolve()
                if not media_path.is_file():
                    raise RuntimeError(f"Tệp media không còn tồn tại: {media_path.name}")
                media_paths.append(str(media_path))

            media_button_xpath = (
                ".//*[@role='button' and ("
                "contains(translate(@aria-label,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'photo') or "
                "contains(translate(@aria-label,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'image') or "
                "contains(@aria-label,'ảnh') or contains(@aria-label,'Ảnh') or "
                "contains(translate(@aria-label,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'video'))]"
            )

            def find_comment_media_input(current_textbox, current_article):
                # Facebook thường đặt input ẩn cạnh editor, không phải lúc nào
                # cũng là con trực tiếp của role=article.
                try:
                    nearby_input = driver.execute_script(
                        """
                        let node = arguments[0];
                        for (let depth = 0; node && depth < 10; depth += 1, node = node.parentElement) {
                          const input = node.querySelector(
                            'input[type="file"][accept*="image"], input[type="file"][accept*="video"], input[type="file"]'
                          );
                          if (input) return input;
                        }
                        return null;
                        """,
                        current_textbox,
                    )
                    if nearby_input is not None:
                        return nearby_input
                except Exception:
                    pass
                try:
                    article_inputs = current_article.find_elements(By.XPATH, ".//input[@type='file']")
                    if article_inputs:
                        return article_inputs[-1]
                except Exception:
                    pass
                return None

            def upload_comment_media():
                current_article = resolve_article()
                if current_article is None:
                    return False
                current_textbox = find_textbox()
                if current_textbox is None:
                    return False
                media_input = find_comment_media_input(current_textbox, current_article)
                if media_input is None:
                    try:
                        media_button = next(
                            (
                                item
                                for item in current_article.find_elements(By.XPATH, media_button_xpath)
                                if self._is_visible(item)
                            ),
                            None,
                        )
                        if media_button is not None:
                            driver.execute_script("arguments[0].click();", media_button)
                            media_input = find_comment_media_input(current_textbox, current_article)
                    except Exception:
                        media_input = None
                if media_input is None:
                    return False
                try:
                    supports_multiple = media_input.get_attribute("multiple") is not None
                except Exception:
                    supports_multiple = False
                # Some Facebook comment editors accept exactly one attachment even
                # when the campaign selected several. Keep the comment running and
                # choose one of this turn's randomized media instead of always
                # favoring the first file in the campaign list.
                selected_paths = media_paths if supports_multiple else [random.choice(media_paths)]
                media_input.send_keys("\n".join(selected_paths))
                if len(selected_paths) < len(media_paths):
                    self.log(
                        "WARNING",
                        f"[{self.account['uid']}] Ô ảnh bình luận chỉ nhận một tệp; đã chọn ngẫu nhiên 1/{len(media_paths)} tệp: {Path(selected_paths[0]).name}. Bình luận vẫn tiếp tục.",
                    )
                return True

            self._wait_until(
                upload_comment_media,
                15,
                "Không tìm thấy vùng tải media của bình luận",
            )
            if self.cancel.wait(2 + min(len(media_paths) * 2, 8)):
                self._raise_if_cancelled()

        self._raise_if_cancelled()
        previous_comment_count = len(article.find_elements(By.XPATH, ".//div[@role='article']")) if not content.strip() else 0
        textbox = self._wait_until(
            find_textbox,
            10,
            "Ô bình luận không còn khả dụng trước khi gửi",
        )
        if content.strip() and textbox_value(textbox) != content.strip():
            replace_textbox_content(textbox)
        if reservation is not None:
            reservation["submitted"] = True
        textbox.send_keys(Keys.ENTER)

        def comment_submitted():
            if not content.strip():
                current_article = resolve_article()
                return bool(current_article and len(current_article.find_elements(By.XPATH, ".//div[@role='article']")) > previous_comment_count)
            try:
                value = textbox_value(textbox)
                if not value:
                    return True
            except Exception:
                return True
            try:
                current_article = resolve_article()
                return bool(current_article and content.strip() in (current_article.text or ""))
            except Exception:
                return False

        self._wait_until(comment_submitted, 25, "Facebook chưa xác nhận bình luận")
        page_text = (driver.find_element(By.TAG_NAME, "body").text or "").lower()
        blocked = ("tạm thời bị chặn", "temporarily blocked", "giới hạn tần suất", "try again later")
        if any(message in page_text for message in blocked):
            raise RuntimeError("Facebook đang giới hạn thao tác bình luận của tài khoản")

        current_article = resolve_article() or article
        permalink = self._extract_group_post_permalink(current_article, url) or permalink
        if self._comment_is_pending(current_article, content):
            return {
                "status": "PENDING_APPROVAL",
                "message": "Bình luận đang chờ quản trị viên duyệt; chưa có link trực tiếp",
                "result_url": permalink,
                "post_key": selected_post_key,
            }
        comment_link = self._extract_comment_share_link(current_article, content)
        if not comment_link and self._comment_is_pending(resolve_article() or article, content):
            return {
                "status": "PENDING_APPROVAL",
                "message": "Bình luận đang chờ quản trị viên duyệt; chưa có link trực tiếp",
                "result_url": self._extract_group_post_permalink(resolve_article() or article, url) or permalink,
                "post_key": selected_post_key,
            }
        if not comment_link:
            self.log("WARNING", f"[{self.account['uid']}] Đã gửi bình luận nhưng chưa lấy được link trực tiếp")
        return {
            "status": "SUCCESS",
            "message": "Bình luận bài viết thành công",
            "result_url": comment_link or permalink or url,
            "comment_link_captured": bool(comment_link),
            "post_key": selected_post_key,
        }

    def _extract_group_post_permalink(self, anchor, group_url: str) -> str | None:
        """Find the parent post URL near a comment editor or comment article."""
        from urllib.parse import parse_qs, urlsplit

        group_match = re.search(r"/groups/([^/?#]+)", group_url)
        if not group_match:
            return None
        group_id = group_match.group(1)

        def normalize(href: str) -> str | None:
            try:
                parsed = urlsplit(href)
                if (parsed.hostname or "").lower() not in {"facebook.com", "www.facebook.com", "web.facebook.com"}:
                    return None
                match = re.search(rf"/groups/{re.escape(group_id)}/(posts|permalink)/(\d+)", parsed.path)
                if match:
                    return f"https://www.facebook.com/groups/{group_id}/{match.group(1)}/{match.group(2)}/"
                query = parse_qs(parsed.query)
                post_id = (query.get("story_fbid") or query.get("multi_permalinks") or [""])[0]
                if not post_id:
                    photo_set = (query.get("set") or [""])[0]
                    post_id = photo_set.removeprefix("gm.") if photo_set.startswith("gm.") else ""
                if post_id.isdigit():
                    return f"https://www.facebook.com/groups/{group_id}/posts/{post_id}/"
            except Exception:
                pass
            return None

        try:
            candidates = self.driver.execute_script(
                """
                let node = arguments[0];
                for (let depth = 0; node && depth < 32; depth++, node = node.parentElement) {
                  const links = [...node.querySelectorAll('a[href]')].map(link => link.href)
                    .filter(href => /\\/(posts|permalink)\\/|story_fbid=|multi_permalinks=|set=gm\\./.test(href));
                  if (links.length) return links;
                  if (node.matches('main, body, [role="feed"]')) break;
                }
                return [];
                """,
                anchor,
            ) or []
            return next((url for href in candidates if (url := normalize(href))), None)
        except Exception:
            return None

    def _comment_is_pending(self, root_article, content: str) -> bool:
        """Recognize a submitted comment awaiting group moderation."""
        try:
            return bool(self.driver.execute_script(
                """
                const roots = [arguments[0], document].filter(Boolean);
                const expected = String(arguments[1] || '').replace(/\\s+/g, ' ').trim();
                if (!expected) return false;
                const pending = /\\bPending\\b|đang chờ|chờ phê duyệt|awaiting approval/i;
                for (const root of roots) {
                  for (const node of root.querySelectorAll('div, span, p')) {
                    if (!node.getClientRects().length) continue;
                    if (String(node.innerText || '').replace(/\\s+/g, ' ').trim() !== expected) continue;
                    let parent = node.parentElement;
                    for (let depth = 0; parent && depth < 7; depth++, parent = parent.parentElement) {
                      const text = String(parent.innerText || '').replace(/\\s+/g, ' ').trim();
                      if (text.length > 350) break;
                      if (pending.test(text)) return true;
                    }
                  }
                }
                return false;
                """,
                root_article,
                content,
            ))
        except Exception:
            return False

    def _extract_comment_share_link(self, root_article, content: str) -> str | None:
        """Get the new comment's link through Share, with its timestamp as fallback."""
        from selenium.webdriver.common.by import By
        from urllib.parse import parse_qs, urlsplit

        driver = self.driver
        content_marker = " ".join(content.split()).casefold()
        account_uid = str(self.account.get("uid") or "")
        share_xpath = (
            ".//*[@role='button' and ("
            "normalize-space(.)='Share' or normalize-space(.)='Chia sẻ' or "
            "@aria-label='Share' or @aria-label='Chia sẻ')]"
        )
        copy_link_xpath = (
            "//*[@role='menuitem' or @role='button']["
            "normalize-space(.)='Copy link' or normalize-space(.)='Sao chép liên kết' or "
            "normalize-space(.)='Chia sẻ liên kết' or "
            ".//*[normalize-space(.)='Copy link' or normalize-space(.)='Sao chép liên kết' or "
            "normalize-space(.)='Chia sẻ liên kết']]"
        )

        def comment_url(value):
            """Keep only a Facebook comment URL, without tracking parameters."""
            try:
                parsed = urlsplit(str(value or "").strip())
                comment_id = parse_qs(parsed.query).get("comment_id", [""])[0]
                if (parsed.hostname or "").lower() not in {"facebook.com", "www.facebook.com", "web.facebook.com"}:
                    return None
                if not comment_id.isdigit() or not re.search(r"/groups/[^/]+/(posts|permalink)/[^/]+", parsed.path):
                    return None
                return f"https://www.facebook.com{parsed.path}?comment_id={comment_id}"
            except Exception:
                return None

        def find_comment():
            for scope in (root_article, driver):
                try:
                    comment_nodes = scope.find_elements(By.XPATH, ".//div[@role='article']")
                except Exception:
                    continue
                # Prefer comments inside the target post before searching the page.
                for node in reversed(comment_nodes):
                    try:
                        if not self._is_displayed(node):
                            continue
                        node_text = " ".join((node.text or "").split()).casefold()
                        if content_marker and content_marker not in node_text:
                            continue
                        author_links = node.find_elements(By.XPATH, ".//a[@href]")
                        if account_uid and author_links and not any(
                            f"/user/{account_uid}/" in str(link.get_attribute("href") or "")
                            or f"profile.php?id={account_uid}" in str(link.get_attribute("href") or "")
                            for link in author_links
                        ):
                            continue
                        permalink = next(
                            (url for link in author_links if (url := comment_url(link.get_attribute("href")))),
                            None,
                        )
                        share_button = next(
                            (button for button in node.find_elements(By.XPATH, share_xpath) if self._is_displayed(button)),
                            None,
                        )
                        if share_button or permalink:
                            return share_button, permalink
                    except Exception:
                        continue
            return None

        try:
            found = None
            deadline = time.monotonic() + 6.0
            while time.monotonic() < deadline:
                self._raise_if_cancelled()
                found = find_comment()
                if found is not None:
                    break
                if self.cancel.wait(0.35):
                    self._raise_if_cancelled()

            if found is None:
                return None
            share_btn, timestamp_url = found
            if share_btn is None:
                return timestamp_url

            # Cài hook JS bắt dữ liệu clipboard ngay trước khi ấn Copy link (an toàn đa luồng)
            driver.execute_script(
                """
                window.__fbCopiedCommentLink = null;
                if (!window.__fbCopyHooked) {
                  if (navigator.clipboard && navigator.clipboard.writeText) {
                    const origWriteText = navigator.clipboard.writeText.bind(navigator.clipboard);
                    navigator.clipboard.writeText = async function(text) {
                      window.__fbCopiedCommentLink = String(text || '');
                      try { return await origWriteText(text); } catch (e) { return; }
                    };
                  }
                  if (document.execCommand) {
                    const origExec = document.execCommand.bind(document);
                    document.execCommand = function(cmd, ...args) {
                      if (String(cmd).toLowerCase() === 'copy') {
                        const active = document.activeElement;
                        const sel = (window.getSelection && window.getSelection().toString()) || '';
                        const val = (active && typeof active.value === 'string') ? active.value : '';
                        if (sel || val) window.__fbCopiedCommentLink = sel || val;
                      }
                      return origExec(cmd, ...args);
                    };
                  }
                  window.__fbCopyHooked = true;
                }
                """
            )

            driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", share_btn)
            driver.execute_script("arguments[0].click();", share_btn)

            copy_btn = None
            menu_deadline = time.monotonic() + 4.0
            while time.monotonic() < menu_deadline:
                self._raise_if_cancelled()
                candidates = driver.find_elements(By.XPATH, copy_link_xpath)
                copy_btn = next((item for item in candidates if self._is_displayed(item)), None)
                if copy_btn is not None:
                    break
                if self.cancel.wait(0.25):
                    self._raise_if_cancelled()

            if copy_btn is None:
                return timestamp_url

            driver.execute_script("arguments[0].click();", copy_btn)

            copy_deadline = time.monotonic() + 2.0
            while time.monotonic() < copy_deadline:
                self._raise_if_cancelled()
                copied = driver.execute_script("return window.__fbCopiedCommentLink;")
                copied_url = comment_url(copied)
                if copied_url and (not timestamp_url or copied_url == timestamp_url):
                    return copied_url
                if self.cancel.wait(0.15):
                    self._raise_if_cancelled()
        except InterruptedError:
            raise
        except Exception:
            return locals().get("timestamp_url")
        return timestamp_url


class CampaignManager:
    def __init__(self, poster_factory=FacebookGroupPoster, persistence=None):
        if persistence is None:
            from .cloud_history import cloud_history

            persistence = cloud_history
        self.poster_factory = poster_factory
        self.persistence = persistence
        self.jobs: dict[str, CampaignJob] = {}
        self.active_by_owner: dict[str | None, str] = {}
        self.lock = threading.RLock()
        self.daily_group_batches: dict[tuple[Any, ...], list[list[GroupItem]]] = {}

    def _daily_rotations(self, owner, uids, groups, schedule_times):
        """Keep one balanced partition per owner/account/group set for today."""
        plans = []
        slots_per_day: dict[str, int] = {}
        canonical_groups = tuple(sorted(_group_url(group) for group in groups))
        today = datetime.now().date().isoformat()
        with self.lock:
            # Only retain today's partition cache; a new day or process starts fresh.
            self.daily_group_batches = {key: value for key, value in self.daily_group_batches.items() if key[1] == today}
            for _target in schedule_times:
                day = today
                cache_key = (owner, day, tuple(uids), canonical_groups)
                batches = self.daily_group_batches.get(cache_key)
                if batches is None:
                    initial = plan_group_rotations(uids, groups, 1)[0]
                    batches = [initial[uid] for uid in uids]
                    self.daily_group_batches[cache_key] = batches
                # Rebind cached URLs to this campaign's latest group metadata.
                by_url = {_group_url(group): group for group in groups}
                slot = slots_per_day.get(day, 0)
                plans.append({uid: [by_url[_group_url(group)] for group in batches[(index + slot) % len(uids)]] for index, uid in enumerate(uids)})
                slots_per_day[day] = slot + 1
        return plans

    def start(self, payload: dict[str, Any], owner: str | None) -> dict[str, Any]:
        if isinstance(payload.get("settings"), dict) and "schedule_date" in payload["settings"]:
            cleaned_settings = dict(payload["settings"])
            cleaned_settings.pop("schedule_date", None)
            payload = {**payload, "settings": cleaned_settings}
        if str(payload.get("action_type") or "POST").upper() == "COMMENT":
            settings = dict(payload.get("settings") or {})
            mode, minutes = comment_routing_settings(settings)
            count = comment_target_count(settings)
            payload = {**payload, "settings": {**settings, "comment_routing_mode": mode, "recent_post_minutes": minutes, "comments_per_group": count}}
        parsed_schedule = _extract_schedule_times(payload.get("settings"), today_only=True)
        now_utc = datetime.now(timezone.utc)
        is_future_scheduled = bool(
            parsed_schedule and parsed_schedule[0].astimezone(timezone.utc) > now_utc
        )
        with self.lock:
            terminal_ids = [job_id for job_id, item in self.jobs.items() if item.status in TERMINAL_STATES]
            for stale_id in terminal_ids[:-100]:
                self.jobs.pop(stale_id, None)
            executing_count = sum(
                1 for item in self.jobs.values()
                if item.owner == owner and item.status in EXECUTING_STATES
            )
            if not is_future_scheduled and executing_count >= MAX_CONCURRENT_GROUP_CAMPAIGNS:
                raise RuntimeError(f"Mỗi tài khoản chỉ được chạy tối đa {MAX_CONCURRENT_GROUP_CAMPAIGNS} chiến dịch nhóm đồng thời")
            job = CampaignJob(
                id=str(uuid.uuid4()),
                owner=owner,
                payload=payload,
                status="SCHEDULED" if is_future_scheduled else "QUEUED",
                next_run_at=parsed_schedule[0].isoformat(timespec="seconds") if is_future_scheduled else None,
            )
            self.jobs[job.id] = job
            self.active_by_owner[owner] = job.id
        job.log(
            "INFO",
            f"Đã tiếp nhận chiến dịch: {len(payload.get('account_uids') or [])} tài khoản, "
            f"{len(payload.get('groups') or [])} nhóm.",
        )
        try:
            self._initialize_persistence(job)
            if is_future_scheduled:
                self._sync_run(job)
        except Exception:
            with self.lock:
                self.jobs.pop(job.id, None)
                if self.active_by_owner.get(owner) == job.id:
                    self.active_by_owner.pop(owner, None)
            raise
        accepted = job.public()
        threading.Thread(target=self._run, args=(job,), name=f"group-campaign-{job.id[:8]}", daemon=True).start()
        return accepted

    def get(self, job_id: str, owner: str | None) -> dict[str, Any] | None:
        with self.lock:
            job = self.jobs.get(job_id)
        return job.public() if job and job.owner == owner else None

    def current(self, owner: str | None) -> dict[str, Any] | None:
        with self.lock:
            preferred_id = self.active_by_owner.get(owner)
            preferred = self.jobs.get(preferred_id) if preferred_id else None
            if preferred and preferred.owner == owner and preferred.status in EXECUTING_STATES:
                return preferred.public()
            for item in self.jobs.values():
                if item.owner == owner and item.status in EXECUTING_STATES:
                    return item.public()
            if preferred and preferred.owner == owner:
                return preferred.public()
            for item in self.jobs.values():
                if item.owner == owner and item.status == "SCHEDULED":
                    return item.public()
        return None

    def active(self, owner: str | None) -> list[dict[str, Any]]:
        with self.lock:
            items = [
                item for item in self.jobs.values()
                if item.owner == owner and (item.status in EXECUTING_STATES or item.status == "SCHEDULED")
            ]
        items.sort(key=lambda item: item.started_at or "")
        return [item.public() for item in items]

    def list_scheduled(self, owner: str | None) -> list[dict[str, Any]]:
        with self.lock:
            scheduled = [
                job
                for job in self.jobs.values()
                if job.owner == owner and job.status == "SCHEDULED"
            ]
        items = [job.public() for job in scheduled]
        items.sort(key=lambda item: item.get("next_run_at") or "")
        return items

    def stop(self, job_id: str, owner: str | None) -> dict[str, Any] | None:
        with self.lock:
            job = self.jobs.get(job_id)
        if not job or job.owner != owner:
            return None
        if job.status not in TERMINAL_STATES:
            was_scheduled = job.status == "SCHEDULED"
            job.cancel.set()
            job.resume_event.set()
            with job.lock:
                job.status = "STOPPING"
                job.next_run_at = None
            self._sync_run(job)
            job.log(
                "WARNING",
                "Đang hủy lịch hẹn chiến dịch" if was_scheduled else "Đang dừng chiến dịch sau thao tác hiện tại",
            )
        return job.public()

    def pause(self, job_id: str, owner: str | None) -> dict[str, Any] | None:
        with self.lock:
            job = self.jobs.get(job_id)
        if not job or job.owner != owner:
            return None
        with job.lock:
            if job.status != "RUNNING":
                return job.public()
            job.status = "PAUSED"
            job.paused_at = time.monotonic()
            job.resume_event.clear()
        job.log("WARNING", "Chiến dịch đã tạm dừng sau thao tác hiện tại")
        self._sync_run(job)
        return job.public()

    def resume(self, job_id: str, owner: str | None) -> dict[str, Any] | None:
        with self.lock:
            job = self.jobs.get(job_id)
        if not job or job.owner != owner:
            return None
        with job.lock:
            if job.status != "PAUSED":
                return job.public()
            if job.paused_at is not None:
                job.paused_seconds += max(0.0, time.monotonic() - job.paused_at)
                job.paused_at = None
            job.status = "RUNNING"
            job.resume_event.set()
        job.log("INFO", "Chiến dịch tiếp tục chạy")
        self._sync_run(job)
        return job.public()

    def recover_scheduled_runs(self) -> int:
        """Restore future scheduled runs persisted in PostgreSQL after restart."""
        loader = getattr(self.persistence, "load_pending_scheduled_runs", None)
        if not callable(loader):
            return 0
        pending = loader() or []
        now_utc = datetime.now(timezone.utc)
        recovered = 0
        for row in pending:
            run_id = str(row.get("run_id") or "").strip()
            if not run_id:
                continue
            with self.lock:
                if run_id in self.jobs:
                    continue
            config = dict(row.get("config_json") or {})
            settings = dict(config.get("settings") or {})
            settings.pop("schedule_date", None)
            try:
                parsed_times = _extract_schedule_times(settings)
            except ValueError:
                continue
            remaining = [
                dt
                for dt in parsed_times
                if dt.astimezone(timezone.utc) > now_utc and dt.date() == datetime.now(dt.tzinfo).date()
            ]
            if not remaining:
                try:
                    finisher = getattr(self.persistence, "mark_run_finished", None)
                    finished_iso = now_utc.isoformat(timespec="seconds")
                    if callable(finisher):
                        finisher(run_id, status="FAILED", finished_at=finished_iso)
                    else:
                        self.persistence.update_run(
                            run_id,
                            status="FAILED",
                            finished_at=finished_iso,
                        )
                except Exception:
                    logger.warning("Cannot finalize expired Module 7 run %s", run_id, exc_info=True)
                continue
            settings["schedule_times"] = [dt.isoformat(timespec="seconds") for dt in remaining]
            settings.pop("schedule_at", None)
            config["settings"] = settings
            owner = row.get("owner_key") or None
            started_raw = row.get("started_at")
            started_iso = started_raw.isoformat() if hasattr(started_raw, "isoformat") else started_raw
            job = CampaignJob(
                id=run_id,
                owner=owner,
                payload=config,
                status="SCHEDULED",
                campaign_id=row.get("campaign_id"),
                run_number=int(row.get("run_number") or 1),
                started_at=started_iso,
                next_run_at=remaining[0].isoformat(timespec="seconds"),
            )
            register = getattr(self.persistence, "register_recovered_run", None)
            if callable(register):
                register(
                    run_id=job.id,
                    campaign_id=job.campaign_id,
                    run_number=job.run_number,
                    owner=owner,
                    campaign_name=str(row.get("campaign_name") or config.get("name") or "").strip(),
                    action_type=str(row.get("action_type") or config.get("action_type") or "POST").upper(),
                    config=config,
                    started_at=started_iso,
                )
            with self.lock:
                if run_id in self.jobs:
                    continue
                self.jobs[run_id] = job
                self.active_by_owner.setdefault(owner, job.id)
            job.log(
                "INFO",
                f"Đã khôi phục lịch hẹn sau khi khởi động lại ({len(remaining)} khung giờ sắp tới)",
            )
            threading.Thread(
                target=self._run,
                args=(job,),
                name=f"group-campaign-recover-{job.id[:8]}",
                daemon=True,
            ).start()
            recovered += 1
        return recovered

    @staticmethod
    def _load_accounts(uids: list[str], owner: str | None) -> dict[str, dict[str, Any]]:
        from modules.module_02_account_manager.database.connection import SessionLocal
        from modules.module_02_account_manager.database.repository import AccountRepository
        with owner_scope(owner), SessionLocal() as session:
            result = {}
            for uid in uids:
                account = AccountRepository.get_by_uid(session, uid)
                if account:
                    result[uid] = {
                        "id": account.id, "uid": account.uid, "profile_name": account.profile_name,
                        "password": account.password,
                        "two_fa": account.two_fa, "cookie": account.cookie, "proxy": account.proxy,
                    }
            return result

    @staticmethod
    def _wait(cancel: threading.Event, seconds: float) -> bool:
        return cancel.wait(max(0, seconds))

    @staticmethod
    def _wait_for_resume(job: CampaignJob) -> bool:
        while not job.resume_event.wait(0.25):
            if job.cancel.is_set():
                return False
        return not job.cancel.is_set()

    def _wait_job(self, job: CampaignJob, seconds: float) -> bool:
        if not self._wait_for_resume(job):
            return True
        if self._wait is not CampaignManager._wait:
            return bool(self._wait(job.cancel, max(0.0, seconds)))
        remaining = max(0.0, seconds)
        while remaining > 0:
            if not self._wait_for_resume(job):
                return True
            started = time.monotonic()
            if job.cancel.wait(min(remaining, 0.25)):
                return True
            remaining -= time.monotonic() - started
        return not self._wait_for_resume(job)

    def _initialize_persistence(self, job: CampaignJob) -> None:

        action_type = str(job.payload.get("action_type") or "POST").upper()
        campaign_name = str(
            job.payload.get("name")
            or job.payload.get("campaign_name")
            or f"{action_type} {job.id}"
        )[:200]
        campaign_id, run_number = self.persistence.initialize_run(
            run_id=job.id,
            requested_campaign_id=job.payload.get("campaign_id"),
            owner=job.owner,
            campaign_name=campaign_name,
            description=job.payload.get("description"),
            action_type=action_type,
            config=_safe_config(job.payload),
        )
        job.campaign_id = campaign_id
        job.run_number = run_number

    def _sync_run(self, job: CampaignJob, config: dict[str, Any] | None = None) -> None:
        self.persistence.update_run(
            job.id,
            status=job.status,
            total_planned=job.total,
            total_success=job.success,
            total_failed=job.failed,
            total_skipped=job.skipped,
            started_at=job.started_at,
            finished_at=job.finished_at,
            config=config,
        )

    def _run(self, job: CampaignJob) -> None:
        payload = job.payload
        settings = payload.get("settings") or {}
        try:
            job.log("INFO", "Đang kiểm tra tài khoản và chuẩn bị các phiên Chrome...")
            uids = list(dict.fromkeys(str(uid) for uid in payload.get("account_uids") or [] if uid))
            accounts = self._load_accounts(uids, job.owner)
            missing = [uid for uid in uids if uid not in accounts]
            if missing:
                raise ValueError(f"Không tìm thấy hoặc không có quyền với tài khoản: {', '.join(missing)}")
            groups = [g for g in payload.get("groups") or [] if _group_url(g)]
            posts = [html_to_facebook_text(p) for p in payload.get("posts") or []]
            posts = [p for p in posts if p]
            if not accounts or not groups or (not posts and not payload.get("media")):
                raise ValueError("Chiến dịch cần tài khoản, nhóm và nội dung hoặc ảnh/video")

            schedule_times = _extract_schedule_times(settings)
            if not schedule_times:
                schedule_times = [None]

            action_type = str(payload.get("action_type") or "POST").upper()
            comments_per_group = comment_target_count(settings) if action_type == "COMMENT" else 1
            routing_mode = comment_routing_settings(settings)[0] if action_type == "COMMENT" else str(settings.get("post_routing_mode") or "balanced_rotation")
            if action_type == "POST" and routing_mode not in {"balanced_rotation", "shared_dedupe"}:
                routing_mode = "balanced_rotation"
            if action_type == "COMMENT" and routing_mode == "shared_dedupe":
                slot_plans = []
                for _ in schedule_times:
                    plan = {}
                    for uid in uids:
                        assigned = list(groups)
                        random.shuffle(assigned)
                        plan[uid] = assigned
                    slot_plans.append(plan)
            elif action_type == "COMMENT" and routing_mode == "balanced_rotation":
                slot_plans = self._daily_rotations(job.owner, uids, groups, schedule_times)
            elif action_type == "POST" and routing_mode == "shared_dedupe":
                slot_plans = []
                for _ in schedule_times:
                    plan = {}
                    for uid in uids:
                        assigned = list(groups)
                        random.shuffle(assigned)
                        plan[uid] = assigned
                    slot_plans.append(plan)
            else:
                slot_plans = plan_group_rotations(uids, groups, len(schedule_times))
            group_visits = sum(len(items) for plan in slot_plans for items in plan.values())
            job.total = group_visits * comments_per_group
            job.total_steps = group_visits * (1 + comments_per_group)
            self._sync_run(job)
            action_label = "bình luận" if action_type == "COMMENT" else "đăng bài"
            requested_threads = min(MAX_THREADS, max(MIN_THREADS, int(settings.get("threads") or DEFAULT_THREADS)))

            phase_min_key = "comment_phase_min" if action_type == "COMMENT" else "post_phase_min"
            phase_max_key = "comment_phase_max" if action_type == "COMMENT" else "post_phase_max"

            def run_account(
                uid: str,
                items: list[dict[str, Any]],
                slot_started_at: float,
                slot_paused_baseline: float,
                phase_delay: int,
            ) -> None:
                if not self._wait_for_resume(job):
                    return
                if phase_delay:
                    paused_delta = max(0.0, job.active_paused_seconds() - slot_paused_baseline)
                    active_elapsed = (time.monotonic() - slot_started_at) - paused_delta
                    remaining_phase = max(0.0, phase_delay - active_elapsed)
                    if remaining_phase >= 0.5:
                        job.log("INFO", f"[{uid}] Khởi chạy sau {int(round(remaining_phase))} giây theo cấu hình lệch pha")
                        if self._wait_job(job, remaining_phase):
                            return
                job.log("INFO", f"[{uid}] Bắt đầu xử lý {len(items)} nhóm")
                try:
                    self._run_account(job, accounts[uid], items)
                except InterruptedError:
                    return
                except Exception as exc:
                    job.log("ERROR", f"[{uid}] {_friendly_automation_error(exc)['message']}")
                finally:
                    if not job.cancel.is_set():
                        job.log("SUCCESS", f"[{uid}] Đã xử lý xong")

            for slot_number, target in enumerate(schedule_times, start=1):
                if not self._wait_for_resume(job):
                    raise InterruptedError()
                if target is not None:
                    seconds = (target - datetime.now(target.tzinfo)).total_seconds()
                    if seconds > 0:
                        with job.lock:
                            job.status = "SCHEDULED"
                            job.next_run_at = target.isoformat(timespec="seconds")
                        self._sync_run(job)
                        job.log("INFO", f"Khung giờ {slot_number}/{len(schedule_times)}: chờ đến {target.strftime('%d/%m/%Y %H:%M')}")
                        while seconds > 0:
                            if self._wait_job(job, min(seconds, 60)):
                                raise InterruptedError()
                            seconds = (target - datetime.now(target.tzinfo)).total_seconds()

                notified_wait = False
                while True:
                    if not self._wait_for_resume(job):
                        raise InterruptedError()
                    with self.lock:
                        has_executing = any(
                            other.id != job.id and other.owner == job.owner and other.status in EXECUTING_STATES
                            for other in self.jobs.values()
                        )
                        if not has_executing:
                            if job.status != "PAUSED":
                                job.status = "RUNNING"
                                job.next_run_at = None
                                if not job.started_at:
                                    job.started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
                                self.active_by_owner[job.owner] = job.id
                            break
                    if not notified_wait:
                        job.log(
                            "INFO",
                            "Đã đến giờ hẹn nhưng đang có chiến dịch khác chạy, sẽ tự động chạy ngay sau khi chiến dịch hiện tại xong.",
                        )
                        self._sync_run(job)
                        notified_wait = True
                    if self._wait_job(job, 2):
                        raise InterruptedError()
                self._sync_run(job)
                per_account = {uid: items for uid, items in slot_plans[slot_number - 1].items() if items}
                worker_count = min(requested_threads, len(per_account))
                queued_count = max(0, len(per_account) - worker_count)
                queue_note = (
                    f" ({queued_count} tài khoản xếp hàng đợi chạy ngay khi có luồng trống)"
                    if queued_count
                    else ""
                )
                job.log(
                    "INFO",
                    f"Bắt đầu khung giờ {slot_number}/{len(schedule_times)} với {worker_count} luồng Chrome song song{queue_note}; "
                    + (({
                        "balanced_rotation": "các lô nhóm chia đều được xoay vòng giữa tài khoản",
                        "shared_dedupe": "mỗi tài khoản đăng vào toàn bộ nhóm theo thứ tự riêng",
                    } if action_type == "POST" else {
                        "balanced_rotation": "các lô nhóm chia đều được xoay vòng giữa tài khoản",
                        "shared_dedupe": "mỗi tài khoản chạy toàn bộ nhóm theo thứ tự riêng; các bài đang/đã bình luận được khóa chung",
                        "recent_first": "chia nhóm để phủ nhanh, tối đa một bài mới hợp lệ mỗi nhóm",
                    })[routing_mode]),
                )
                slot_phase_delays: dict[str, int] = {}
                if len(per_account) > 1 and phase_min_key in settings and phase_max_key in settings:
                    phase_min = max(0, min(3600, int(settings.get(phase_min_key) or 0)))
                    phase_max = max(phase_min, min(3600, int(settings.get(phase_max_key) or phase_min)))
                    elapsed = 0
                    for uid in per_account:
                        slot_phase_delays[uid] = elapsed
                        elapsed += random.randint(phase_min, phase_max)
                slot_paused_baseline = job.active_paused_seconds()
                slot_started_at = time.monotonic()
                with ThreadPoolExecutor(
                    max_workers=worker_count,
                    thread_name_prefix=f"group-chrome-{job.id[:8]}",
                ) as executor:
                    futures = [
                        executor.submit(
                            run_account,
                            uid,
                            items,
                            slot_started_at,
                            slot_paused_baseline,
                            slot_phase_delays.get(uid, 0),
                        )
                        for uid, items in per_account.items()
                    ]
                    for future in as_completed(futures):
                        future.result()

            if job.cancel.is_set():
                job.status = "STOPPED"
                job.message = "Chiến dịch đã dừng theo yêu cầu"
                job.log("WARNING", "Chiến dịch đã dừng theo yêu cầu")
            elif (
                action_type == "COMMENT"
                and routing_mode == "recent_first"
                and job.failed == 0
                and job.pending_actions == 0
                and job.skipped > 0
            ):
                job.status = "COMPLETED"
                job.message = (
                    f"Đã bình luận thành công {job.success}/{job.total} lượt "
                    f"(bỏ qua {job.skipped} nhóm không có bài mới hợp lệ)"
                )
                job.log(
                    "SUCCESS",
                    f"Chiến dịch đã hoàn thành: {job.success}/{job.total} lượt bình luận thành công, "
                    f"bỏ qua {job.skipped} nhóm không có bài mới hợp lệ.",
                )
            elif (job.failed or job.skipped) and job.success:
                job.status = "FAILED"
                job.message = f"Thất bại một phần: {job.success} thành công, {job.pending_actions} chờ duyệt, {job.failed} thất bại"
                job.log("WARNING", job.message)
            elif job.failed:
                job.status = "FAILED"
                job.message = f"Chiến dịch thất bại ({job.failed}/{job.total} lượt)"
                job.log("ERROR", f"Chiến dịch kết thúc: {job.message}")
            elif job.skipped:
                job.status = "FAILED"
                job.message = f"Chưa hoàn tất: {job.pending_actions} lượt chờ duyệt, {job.skipped - job.pending_actions} lượt bỏ qua"
                job.log("WARNING", job.message)
            else:
                job.status = "COMPLETED"
                job.message = f"Đã {action_label} thành công {job.success}/{job.total} lượt"
                job.log("SUCCESS", f"Chiến dịch đã hoàn thành thành công! Tổng cộng {job.success}/{job.total} lượt {action_label}.")
        except InterruptedError:
            job.status = "STOPPED"
            job.message = "Chiến dịch đã dừng theo yêu cầu"
        except Exception as exc:
            job.status = "FAILED"
            job.log("ERROR", _friendly_automation_error(exc)["message"])
        finally:
            job.finished_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
            self._persist_final_results(job)

    def _run_account(self, job: CampaignJob, account: AccountItem, groups: list[dict[str, Any]]) -> None:
        settings = job.payload.get("settings") or {}
        posts = [html_to_facebook_text(p) for p in job.payload.get("posts") or [] if html_to_facebook_text(p)]
        media_pool = list(job.payload.get("media") or [])
        delay_min = max(0, int(settings.get("delay_min") or 0))
        delay_max = max(delay_min, int(settings.get("delay_max") or delay_min))
        min_media = max(1 if not posts and media_pool else 0, int(settings.get("min_media") or 0))
        max_media = max(min_media, int(settings.get("max_media") or min_media))
        action_type = str(job.payload.get("action_type") or "POST").upper()
        action_label = "bình luận" if action_type == "COMMENT" else "đăng bài"
        actions_per_group = comment_target_count(settings) if action_type == "COMMENT" else 1
        routing_mode, recent_minutes = comment_routing_settings(settings) if action_type == "COMMENT" else ("balanced_rotation", 30)
        used: list[int] = []
        uid = account["uid"]
        join_results: list[dict[str, Any] | None] = [None] * len(groups)
        completed_actions: dict[int, int] = {}
        safety_failure_streak = 0
        failure_key = "comment_failure_limit" if action_type == "COMMENT" else "post_failure_limit"
        failure_limit = max(1, min(20, int(settings.get(failure_key) or 3)))
        with job.lock:
            safety_circuit_open = uid in job.circuit_broken_accounts

        if safety_circuit_open:
            message = f"Bỏ qua tài khoản ở khung giờ tiếp theo do đã tạm dừng sau {failure_limit} lỗi {action_label} liên tiếp"
            job.log("WARNING", f"[{uid}] {message}")
            for group in groups:
                group_name = _extract_group_field(group, "name") or _group_key(group)
                group_url = _group_url(group)
                self._record_join_step(job, uid, group_name, {"status": "SKIPPED", "message": message}, group_url)
                for _ in range(actions_per_group):
                    self._advance_step(job)
                    self._record_result(job, account, group, {"status": "SKIPPED", "message": message, "join_status": "SKIPPED"})
            return

        try:
            poster_session = self.poster_factory(account, job.cancel, job.log)
            if isinstance(poster_session, FacebookGroupPoster):
                poster_session.headless = bool(settings.get("headless", False))
                poster_session.resume_event = job.resume_event
            with owner_scope(job.owner), poster_session as poster:
                warmup_enabled = settings.get("comment_warm_interaction") if action_type == "COMMENT" else settings.get("post_warm_interaction")
                if warmup_enabled and hasattr(poster, "warmup_feed"):
                    try:
                        poster.warmup_feed()
                    except InterruptedError:
                        raise
                    except Exception as warmup_exc:
                        if _account_unavailable(warmup_exc):
                            raise
                        job.log("WARNING", f"[{uid}] Tương tác đệm không hoàn tất ({warmup_exc}), tiếp tục {action_label}")
                for index, group in enumerate(groups):
                    if not self._wait_for_resume(job):
                        raise InterruptedError()
                    group_name = _extract_group_field(group, "name") or _group_key(group)
                    group_url = _group_url(group)
                    url_display = f" ({group_url})" if group_url else ""
                    if safety_circuit_open:
                        message = f"Bỏ qua nhóm do đã tạm dừng sau {safety_failure_streak} lỗi {action_label} liên tiếp"
                        job.log("WARNING", f"[{uid}] {message}")
                        self._record_join_step(job, uid, group_name, {"status": "SKIPPED", "message": message}, group_url)
                        for _ in range(actions_per_group):
                            self._advance_step(job)
                            self._record_result(job, account, group, {"status": "SKIPPED", "message": message, "join_status": "SKIPPED"})
                        completed_actions[index] = actions_per_group
                        continue
                    job.log("INFO", f"[{uid}] Luồng tham gia: kiểm tra {group_name}{url_display}")
                    try:
                        join_result = poster.join_group(group)
                    except InterruptedError:
                        raise
                    except Exception as join_error:
                        if action_type == "COMMENT" and _account_unavailable(join_error):
                            raise
                        join_result = {"status": "FAILED", **_friendly_automation_error(join_error)}
                        job.log("WARNING", f"[{uid}] Không thể tham gia nhóm; chuyển sang nhóm tiếp theo" if action_type == "COMMENT" else f"[{uid}] Luồng tham gia lỗi nhưng luồng đăng vẫn tiếp tục")
                    join_results[index] = join_result
                    self._record_join_step(job, uid, group_name, join_result, group_url)
                    self._record_group_membership(job, account, group, join_result)

                    if action_type == "COMMENT" and join_result.get("status") not in {"JOINED", "ALREADY_MEMBER"}:
                        for _ in range(actions_per_group):
                            self._advance_step(job)
                            self._record_result(job, account, group, {
                                "status": "SKIPPED", "message": "Bỏ qua nhóm vì tài khoản chưa được duyệt hoặc chưa thể tham gia",
                                "join_status": join_result.get("status", "FAILED"),
                            })
                        completed_actions[index] = actions_per_group
                        continue

                    # The POST flow may still attempt publishing after a join error.
                    # COMMENT only reaches this point after confirmed membership.
                    no_more_posts = False
                    for action_index in range(actions_per_group):
                        if not self._wait_for_resume(job):
                            raise InterruptedError()
                        choices = [i for i in range(len(posts)) if i not in used]
                        if posts and not choices:
                            used.clear()
                            choices = list(range(len(posts)))
                        post_index = (random.choice(choices) if settings.get("shuffle_content", True) else (index * actions_per_group + action_index) % len(posts)) if posts else None
                        content = posts[post_index] if post_index is not None else ""
                        if post_index is not None and settings.get("avoid_duplicate"):
                            used.append(post_index)
                        media_count = min(len(media_pool), random.randint(min_media, max_media)) if media_pool else 0
                        media = random.sample(media_pool, media_count) if media_count else []
                        local_media: list[str] = []
                        for item in media:
                            try:
                                local_media.append(str(download_or_cache_media(item, job.campaign_id)))
                            except Exception as m_exc:
                                job.log("WARNING", f"Không thể tải media {item}: {m_exc}")
                        try:
                            if no_more_posts:
                                result = {"status": "SKIPPED", "message": "Không còn bài viết mới trong nhóm"}
                            elif not content and not local_media:
                                raise RuntimeError("Không còn ảnh/video khả dụng cho lượt đăng hoặc bình luận")
                            elif action_type == "COMMENT":
                                comment_content = content
                                comment_media = list(local_media)
                                temp_media_paths: list[str] = []
                                if settings.get("comment_transform_content"):
                                    if comment_content:
                                        comment_content = add_invisible_anti_duplicate_chars(spin_text(comment_content))
                                    transformed_media: list[str] = []
                                    for media_path in comment_media:
                                        new_path, is_temp = transform_media_hash(media_path)
                                        transformed_media.append(new_path)
                                        if is_temp:
                                            temp_media_paths.append(new_path)
                                    comment_media = transformed_media
                                with job.lock:
                                    excluded = set(job.claimed_posts)
                                    excluded.update(job.commented_posts.get(_group_key(group), set()))
                                job.log("INFO", f"[{uid}] Bình luận {action_index + 1}/{actions_per_group} trong {group_name}{url_display}")
                                parameters = inspect.signature(poster.comment).parameters
                                supports_claims = "claim_post" in parameters or any(parameter.kind == inspect.Parameter.VAR_KEYWORD for parameter in parameters.values())
                                try:
                                    if supports_claims:
                                        result = poster.comment(
                                            group, comment_content, comment_media,
                                            auto_like=bool(settings.get("auto_like")), excluded_post_keys=excluded,
                                            claim_post=lambda key: self._claim_post(job, key),
                                            release_post=lambda key: self._release_post(job, key),
                                            recent_post_minutes=recent_minutes if routing_mode == "recent_first" else None,
                                            require_stable_post_key=routing_mode in {"shared_dedupe", "recent_first"},
                                        )
                                    else:
                                        # Compatibility with older poster adapters: serialize selection
                                        # and submission because they cannot reserve before Enter.
                                        if routing_mode == "recent_first":
                                            raise RuntimeError("Trình duyệt bình luận chưa hỗ trợ lọc tuổi bài viết")
                                        with job.lock:
                                            excluded.update(job.claimed_posts)
                                            result = poster.comment(group, comment_content, comment_media,
                                                                    auto_like=bool(settings.get("auto_like")), excluded_post_keys=excluded)
                                            if result.get("post_key") and result.get("status") in {"SUCCESS", "PENDING_APPROVAL"}:
                                                job.claimed_posts.add(_canonical_post_key(result["post_key"]))
                                finally:
                                    for temp_path in temp_media_paths:
                                        try:
                                            os.remove(temp_path)
                                        except OSError:
                                            pass
                                content = re.sub(r"[\u200b\u200c]", "", comment_content)
                                key = result.get("post_key")
                                if key and result.get("status") in {"SUCCESS", "PENDING_APPROVAL"}:
                                    with job.lock:
                                        job.claimed_posts.add(_canonical_post_key(key))
                                        job.commented_posts.setdefault(_group_key(group), set()).add(key)
                                if result.get("status") == "SKIPPED":
                                    no_more_posts = True
                            else:
                                post_content = content
                                post_media = list(local_media)
                                temp_media_paths: list[str] = []
                                if settings.get("post_transform_content"):
                                    if post_content:
                                        post_content = add_invisible_anti_duplicate_chars(spin_text(post_content))
                                    transformed_media: list[str] = []
                                    for media_path in post_media:
                                        new_path, is_temp = transform_media_hash(media_path)
                                        transformed_media.append(new_path)
                                        if is_temp:
                                            temp_media_paths.append(new_path)
                                    post_media = transformed_media
                                job.log("INFO", f"[{uid}] Đang đăng bài vào {group_name}{url_display}")
                                try:
                                    result = poster.post(group, post_content, post_media)
                                finally:
                                    for temp_path in temp_media_paths:
                                        try:
                                            os.remove(temp_path)
                                        except OSError:
                                            pass
                                content = re.sub(r"[\u200b\u200c]", "", post_content)
                            result["join_status"] = join_result["status"]
                            result["content"] = content
                            self._advance_step(job)
                            self._record_result(job, account, group, result)
                            if result.get("status") == "SUCCESS" and local_media:
                                for media_path in local_media:
                                    try:
                                        upload_local_media(media_path, job.campaign_id or job.id)
                                    except Exception as up_err:
                                        job.log("WARNING", f"Không thể lưu media sau task: {up_err}")
                        except InterruptedError:
                            raise
                        except Exception as exc:
                            if action_type == "COMMENT" and _account_unavailable(exc):
                                raise
                            self._advance_step(job)
                            result = {
                                "status": "FAILED", **_friendly_automation_error(exc),
                                "join_status": join_result.get("status", "FAILED"), "content": content,
                            }
                            self._record_result(job, account, group, result)
                            if action_type == "COMMENT":
                                no_more_posts = True
                        if result.get("status") in {"SUCCESS", "PENDING_APPROVAL"}:
                            safety_failure_streak = 0
                        elif result.get("status") == "FAILED":
                            safety_failure_streak += 1
                            if safety_failure_streak >= failure_limit:
                                safety_circuit_open = True
                                with job.lock:
                                    job.circuit_broken_accounts.add(uid)
                                job.log("WARNING", f"[{uid}] Tạm dừng {action_label} sau {safety_failure_streak} lỗi liên tiếp")
                        completed_actions[index] = completed_actions.get(index, 0) + 1
                        if safety_circuit_open:
                            remaining_actions = actions_per_group - completed_actions[index]
                            if remaining_actions > 0:
                                skip_msg = f"Bỏ qua nhóm do đã tạm dừng sau {safety_failure_streak} lỗi {action_label} liên tiếp"
                                for _ in range(remaining_actions):
                                    self._advance_step(job)
                                    self._record_result(job, account, group, {
                                        "status": "SKIPPED", "message": skip_msg,
                                        "join_status": join_result.get("status", "FAILED"),
                                    })
                                completed_actions[index] = actions_per_group
                            break
                        if action_type == "COMMENT" and no_more_posts:
                            for _ in range(actions_per_group - completed_actions[index]):
                                self._advance_step(job)
                                self._record_result(job, account, group, {
                                    "status": "SKIPPED", "message": "Bỏ qua chỉ tiêu còn lại của nhóm không còn bài hợp lệ hoặc không thể bình luận",
                                    "join_status": join_result.get("status", "FAILED"),
                                })
                            completed_actions[index] = actions_per_group
                            break
                        if (index < len(groups) - 1 or action_index < actions_per_group - 1) and not no_more_posts and not safety_circuit_open and not job.cancel.is_set():
                            delay = random.randint(delay_min, delay_max)
                            job.log("INFO", f"[{uid}] Nghỉ {delay} giây trước lượt tiếp theo")
                            if self._wait_job(job, delay):
                                raise InterruptedError()
        except InterruptedError:
            raise
        except Exception as exc:
            error_info = _friendly_automation_error(exc)
            job.log("ERROR", f"[{uid}] {error_info['message']}")
            if not job.cancel.is_set():
                for index, group in enumerate(groups):
                    join_result = join_results[index]
                    if join_result is None:
                        self._advance_step(job)
                    for _ in range(actions_per_group - completed_actions.get(index, 0)):
                        self._advance_step(job)
                        self._record_result(job, account, group, {
                            "status": "FAILED", **error_info,
                            "join_status": join_result.get("status") if join_result else "FAILED",
                        })

    @staticmethod
    def _claim_post(job: CampaignJob, key: str) -> bool:
        canonical = _canonical_post_key(key)
        if not canonical:
            return False
        with job.lock:
            if canonical in job.claimed_posts:
                return False
            job.claimed_posts.add(canonical)
            return True

    @staticmethod
    def _release_post(job: CampaignJob, key: str) -> None:
        with job.lock:
            job.claimed_posts.discard(_canonical_post_key(key))

    @staticmethod
    def _advance_step(job: CampaignJob, count: int = 1) -> None:
        with job.lock:
            job.completed_steps = min(job.total_steps, job.completed_steps + count)

    def _record_group_membership(
        self,
        job: CampaignJob,
        account: AccountItem,
        group: GroupItem,
        result: dict[str, Any],
    ) -> None:
        status = str(result.get("status") or "").upper()
        if status in {"JOINED", "ALREADY_MEMBER"}:
            membership_status = "JOINED"
        elif status == "PENDING_APPROVAL":
            membership_status = status
        else:
            return

        group_url = _group_url(group)
        group_key = _group_key(group) or group_url
        if not group_key or not group_url:
            return
        record_membership = getattr(self.persistence, "record_group_membership", None)
        if not callable(record_membership):
            return
        try:
            record_membership(
                owner=job.owner,
                account_uid=str(account["uid"]),
                group_key=group_key,
                group_name=_extract_group_field(group, "name") or None,
                group_url=group_url,
                status=membership_status,
                search_keyword=str(job.payload.get("search_keyword") or "").strip() or None,
                campaign_id=job.campaign_id,
            )
        except Exception:
            logger.warning("Cannot record Module 7 group membership", exc_info=True)

    @staticmethod
    def _record_join_step(
        job: CampaignJob, uid: str, group_name: str, result: dict[str, Any], group_url: str = ""
    ) -> None:
        status = result.get("status")
        if status == "FAILED" and not result.get("error_code"):
            normalized = _friendly_automation_error(result.get("message", ""))
            result = {**result, **normalized}
        with job.lock:
            job.completed_steps = min(job.total_steps, job.completed_steps + 1)
            if status == "JOINED":
                job.joined += 1
            elif status == "ALREADY_MEMBER":
                job.already_member += 1
            elif status == "PENDING_APPROVAL":
                job.pending_approval += 1
        level = "WARNING" if status in {"PENDING_APPROVAL", "REQUIRES_ANSWERS", "FAILED"} else "SUCCESS"
        url_part = f" ({group_url})" if group_url else ""
        job.log(level, f"[{uid}] {group_name}{url_part}: {result.get('message', '')}")

    def _record_result(
        self, job: CampaignJob, account: dict[str, Any], group: dict[str, Any], result: dict[str, Any]
    ) -> None:
        uid = account["uid"]
        status = str(result.get("status") or "FAILED").upper()
        if status not in {"SUCCESS", "PENDING_APPROVAL", "FAILED", "SKIPPED", "CANCELLED"}:
            status = "FAILED"
        if status == "FAILED" and not result.get("error_code"):
            result = {**result, **_friendly_automation_error(result.get("message", ""))}
        item = {
            "id": str(uuid.uuid4()),
            "account_uid": uid,
            "account_id": account.get("id"),
            "account_name": account.get("profile_name"),
            "group_key": _group_key(group),
            "group_name": _extract_group_field(group, "name") or None,
            "group_url": _group_url(group),
            "status": status,
            "message": result.get("message", ""),
            "join_status": result.get("join_status"),
            "content": result.get("content"),
            "error_code": result.get("error_code"),
            "error_detail": result.get("error_detail"),
            "result_url": (
                result.get("result_url") if status == "PENDING_APPROVAL"
                else result.get("result_url") or result.get("group_url") or _group_url(group)
            ),
            "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        with job.lock:
            job.results.append(item)
            job.completed += 1
            if item["status"] == "SUCCESS":
                job.success += 1
            elif item["status"] in {"SKIPPED", "PENDING_APPROVAL"}:
                job.skipped += 1
                if item["status"] == "PENDING_APPROVAL":
                    job.pending_actions += 1
            else:
                job.failed += 1
        persisted = self.persistence.record_task(job.id, item)
        self._sync_run(job)
        level = "SUCCESS" if item["status"] == "SUCCESS" else "WARNING" if item["status"] in {"SKIPPED", "PENDING_APPROVAL"} else "ERROR"
        target_url = item.get("result_url") or item.get("group_url") or _group_url(group)
        group_display = item["group_name"] or item["group_key"]
        url_part = f" ({target_url})" if target_url else ""
        job.log(level, f"[{uid}] {group_display}{url_part}: {item['message']}")
        if result.get("share_link_copied"):
            if persisted is False:
                job.log("WARNING", f"[{uid}] Đã lấy link bài đăng nhưng database chưa lưu được: {target_url}")
            else:
                job.log("SUCCESS", f"[{uid}] Đã lưu link bài đăng vào database: {target_url}")
        if result.get("comment_link_captured"):
            if persisted is False:
                job.log("WARNING", f"[{uid}] Đã lấy link bình luận nhưng database chưa lưu được: {target_url}")
            else:
                job.log("SUCCESS", f"[{uid}] Đã lưu link bình luận vào database: {target_url}")

    def _persist_final_results(self, job: CampaignJob) -> None:
        """Finalize the PostgreSQL run summary and keep campaign media on the local machine."""
        if job.status not in TERMINAL_STATES:
            job.status = "FAILED"

        try:
            raw_media = list(job.payload.get("media") or [])
            if raw_media:
                cloud_media: list[str] = []
                for item in raw_media:
                    try:
                        res = upload_local_media(item, job.campaign_id or job.id)
                        cloud_url = res.get("url") or res.get("path") or str(item)
                        cloud_media.append(cloud_url)
                    except Exception as exc:
                        cloud_media.append(str(item))
                job.payload["media"] = cloud_media
        except Exception:
            pass

        self._sync_run(job, config=_safe_config(job.payload))


campaign_manager = CampaignManager()
