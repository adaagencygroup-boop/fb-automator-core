"""
=============================================================================
MODULE 07 BACKEND: NGUỒN NHÓM FACEBOOK (Group Source Service)
Kế thừa & chuẩn hóa nghiệp vụ từ FaceBook_Post_Group.py:
1. Đọc & chuẩn hóa link nhóm từ File link (.txt, .csv)
   - Tách query parameters '?' (line.split('?')[0])
   - Khử trùng lặp (dedup)
   - Lọc bỏ link hỏng/rác
   - Kiểm tra nhóm đã đăng trong lịch sử PostgreSQL (group_spam_logs)
2. Tìm kiếm nhóm theo từ khóa (Keyword Group Search)
   - Tương thích cơ chế quét URL: https://www.facebook.com/search/groups/?q={search_term}
3. Cung cấp file mẫu link nhóm (Template)
=============================================================================
"""
from __future__ import annotations

import logging
import re
import threading
import time
import urllib.parse
from contextlib import suppress
from typing import Any, Callable, Dict, List, Optional, Set

logger = logging.getLogger(__name__)
_GROUP_SOURCE_DRIVER_IDLE_SECONDS = 180
_GROUP_SOURCE_DRIVER_TIMER_LOCK = threading.Lock()

GROUP_REFERENCE_RE = re.compile(
    r"^(?:(?:https?://)?(?:(?:www|m|web|touch|mbasic)\.)?(?:facebook|fb)\.com/)?"
    r"groups/([a-z0-9._-]+)/?(?:[?#].*)?$",
    re.IGNORECASE,
)
NON_GROUP_PATHS = {"search", "feed", "discover", "create", "joins", "notifications", "about"}
SYSTEM_GROUP_SLUGS = {
    "search", "feed", "discover", "create", "joins", "notifications",
    "categories", "explore", "manage", "my_groups", "your_groups",
    "groups_home", "group_posts", "about", "members", "media", "events",
}
FORBIDDEN_GROUP_NAMES = {
    "tất cả", "bài viết trong nhóm", "nhóm", "bài viết", "mọi người", "trang", "ảnh", "video", "tìm kiếm",
}


def _normalize_count_number(raw_num: str) -> float:
    cleaned = str(raw_num or "").strip()
    if not cleaned:
        return 0.0
    if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", cleaned):
        return float(cleaned.replace(".", "").replace(",", ""))
    return float(cleaned.replace(",", "."))


def _parse_member_count_k(mem_raw: Any) -> float:
    """Parse human-readable member count labels (e.g. '45K', '1,2 tr', '150.000 thành viên') into thousands."""
    raw = str(mem_raw or "").strip()
    if not raw or raw == "—":
        return 0.0

    # Match abbreviated unit suffixes attached to the number (avoid matching 'm' inside 'members').
    abbr_match = re.search(
        r"(?<!\d)(\d+(?:[.,]\d+)*)\s*(k|nghìn|nghin|ngàn|ngan|m|triệu|trieu|tr|b|tỷ|ty)(?![a-zA-Z\u00C0-\u1EF9])",
        raw,
        flags=re.IGNORECASE,
    )
    if abbr_match:
        val = _normalize_count_number(abbr_match.group(1))
        unit = abbr_match.group(2).lower()
        if unit in {"b", "tỷ", "ty"}:
            return val * 1_000_000.0
        if unit in {"m", "triệu", "trieu", "tr"}:
            return val * 1000.0
        return val

    plain_match = re.search(r"(?<!\d)(\d{1,3}(?:[.,]\d{3})+|\d+)(?!\d)", raw)
    if not plain_match:
        return 0.0
    return int(plain_match.group(1).replace(".", "").replace(",", "")) / 1000.0


def _parse_daily_post_frequency(freq_raw: Any) -> Optional[float]:
    """Normalize Facebook post activity text (per day/week/month/year) to posts/day."""
    raw = str(freq_raw or "").strip()
    if not raw or raw == "—":
        return None

    num_match = re.search(
        r"(?<!\d)(\d+(?:[.,]\d+)*)(?:\s*(k|nghìn|nghin|ngàn|ngan))?(?![a-zA-Z\u00C0-\u1EF9])",
        raw,
        flags=re.IGNORECASE,
    )
    if not num_match:
        return None
    count = _normalize_count_number(num_match.group(1))
    if num_match.group(2):
        count *= 1000.0

    lowered = raw.lower()
    if re.search(r"\b(ngày|ngay|day|days|hôm nay|hom nay|today|24\s*giờ|24\s*hours?|24h)\b", lowered):
        return count
    if re.search(r"\b(tuần|tuan|week|weeks)\b", lowered):
        return count / 7.0
    if re.search(r"\b(tháng|thang|month|months)\b", lowered):
        return count / 30.0
    if re.search(r"\b(năm|nam|year|years)\b", lowered):
        return count / 365.0
    return None


def _item_matches_search_filters(
    item: Dict[str, Any],
    *,
    keyword: str,
    member_filter: str = "all",
    group_type: str = "all",
    membership_filter: str = "all",
    frequency_filter: str = "all",
    allow_unknown_frequency: bool = False,
) -> bool:
    """Validate group relevance and user filters during or after scraping."""
    clean_url = clean_group_url(str(item.get("url") or ""))
    uid = extract_group_identifier(clean_url)
    name = clean_scraped_group_name(item.get("name") or "")

    if not uid or uid.lower() in SYSTEM_GROUP_SLUGS or "/search" in clean_url.lower():
        return False
    if not name or name.lower() in FORBIDDEN_GROUP_NAMES:
        return False
    if not is_group_relevant(keyword, name, clean_url):
        return False

    mem_num = (
        float(item["mem_num"])
        if item.get("mem_num") is not None
        else _parse_member_count_k(item.get("members") or "—")
    )
    if member_filter == "10k" and mem_num < 10:
        return False
    if member_filter == "50k" and mem_num < 50:
        return False
    if member_filter == "100k" and mem_num < 100:
        return False

    privacy = str(item.get("privacy") or "unknown").strip().lower()
    if group_type == "public" and privacy != "public":
        return False
    if group_type == "private" and privacy != "private":
        return False

    membership_status = str(item.get("membership_status") or "unknown").strip().lower()
    if membership_filter == "joined" and membership_status != "joined":
        return False
    if membership_filter == "not_joined" and membership_status != "not_joined":
        return False

    if frequency_filter and frequency_filter != "all":
        freq = str(item.get("frequency") or "").strip()
        daily_rate = _parse_daily_post_frequency(freq)
        if daily_rate is None:
            return bool(allow_unknown_frequency and freq in {"", "—"})
        filter_match = re.search(r"(\d+)", str(frequency_filter))
        if filter_match and daily_rate < float(filter_match.group(1)):
            return False

    return True


def parse_group_activity(text: str) -> str | None:
    """Read today's post count from a Facebook group's About activity section."""
    patterns = (
        r"hôm nay có\s+([\d.,]+)\s+bài viết mới",
        r"([\d.,]+)\s+bài viết mới\s+hôm nay",
        r"([\d.,]+)\s+new posts?\s+today",
        r"today\s+([\d.,]+)\s+new posts?",
    )
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            count = match.group(1).replace(".", "").replace(",", "")
            return f"{count} bài viết hôm nay"
    return None


def read_group_activity_from_about(driver, group_uid: str) -> str | None:
    """Use About only when the search card does not show activity."""
    about_url = f"https://www.facebook.com/groups/{urllib.parse.quote(group_uid, safe='')}/about/"
    try:
        driver.get(about_url)
        for _ in range(5):
            text = driver.execute_script("return document.body.innerText || '';") or ""
            activity = parse_group_activity(text)
            if activity:
                return activity
            time.sleep(0.35)
    except Exception as exc:
        logger.debug("Cannot read group activity from %s: %s", about_url, exc)
    return None


def collect_group_search_results(
    driver,
    extract_script: str,
    scroll_count: int,
    limit: int,
    *,
    match_predicate: Optional[Callable[[Dict[str, Any]], bool]] = None,
    max_raw_items: Optional[int] = None,
    max_duration_seconds: Optional[float] = None,
    stale_limit: int = 3,
) -> List[Dict[str, Any]]:
    """Scroll Facebook group search until enough matched groups or safety limits are reached."""
    found: Dict[str, Dict[str, Any]] = {}
    matched: Dict[str, Dict[str, Any]] = {}
    stale_scrolls = 0
    started_at = time.monotonic()

    for index in range(scroll_count + 1):
        if (
            index > 0
            and max_duration_seconds is not None
            and (time.monotonic() - started_at) >= max_duration_seconds
        ):
            break
        previous_count = len(found)
        if index == 0:
            items = driver.execute_script(extract_script) or []
        else:
            driver.execute_script(
                "window.scrollTo(0, Math.max(document.documentElement.scrollHeight || 0, document.body.scrollHeight || 0));"
            )
            items = []
            # Wait for Facebook to append cards, breaking as soon as any unseen URL arrives.
            for _ in range(14):
                items = driver.execute_script(extract_script) or []
                if any(item.get("url") and item.get("url") not in found for item in items):
                    break
                time.sleep(0.25)
            if not any(item.get("url") and item.get("url") not in found for item in items):
                driver.execute_script(
                    "window.scrollBy(0, -450); window.scrollTo(0, Math.max(document.documentElement.scrollHeight || 0, document.body.scrollHeight || 0));"
                )
                time.sleep(0.35)
                items = driver.execute_script(extract_script) or []

        for item in items:
            url = item.get("url")
            if url and url not in found:
                found[url] = item
                if match_predicate is None or match_predicate(item):
                    matched[url] = item

        if len(matched) >= limit:
            break
        if max_raw_items is not None and len(found) >= max_raw_items:
            break
        stale_scrolls = stale_scrolls + 1 if len(found) == previous_count else 0
        if index >= stale_limit and stale_scrolls >= stale_limit:
            break

    return list(matched.values()) if match_predicate is not None else list(found.values())


def _cancel_group_source_driver_expiry(driver) -> None:
    with _GROUP_SOURCE_DRIVER_TIMER_LOCK:
        timer = getattr(driver, "_group_source_expiry_timer", None)
        if timer:
            timer.cancel()
            driver._group_source_expiry_timer = None


def _expire_group_source_driver(driver, timer) -> None:
    with _GROUP_SOURCE_DRIVER_TIMER_LOCK:
        if getattr(driver, "_group_source_expiry_timer", None) is not timer:
            return
        driver._group_source_expiry_timer = None

    lock = getattr(driver, "_group_source_profile_lock", None)
    if lock and not lock.acquire(blocking=False):
        _schedule_group_source_driver_expiry(driver)
        return
    try:
        with suppress(Exception):
            driver.quit()
    finally:
        if lock:
            lock.release()


def _schedule_group_source_driver_expiry(driver) -> None:
    with _GROUP_SOURCE_DRIVER_TIMER_LOCK:
        previous = getattr(driver, "_group_source_expiry_timer", None)
        if previous:
            previous.cancel()
        timer_holder = []
        timer = threading.Timer(
            _GROUP_SOURCE_DRIVER_IDLE_SECONDS,
            lambda: _expire_group_source_driver(driver, timer_holder[0]),
        )
        timer_holder.append(timer)
        timer.daemon = True
        driver._group_source_expiry_timer = timer
        driver._group_source_profile_lock = getattr(driver, "_group_source_profile_lock", None)
        timer.start()


def clean_group_url(raw_url: str) -> str:
    if not raw_url:
        return ""
    text = raw_url.strip()
    text = text.split("?")[0].strip()
    text = text.split("#")[0].strip()
    text = re.sub(r"^https?://", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^(?:www\.)?fb\.com/", "facebook.com/", text, flags=re.IGNORECASE)
    # Loại bỏ m.facebook.com, web.facebook.com thành facebook.com
    text = re.sub(r"^(m|web|touch|mbasic)\.facebook\.com", "facebook.com", text, flags=re.IGNORECASE)
    # Nếu là dãy số thuần UID
    if re.match(r"^\d{6,}$", text):
        return f"facebook.com/groups/{text}"
    # Nếu là đường dẫn nhóm thiếu domain
    if text.startswith("groups/"):
        return f"facebook.com/{text.rstrip('/')}"
    if not text.startswith("facebook.com/"):
        if "facebook.com" in text:
            # Lấy từ facebook.com trở đi
            idx = text.find("facebook.com")
            text = text[idx:]
        else:
            text = f"facebook.com/groups/{text}"
    return text.rstrip("/")


def extract_group_identifier(url: str) -> str:
    """
    Trích xuất UID hoặc tên định danh nhóm từ URL.
    VD: 'facebook.com/groups/vieclamonline2024' -> 'vieclamonline2024'
    """
    cleaned = clean_group_url(url)
    match = re.search(r"groups/([^/?#]+)", cleaned, flags=re.IGNORECASE)
    if match:
        return match.group(1).strip()
    # Fallback nếu là UID số
    digits = re.findall(r"\d+", cleaned)
    if digits:
        return digits[-1]
    return cleaned.replace("/", "_")


def is_valid_group_entry(line: str) -> bool:
    """Kiểm tra 1 dòng có phải là link nhóm hoặc UID nhóm hợp lệ."""
    if not line:
        return False
    value = line.strip()
    if re.fullmatch(r"\d{6,25}", value):
        return True
    match = GROUP_REFERENCE_RE.fullmatch(value)
    return bool(match and match.group(1).lower() not in NON_GROUP_PATHS)


def get_posted_group_keys(owner: str | None = None) -> Set[str]:
    """
    Lấy danh sách các group_key đã đăng thành công trong lịch sử từ DB (tránh spam trùng).
    Tương tự history_file trong FaceBook_Post_Group.py.
    """
    posted: Set[str] = set()
    try:
        from core.database.connection import db

        rows = db.fetch_all(
            """SELECT DISTINCT log.group_key, log.group_url
               FROM group_spam_logs log
               WHERE log.owner_key = ?
                 AND log.status IN ('SUCCESS', 'PENDING_APPROVAL')""",
            (owner or "",),
        )
        for r in rows or []:
            if r.get("group_key"):
                posted.add(str(r["group_key"]).strip().lower())
            if r.get("group_url"):
                cleaned = clean_group_url(str(r["group_url"]))
                posted.add(cleaned.lower())
    except Exception as exc:
        # Nếu bảng chưa khởi tạo hoặc lỗi kết nối, bỏ qua không làm crash
        logger.warning("Cannot read posted-group history", exc_info=True)
    return posted


def get_cached_scanned_groups(
    identifiers_or_urls: List[str], owner: str | None = None
) -> Dict[str, Dict[str, Any]]:
    """Đọc dữ liệu nhóm thật đã từng quét từ CSDL scanned_groups."""
    cached: Dict[str, Dict[str, Any]] = {}
    if not identifiers_or_urls:
        return cached
    try:
        from core.database.connection import db

        clean_ids = [str(x).strip().lower() for x in identifiers_or_urls if str(x).strip()]
        if not clean_ids:
            return cached
        placeholders = ",".join(["?"] * len(clean_ids))
        query = f"""
            SELECT group_id, group_url, group_name, privacy, members_label, members_count
            FROM scanned_groups
            WHERE LOWER(group_id) IN ({placeholders})
               OR LOWER(group_url) IN ({placeholders})
        """
        rows = db.fetch_all(query, tuple(clean_ids) + tuple(clean_ids)) or []
        for r in rows:
            gid = str(r.get("group_id") or "").strip().lower()
            gurl = str(r.get("group_url") or "").strip().lower()
            cleaned_u = clean_group_url(gurl).lower() if gurl else ""
            gdata = {
                "name": r.get("group_name") or "",
                "privacy": r.get("privacy") or "public",
                "members": r.get("members_label") or "Công khai",
                "members_count": r.get("members_count"),
                "frequency": "Hoạt động",
            }
            if gid:
                cached[gid] = gdata
            if gurl:
                cached[gurl] = gdata
            if cleaned_u:
                cached[cleaned_u] = gdata
    except Exception as e:
        logger.warning(f"Lỗi khi đọc cache scanned_groups: {e}")
    return cached


def scrape_real_groups_via_browser(
    groups_to_scrape: List[Dict[str, Any]],
    account_uid: Optional[str] = None,
    owner: str | None = None,
    max_scrape: int = 30,
) -> Dict[str, Dict[str, Any]]:
    """
    Quét trực tiếp từng nhóm Facebook bằng trình duyệt thật để lấy tên thật,
    quyền riêng tư, số lượng thành viên, tần suất hoạt động và trạng thái tham gia.
    Lưu kết quả vào CSDL `scanned_groups` để tái sử dụng ngay lập tức cho các lần sau.
    """
    scraped_map: Dict[str, Dict[str, Any]] = {}
    if not groups_to_scrape:
        return scraped_map

    account = get_scraping_account(account_uid, owner)
    if not account:
        logger.info("Không có tài khoản phù hợp để quét nhóm trực tiếp.")
        return scraped_map

    target_uid = str(account.get("uid") or "").strip()
    if not target_uid:
        return scraped_map

    owner_val = account.get("user_id") or owner or "admin"
    cookie_str = account.get("cookie") or ""
    proxy = account.get("proxy")

    driver = None
    created_new_driver = False
    lock = None
    acquired_lock = False

    try:
        from core.browser import (
            get_active_drivers,
            get_profile_lock,
            load_cookies,
            open_browser,
            unregister_active_driver,
        )

        lock = get_profile_lock(target_uid, owner=owner_val)
        acquired_lock = lock.acquire(timeout=8)
        if not acquired_lock:
            logger.warning(f"[{target_uid}] Profile đang bị khóa bởi tiến trình khác.")
            return scraped_map

        active_drivers = get_active_drivers(target_uid, owner=owner_val)
        if active_drivers:
            driver = active_drivers[0]
            logger.info(f"[{target_uid}] Tận dụng trình duyệt Chrome đang mở để quét nhóm từ file.")
        else:
            logger.info(f"[{target_uid}] Khởi động Chrome để quét thông tin thật cho {len(groups_to_scrape)} nhóm...")
            driver = open_browser(
                uid=target_uid,
                owner=owner_val,
                proxy=proxy,
                scope="group_scraper",
                headless=True,
                verify_egress=False,
                allow_direct_fallback=True,
            )
            created_new_driver = True

            if cookie_str:
                load_cookies(driver, cookie_str)

        js_extract_script = """
        const res = {};
        let name = '';
        const title = document.title || '';
        if (title && !/error|lỗi|content not found|không tìm thấy|log in|đăng nhập/i.test(title)) {
          name = title.replace(/^\\(\\d+\\)\\s*/, '').replace(/\\s*\\|\\s*Facebook.*$/i, '').trim();
        }
        const h1Elements = Array.from(document.querySelectorAll('h1'));
        for (const el of h1Elements) {
          const t = (el.innerText || '').trim();
          if (t && !/notifications|thông báo/i.test(t)) {
            name = t.split('\\n')[0].trim();
            break;
          }
        }
        res.name = name;
        const mainArea = document.querySelector('[role="main"]') || document.body;
        const text = mainArea ? mainArea.innerText.slice(0, 4000) : '';
        const bodyText = (document.body ? document.body.innerText : '').slice(0, 6000);

        res.is_unavailable = /bạn hiện không xem được nội dung này|this content isn't available|content isn't available right now|trang này không khả dụng|this page isn't available|liên kết này có thể bị hỏng|this link may be broken|nội dung này hiện không khả dụng/i.test(bodyText);
        res.is_login_or_checkpoint = /\\/login|\\/checkpoint/i.test(window.location.pathname || '');
        const headerArea = (mainArea.querySelector('h1')?.closest('div')?.parentElement || mainArea);
        const headerLines = (headerArea ? headerArea.innerText : text)
          .slice(0, 1500)
          .split('\\n')
          .map(l => l.trim())
          .filter(Boolean);

        let isPrivate = false;
        let isPublic = false;
        for (const hLine of headerLines) {
          const tokens = hLine.toLowerCase().split(/[·•|]/).map(t => t.trim()).filter(Boolean);
          for (const tok of tokens) {
            if (/^(nhóm riêng tư|riêng tư|nhóm kín|private|private group|closed|closed group)$/.test(tok)) {
              isPrivate = true;
            } else if (/^(nhóm công khai|công khai|public|public group)$/.test(tok)) {
              isPublic = true;
            }
          }
          if (isPrivate || isPublic) break;
        }
        if (!isPrivate && !isPublic) {
          const cleanText = text.replace(/quyền riêng tư|privacy policy|chính sách quyền riêng tư/gi, '');
          isPrivate = /\\b(nhóm riêng tư|private group|nhóm kín|closed group)\\b/i.test(cleanText);
          isPublic = /\\b(nhóm công khai|public group)\\b/i.test(cleanText);
        }
        res.is_private = isPrivate;
        res.is_public = isPublic;

        const memMatch = text.match(/([\\d]+(?:[.,][\\d]+)*\\s*(?:k|triệu|trieu|nghìn|nghin|ngàn|ngan|tr|m|b|tỷ|ty)?)\\s*(?:members?|thành viên)/i);
        if (memMatch) {
          const norm = memMatch[1]
            .toUpperCase()
            .replace(/NGHÌN|NGHIN|NGÀN|NGAN/g, 'K')
            .replace(/TRIỆU|TRIEU|TR/g, 'M')
            .replace(/TỶ|TY/g, 'B')
            .replace(/\\s+/g, '');
          res.members = /[KMB]$/.test(norm) ? norm : norm + ' thành viên';
        } else {
          res.members = '';
        }

        const freqMatch =
          text.match(/([\\d]+(?:[.,][\\d]+)*\\s*(?:k|nghìn)?\\+?\\s*(?:bài viết mới|bài mới|bài viết|bài|new posts?|posts?)?\\s*(?:\\/|mỗi|trên|một|1|trong|per|a)?\\s*(?:ngày|day|tuần|week|tháng|month|năm|year))/i) ||
          text.match(/(hôm nay có\\s+[\\d.,]+\\s+bài viết mới|[\\d.,]+\\s+(?:bài viết mới|bài mới|new posts?)\\s*(?:hôm nay|today))/i);
        res.frequency = freqMatch ? freqMatch[0].trim() : '';

        let joinedByBtn = false;
        let notJoinedByBtn = false;
        const headerButtons = Array.from((headerArea || mainArea).querySelectorAll('[role="button"], button, a[role="button"]'));
        for (const btn of headerButtons) {
          const label = ((btn.getAttribute('aria-label') || '') + ' ' + (btn.innerText || '')).toLowerCase().replace(/\\s+/g, ' ').trim();
          if (!label || /hủy yêu cầu|cancel request|requested|đã gửi yêu cầu/.test(label)) continue;
          if (/^(đã tham gia|joined|truy cập|visit|mời|invite)(\\b|\\s|$)/.test(label)) {
            joinedByBtn = true;
            break;
          }
          if (/^(tham gia nhóm|join group|tham gia|join)(\\b|\\s|$)/.test(label)) {
            notJoinedByBtn = true;
          }
        }
        res.is_joined = joinedByBtn;
        res.is_not_joined = !joinedByBtn && notJoinedByBtn;
        return res;
        """

        for item in groups_to_scrape[:max_scrape]:
            url = item.get("url") or ""
            uid = item.get("uid") or ""
            if not url.startswith("http"):
                full_url = f"https://www.{url}" if not url.startswith("www.") else f"https://{url}"
            else:
                full_url = url

            try:
                driver.get(full_url)
                forbidden = {"facebook", "error", "lỗi", "log in", "đăng nhập", "login"}
                unavailable_markers = (
                    "bạn hiện không xem được nội dung này",
                    "this content isn't available",
                    "trang này không khả dụng",
                    "this page isn't available",
                    "content not found",
                )
                data = {}
                scraped_name = ""
                for _ in range(10):
                    time.sleep(0.5)
                    data = driver.execute_script(js_extract_script) or {}
                    scraped_name = (data.get("name") or "").strip()
                    if data.get("is_unavailable") or data.get("is_login_or_checkpoint"):
                        break
                    if scraped_name and scraped_name.lower() not in forbidden:
                        break

                if data.get("is_unavailable") or any(
                    marker in scraped_name.lower() for marker in unavailable_markers
                ) or (not data.get("is_login_or_checkpoint") and (not scraped_name or scraped_name.lower() in forbidden)):
                    entry_result = {"unavailable": True}
                    if uid:
                        scraped_map[uid.lower()] = entry_result
                    if url:
                        scraped_map[clean_group_url(url).lower()] = entry_result
                    continue

                if scraped_name and scraped_name.lower() not in forbidden:
                    privacy = "private" if data.get("is_private") else ("public" if data.get("is_public") else "unknown")
                    members_label = data.get("members") or ""
                    if members_label and not any(members_label.upper().endswith(x) for x in ["K", "M", "B"]) and "thành viên" not in members_label.lower():
                        members_label = f"{members_label} thành viên"
                    
                    status = "joined" if data.get("is_joined") else ("not_joined" if data.get("is_not_joined") else "unknown")
                    frequency = data.get("frequency") or "—"

                    entry_result = {
                        "name": scraped_name,
                        "privacy": privacy,
                        "members": members_label or "—",
                        "frequency": frequency,
                        "membership_status": status,
                    }
                    if uid:
                        scraped_map[uid.lower()] = entry_result
                    if url:
                        scraped_map[clean_group_url(url).lower()] = entry_result

                    # Lưu vào CSDL scanned_groups để các lần sau không cần quét lại
                    try:
                        from modules.module_10_group_scan.models import upsert_scanned_group
                        upsert_scanned_group(
                            owner=str(owner_val),
                            keyword="file_import",
                            group={
                                "group_id": uid,
                                "url": full_url,
                                "name": scraped_name,
                                "privacy": privacy,
                                "members_label": members_label or "—",
                            },
                            source_uid=target_uid,
                        )
                    except Exception as save_err:
                        logger.debug(f"Không thể lưu nhóm {uid} vào DB scanned_groups: {save_err}")
            except Exception as scrape_one_err:
                logger.warning(f"Lỗi khi quét nhóm {url}: {scrape_one_err}")

    except Exception as e:
        logger.error(f"Lỗi khi quét nhóm Facebook thật qua trình duyệt: {e}")
    finally:
        if created_new_driver and driver:
            try:
                driver.quit()
            except Exception:
                pass
        if acquired_lock and lock:
            try:
                lock.release()
            except Exception:
                pass

    return scraped_map


def parse_group_file_content(
    content: str,
    filter_posted: bool = False,
    owner: str | None = None,
    account_uid: str | None = None,
    account_uids: list[str] | None = None,
) -> Dict[str, Any]:
    """
    Phân tích nội dung file link nhóm (.txt, .csv) và quét thông tin nhóm thật:
    - Tách từng dòng, loại bỏ rác/lỗi, khử trùng lặp
    - Tra cứu dữ liệu nhóm thật từ CSDL đã quét (scanned_groups)
    - Quét trực tiếp qua trình duyệt Facebook bằng tài khoản nick để lấy tên thật, số TV, loại nhóm
    - Tùy chọn lọc nhóm đã đăng trong lịch sử (filter_posted)
    """
    if not content:
        return {
            "groups": [],
            "total_lines": 0,
            "valid_count": 0,
            "dedup_count": 0,
            "invalid_count": 0,
            "already_posted_count": 0,
        }

    raw_lines = [line.strip() for line in content.splitlines()]
    non_empty = [l for l in raw_lines if l and not l.startswith("#")]
    total_lines = len(non_empty)

    # Làm sạch từng dòng
    cleaned_entries: List[str] = []
    for l in non_empty:
        # Bỏ query param đằng sau dấu ? giống FaceBook_Post_Group.py:903
        cleaned = l.split("?")[0].strip()
        if cleaned:
            cleaned_entries.append(cleaned)

    # Khử trùng lặp
    unique_entries: List[str] = []
    seen: Set[str] = set()
    dedup_count = 0

    for item in cleaned_entries:
        item_lower = item.lower()
        if item_lower in seen:
            dedup_count += 1
        else:
            seen.add(item_lower)
            unique_entries.append(item)

    # Lọc hợp lệ / không hợp lệ
    valid_entries: List[str] = []
    invalid_count = 0
    for item in unique_entries:
        if is_valid_group_entry(item):
            valid_entries.append(item)
        else:
            invalid_count += 1

    # Kiểm tra lịch sử đã đăng nếu yêu cầu
    posted_set = get_posted_group_keys(owner) if filter_posted else set()
    already_posted_count = 0

    # 1. Thu thập danh sách metadata của từng nhóm
    items_meta: List[Dict[str, Any]] = []
    query_identifiers: List[str] = []
    for raw_group in valid_entries:
        url = clean_group_url(raw_group)
        identifier = extract_group_identifier(url)
        items_meta.append({"raw": raw_group, "url": url, "uid": identifier})
        if identifier:
            query_identifiers.append(identifier)
        if url:
            query_identifiers.append(url)

    # 2. Đọc từ CSDL scanned_groups đã có thông tin thật từ trước
    cached_groups = get_cached_scanned_groups(query_identifiers, owner)

    # 3. Tìm các nhóm chưa có thông tin thật để quét qua trình duyệt
    uncached_groups = []
    for it in items_meta:
        uid_key = it["uid"].lower() if it["uid"] else ""
        url_key = it["url"].lower() if it["url"] else ""
        if uid_key not in cached_groups and url_key not in cached_groups:
            uncached_groups.append(it)

    # 4. Nếu có nhóm chưa có thông tin thật và có tài khoản được chỉ định, thực hiện quét thật qua trình duyệt
    scraped_groups = {}
    scraping_accounts = list(dict.fromkeys(
        str(uid).strip() for uid in [account_uid, *(account_uids or [])] if str(uid or "").strip()
    ))
    unresolved_groups = uncached_groups
    for scraping_uid in scraping_accounts:
        if not unresolved_groups:
            break
        latest_scrape = scrape_real_groups_via_browser(
            unresolved_groups, account_uid=scraping_uid, owner=owner
        )
        scraped_groups.update(latest_scrape)
        unresolved_groups = [
            group for group in unresolved_groups
            if not (
                (latest_scrape.get(str(group.get("uid") or "").lower()) or {}).get("name")
                or (latest_scrape.get(str(group.get("url") or "").lower()) or {}).get("name")
            )
        ]
    # 5. Tổng hợp dữ liệu thật vào kết quả trả về
    parsed_groups: List[Dict[str, Any]] = []
    unverified_count = 0
    for idx, it in enumerate(items_meta, 1):
        url = it["url"]
        identifier = it["uid"]
        key = f"group_{identifier}"

        is_already_posted = (key.lower() in posted_set) or (url.lower() in posted_set)
        if is_already_posted:
            already_posted_count += 1

        if filter_posted and is_already_posted:
            continue

        uid_key = identifier.lower() if identifier else ""
        url_key = url.lower() if url else ""

        real_data = (
            scraped_groups.get(uid_key)
            or scraped_groups.get(url_key)
            or cached_groups.get(uid_key)
            or cached_groups.get(url_key)
        )

        if real_data and real_data.get("name"):
            lowered_name = real_data["name"].strip().lower()
            if any(
                marker in lowered_name
                for marker in (
                    "bạn hiện không xem được nội dung này",
                    "this content isn't available",
                    "trang này không khả dụng",
                    "this page isn't available",
                )
            ):
                invalid_count += 1
                continue
            group_name = real_data["name"]
            privacy = real_data.get("privacy") or "unknown"
            members = real_data.get("members") or "—"
            frequency = real_data.get("frequency") or "—"
            membership_status = real_data.get("membership_status") or "unknown"
        else:
            # URL hợp lệ vẫn được giữ khi tài khoản quét không xem được nhóm.
            # Không gán tên, quyền riêng tư hay số thành viên giả.
            group_name = identifier
            privacy = "unknown"
            members = "—"
            frequency = "—"
            membership_status = "unknown"
            unverified_count += 1

        parsed_groups.append({
            "id": f"{idx:02d}",
            "key": key,
            "name": group_name,
            "url": url,
            "uid": identifier,
            "frequency": frequency,
            "members": members,
            "privacy": privacy,
            "membership_status": membership_status,
            "already_posted": is_already_posted,
            "verified": bool(real_data and real_data.get("name")),
        })

    return {
        "groups": parsed_groups,
        "total_lines": total_lines,
        "valid_count": len(parsed_groups),
        "dedup_count": dedup_count,
        "invalid_count": invalid_count,
        "unverified_count": unverified_count,
        "already_posted_count": already_posted_count,
    }


import unicodedata


def remove_accents(input_str: str) -> str:
    """Loại bỏ dấu tiếng Việt để đối chiếu từ khóa chính xác."""
    if not input_str:
        return ""
    nfkd = unicodedata.normalize("NFKD", input_str)
    return "".join(c for c in nfkd if not unicodedata.combining(c)).lower().replace("đ", "d").replace("Đ", "d")


def normalize_search_text(value: str) -> str:
    """Chuẩn hóa tên/URL để đối chiếu từ khóa không dấu và theo ranh giới từ."""
    decoded = urllib.parse.unquote(str(value or ""))
    normalized = remove_accents(decoded)
    return re.sub(r"[^a-z0-9]+", " ", normalized).strip()


def clean_scraped_group_name(value: str) -> str:
    """Loại các nhãn trợ năng Facebook bị ghép vào tên nhóm trong DOM."""
    name = re.sub(r"\s+", " ", str(value or "").replace("\u00a0", " ")).strip()
    wrapped = re.search(
        r"(?:unread\s*)?welcome\s+to\s+(.+?)(?:\s+now\s+you\s+can\s+post\b|$)",
        name,
        flags=re.IGNORECASE,
    )
    if wrapped:
        name = wrapped.group(1).strip()
    name = re.sub(r"^unread\s*", "", name, flags=re.IGNORECASE).strip()
    name = re.sub(
        r"\s+now\s+you\s+can\s+post,?\s+connect\s+with\s+other\s+members\s+and\s+more\..*$",
        "",
        name,
        flags=re.IGNORECASE,
    ).strip()
    return name


def is_group_relevant(keyword: str, name: str, url: str = "") -> bool:
    """Chỉ nhận nhóm có cụm từ khóa hoặc đầy đủ các token trong tên/URL."""
    normalized_keyword = normalize_search_text(keyword)
    if not normalized_keyword:
        return False

    normalized_name = normalize_search_text(name)
    normalized_url = normalize_search_text(url)
    haystack = f"{normalized_name} {normalized_url}".strip()
    if normalized_keyword in haystack:
        return True

    compact_keyword = normalized_keyword.replace(" ", "")
    compact_haystack = haystack.replace(" ", "")
    if len(compact_keyword) >= 3 and compact_keyword in compact_haystack:
        return True

    tokens = [token for token in normalized_keyword.split() if len(token) >= 2]
    return bool(tokens) and all(
        re.search(rf"\b{re.escape(token)}\b", haystack) for token in tokens
    )


def get_posted_group_records(owner: str | None = None) -> List[Dict[str, Any]]:
    """
    Lấy danh sách chi tiết các nhóm Facebook đã từng chạy thành công từ group_spam_logs.
    """
    records: List[Dict[str, Any]] = []
    try:
        from core.database.connection import db

        rows = db.fetch_all(
            """SELECT * FROM (
                   SELECT DISTINCT ON (log.group_key)
                        log.group_key, log.group_url, log.group_name,
                        log.status, log.finished_at
                    FROM group_spam_logs log
                    WHERE log.owner_key = ?
                      AND log.status IN ('SUCCESS', 'PENDING_APPROVAL')
                    ORDER BY log.group_key, log.finished_at DESC
               ) latest
               ORDER BY finished_at DESC LIMIT 100""",
            (owner or "",),
        ) or []
        for idx, r in enumerate(rows, 1):
            url = clean_group_url(str(r.get("group_url") or ""))
            uid = extract_group_identifier(url)
            mem_cnt = r.get("member_count")
            records.append({
                "id": f"{idx:02d}",
                "key": r.get("group_key") or f"group_{uid}",
                "name": r.get("group_name") or f"Nhóm Facebook [ID: {uid}]",
                "url": url,
                "uid": uid,
                "frequency": "Đã từng đăng",
                "members": f"{mem_cnt}K" if mem_cnt else "Công khai",
                "privacy": "public",
                "already_posted": True,
            })
    except Exception:
        logger.warning("Cannot read detailed group history", exc_info=True)
    return records


# =============================================================================
# DANH MỤC NHÓM FACEBOOK THỰC TẾ (REAL FACEBOOK GROUPS REPOSITORY)
# Danh sách nhóm Facebook thật, có link group hoạt động thực tế trên Facebook
# =============================================================================


def get_scraping_account(
    account_uid: Optional[str] = None, owner: str | None = None
) -> Optional[Dict[str, Any]]:
    """
    Lấy thông tin tài khoản dùng để cào dữ liệu nhóm thật:
    - Nếu có account_uid truyền vào, ưu tiên lấy tài khoản đó.
    - Nếu không có, tự động lấy tài khoản đầu tiên trong CSDL (ưu tiên có cookie và status != 'DIE').
    """
    try:
        from core.database.connection import db

        if account_uid and str(account_uid).strip():
            acc = db.fetch_one(
                """SELECT id, uid, user_id, cookie, proxy, profile_name, status
                   FROM accounts WHERE uid = ? AND user_id IS NOT DISTINCT FROM ? LIMIT 1""",
                (str(account_uid).strip(), owner),
            )
            if acc:
                return acc
        # Ưu tiên tài khoản đầu tiên có cookie hợp lệ và trạng thái LIVE/NEW
        acc = db.fetch_one(
            """SELECT id, uid, user_id, cookie, proxy, profile_name, status FROM accounts
               WHERE user_id IS NOT DISTINCT FROM ? AND cookie IS NOT NULL AND status != 'DIE'
               ORDER BY id ASC LIMIT 1""",
            (owner,),
        )
        if acc:
            return acc
        # Fallback bất kỳ tài khoản đầu tiên nào trong DB
        return db.fetch_one(
            """SELECT id, uid, user_id, cookie, proxy, profile_name, status FROM accounts
               WHERE user_id IS NOT DISTINCT FROM ? ORDER BY id ASC LIMIT 1""",
            (owner,),
        )
    except Exception as e:
        logger.warning(f"Lỗi khi truy vấn tài khoản cào nhóm từ CSDL: {e}")
        return None


def get_scraping_accounts(
    account_uid: Optional[str] = None,
    account_uids: Optional[List[str]] = None,
    owner: str | None = None,
) -> List[Dict[str, Any]]:
    """
    Trả về danh sách tài khoản ứng viên theo thứ tự ưu tiên để quét nhóm Facebook:
    - Ưu tiên `account_uid` và các UID trong `account_uids` (nếu có).
    - Tự động loại trùng lặp, giữ nguyên thứ tự người dùng đã chọn.
    - Nếu không truyền UID cụ thể (hoặc để dự phòng thêm), bổ sung các tài khoản LIVE/NEW có cookie trong CSDL.
    """
    ordered_uids: List[str] = []
    seen_uids: Set[str] = set()
    for raw_uid in [account_uid, *(account_uids or [])]:
        uid = str(raw_uid or "").strip()
        if uid and uid not in seen_uids:
            seen_uids.add(uid)
            ordered_uids.append(uid)

    candidates: List[Dict[str, Any]] = []
    added_uids: Set[str] = set()
    try:
        from core.database.connection import db

        for uid in ordered_uids:
            acc = db.fetch_one(
                """SELECT id, uid, user_id, cookie, proxy, profile_name, status
                   FROM accounts WHERE uid = ? AND user_id IS NOT DISTINCT FROM ? LIMIT 1""",
                (uid, owner),
            )
            if acc and str(acc.get("uid") or "").strip():
                acc_uid = str(acc["uid"]).strip()
                if acc_uid not in added_uids:
                    added_uids.add(acc_uid)
                    candidates.append(acc)

        if not ordered_uids:
            rows = db.fetch_all(
                """SELECT id, uid, user_id, cookie, proxy, profile_name, status FROM accounts
                   WHERE user_id IS NOT DISTINCT FROM ? AND cookie IS NOT NULL AND status != 'DIE'
                   ORDER BY id ASC""",
                (owner,),
            ) or []
            if not rows:
                rows = db.fetch_all(
                    """SELECT id, uid, user_id, cookie, proxy, profile_name, status FROM accounts
                       WHERE user_id IS NOT DISTINCT FROM ? ORDER BY id ASC""",
                    (owner,),
                ) or []
            for acc in rows:
                acc_uid = str(acc.get("uid") or "").strip()
                if acc_uid and acc_uid not in added_uids:
                    added_uids.add(acc_uid)
                    candidates.append(acc)
    except Exception as e:
        logger.warning(f"Lỗi khi truy vấn danh sách tài khoản cào nhóm từ CSDL: {e}")

    if not candidates:
        fallback = get_scraping_account(account_uid, owner)
        if fallback:
            candidates.append(fallback)
    return candidates


def search_facebook_via_browser(
    keyword: str,
    account_uid: Optional[str] = None,
    max_results: int = 10,
    owner: str | None = None,
    account_uids: Optional[List[str]] = None,
    frequency_filter: str = "all",
    member_filter: str = "all",
    group_type: str = "all",
    membership_filter: str = "all",
) -> List[Dict[str, Any]]:
    """
    Quét trực tiếp nhóm Facebook bằng tài khoản thật qua Chrome.
    - Thử lần lượt từng tài khoản đã chọn (hoặc tài khoản hợp lệ trong CSDL).
    - Nếu tài khoản đầu bị Facebook chuyển sang trang xác minh/đăng nhập, tự động chuyển sang tài khoản dự phòng tiếp theo.
    - Chỉ báo lỗi xác minh nếu tất cả tài khoản ứng viên đều bị yêu cầu xác minh/đăng nhập.
    """
    clean_keyword = keyword.strip()
    if not clean_keyword:
        return []

    candidates = get_scraping_accounts(account_uid=account_uid, account_uids=account_uids, owner=owner)
    if not candidates:
        logger.warning("Không tìm thấy tài khoản Facebook nào trong CSDL để cào dữ liệu nhóm.")
        return []

    auth_failed_uids: List[str] = []
    last_auth_error: Optional[GroupSearchAuthenticationRequired] = None
    has_any_filter = any(
        value != "all"
        for value in (member_filter, group_type, membership_filter, frequency_filter)
    )

    for idx, account in enumerate(candidates):
        target_uid = str(account.get("uid") or "").strip()
        if not target_uid:
            continue
        try:
            if not has_any_filter:
                return _search_facebook_via_single_account(clean_keyword, account, max_results)
            return _search_facebook_via_single_account(
                clean_keyword,
                account,
                max_results,
                include_activity=bool(frequency_filter and frequency_filter != "all"),
                member_filter=member_filter,
                group_type=group_type,
                membership_filter=membership_filter,
                frequency_filter=frequency_filter,
            )
        except GroupSearchAuthenticationRequired as exc:
            auth_failed_uids.append(target_uid)
            last_auth_error = exc
            if idx + 1 < len(candidates):
                logger.warning(
                    f"[{target_uid}] Bị chuyển tới trang xác minh/đăng nhập khi quét nhóm, "
                    "chuyển sang tài khoản dự phòng tiếp theo..."
                )
            continue

    if last_auth_error is not None:
        uid_note = f" ({', '.join(auth_failed_uids)})" if auth_failed_uids else ""
        raise GroupSearchAuthenticationRequired(
            f"Tài khoản Facebook dùng để quét{uid_note} đã bị chuyển tới trang xác minh/đăng nhập. "
            "Hãy mở tài khoản này trong Quản lý tài khoản, hoàn tất xác minh Facebook rồi quét lại."
        )
    return []


def _search_facebook_via_single_account(
    clean_keyword: str,
    account: Dict[str, Any],
    max_results: int = 10,
    include_activity: bool = False,
    *,
    member_filter: str = "all",
    group_type: str = "all",
    membership_filter: str = "all",
    frequency_filter: str = "all",
) -> List[Dict[str, Any]]:
    """Thực thi quét nhóm Facebook bằng 1 tài khoản cụ thể qua Chrome."""
    target_uid = str(account.get("uid") or "").strip()
    if not target_uid:
        return []

    owner = account.get("user_id")
    cookie_str = account.get("cookie") or ""
    proxy = account.get("proxy")

    driver = None
    reusable_driver = False
    keep_driver = False
    lock = None
    acquired_lock = False

    try:
        from core.browser import (
            get_active_drivers,
            get_profile_lock,
            load_cookies,
            open_browser,
            unregister_active_driver,
        )

        lock = get_profile_lock(target_uid, owner=owner)
        acquired_lock = lock.acquire(timeout=8)
        if not acquired_lock:
            logger.warning("[%s] Profile is busy with another task.", target_uid)
            return []

        active_drivers = get_active_drivers(target_uid, owner=owner)
        if active_drivers:
            driver = active_drivers[0]
            try:
                # Registry có thể còn giữ driver sau khi cửa sổ Chrome/session đã bị đóng.
                _ = driver.current_url
                reusable_driver = bool(getattr(driver, "_group_source_reusable", False))
                if reusable_driver:
                    _cancel_group_source_driver_expiry(driver)
                logger.info(f"[{target_uid}] Tận dụng trình duyệt Chrome đang mở để cào nhóm.")
            except Exception as exc:
                logger.warning(f"[{target_uid}] Chrome session cũ không còn hợp lệ, mở session mới: {exc}")
                unregister_active_driver(driver)
                driver = None
                active_drivers = []
        if not active_drivers:
            logger.info(f"[{target_uid}] Khởi động Chrome để cào dữ liệu nhóm cho từ khóa '{clean_keyword}'...")
            driver = open_browser(
                uid=target_uid,
                owner=owner,
                proxy=proxy,
                scope="group_scraper",
                headless=True,
                verify_egress=False,
                allow_direct_fallback=True,
            )
            reusable_driver = True
            driver._group_source_reusable = True
            driver._group_source_profile_lock = lock

            if cookie_str:
                load_cookies(driver, cookie_str)

        # Điều hướng tìm kiếm nhóm trên Facebook
        search_term = urllib.parse.quote(clean_keyword)
        search_url = f"https://www.facebook.com/search/groups/?q={search_term}"
        logger.info(f"[{target_uid}] Truy cập: {search_url}")
        from selenium.common.exceptions import TimeoutException

        try:
            driver.set_page_load_timeout(25)
        except Exception:
            pass
        try:
            driver.get(search_url)
        except TimeoutException:
            logger.warning("[%s] Facebook search navigation timed out; checking loaded group results.", target_uid)
        for _ in range(16):
            current_url = (driver.current_url or "").lower()
            if "/checkpoint/" in current_url or "/login/" in current_url:
                break
            result_count = driver.execute_script(
                "return (document.querySelector('[role=main]') || document)"
                ".querySelectorAll('a[href*=\"/groups/\"]').length;"
            ) or 0
            if result_count >= min(8, max_results):
                break
            time.sleep(0.25)
        current_url = (driver.current_url or "").lower()
        if "/checkpoint/" in current_url or "/login/" in current_url:
            raise GroupSearchAuthenticationRequired(
                "Tài khoản Facebook dùng để quét đã bị chuyển tới trang xác minh/đăng nhập. "
                "Hãy mở tài khoản này trong Quản lý tài khoản, hoàn tất xác minh Facebook rồi quét lại."
            )

        # Trích xuất dữ liệu thẻ nhóm bằng JavaScript DOM Inspector
        js_extract_script = """
        const results = [];
        const seen = new Set();
        const searchRoot = document.querySelector('[role="main"]') || document.querySelector('main') || document;
        const anchors = Array.from(searchRoot.querySelectorAll('a[href*="/groups/"]'));
        
        for (const a of anchors) {
            const rawHref = a.getAttribute('href') || a.href || '';
            if (!rawHref.includes('/groups/')) continue;
            
            // Lọc các URL không phải link trang chủ nhóm (loại bỏ các tab tìm kiếm /groups/search)
            const badPatterns = [
                '/search/', '/groups/search', '/user/', '/my_groups/', '/your_groups/',
                '/permalink/', '/posts/', '/hashtag/', '/events/', '/media/', '/about/',
                '/members/', '/files/', '/photos/', '/videos/', '/buy_sell_discussion/',
                '/edit/', '/member-requests/', '/categories/', '/feed/', '/discover/', '/joins/'
            ];
            if (badPatterns.some(bad => rawHref.includes(bad))) continue;
            
            let fullHref = a.href || rawHref;
            try {
                const u = new URL(fullHref, window.location.origin);
                fullHref = u.origin + u.pathname;
            } catch(e) {
                fullHref = fullHref.split('?')[0];
            }
            fullHref = fullHref.replace(/\\/+$/, '');
            
            // Loại bỏ các đường dẫn hệ thống và tab menu Facebook
            if (
                fullHref.endsWith('/groups') ||
                fullHref.endsWith('/groups/feed') ||
                fullHref.endsWith('/groups/discover') ||
                fullHref.endsWith('/groups/create') ||
                fullHref.includes('/search/')
            ) {
                continue;
            }

            // Kiểm tra slug nhóm hợp lệ
            const groupParts = fullHref.split('/groups/')[1] ? fullHref.split('/groups/')[1].split('/') : [];
            const groupSlug = (groupParts[0] || '').toLowerCase().trim();
            const systemSlugs = [
                'search', 'feed', 'discover', 'create', 'joins', 'notifications',
                'categories', 'explore', 'manage', 'my_groups', 'your_groups',
                'groups_home', 'group_posts'
            ];
            if (!groupSlug || systemSlugs.includes(groupSlug)) continue;
            
            if (seen.has(fullHref)) continue;
            
            // Tìm container chứa thông tin thẻ nhóm
            let container = a;
            let fallbackContainer = a;
            for (let i = 0; i < 6; i++) {
                if (container.parentElement && container.parentElement !== document.body) {
                    container = container.parentElement;
                    const text = container.innerText || '';
                    if (text.trim() && text.length < 500) fallbackContainer = container;
                    if (text.includes('thành viên') || text.includes('members') || text.includes('bài viết') || text.includes('posts')) {
                        break;
                    }
                }
            }
            // Facebook does not always show member/post counts on result cards.
            // Keep a named group link and let the relevance filter validate it.
            if (!(container.innerText || '').trim()) container = fallbackContainer;
            
            const cardText = container.innerText || a.innerText || '';
            const lines = cardText.split('\\n').map(l => l.trim()).filter(Boolean);
            
            let name = a.innerText.trim();
            if (!name || name.length < 2) {
                name = lines.length > 0 ? lines[0] : '';
            }

            // Bỏ qua các nhãn menu của Facebook (ví dụ: Tất cả, Bài viết trong nhóm)
            const rawName = (name || '').trim().toLowerCase();
            const menuNames = ['tất cả', 'bài viết trong nhóm', 'nhóm', 'bài viết', 'mọi người', 'trang', 'ảnh', 'video', 'tìm kiếm'];
            if (menuNames.includes(rawName)) continue;
            
            let privacy = 'unknown';
            let privacyLocked = false;
            let membershipStatus = 'unknown';
            let members = '—';
            let frequency = '—';

            // Kiểm tra nút hành động thực tế trong thẻ nhóm trước khi suy luận từ văn bản mô tả.
            const actionEls = Array.from(container.querySelectorAll('[role="button"], button, a[role="button"]'));
            for (const btn of actionEls) {
                const btnText = (btn.innerText || '').toLowerCase().replace(/\\s+/g, ' ').trim();
                const btnAria = (btn.getAttribute('aria-label') || '').toLowerCase().replace(/\\s+/g, ' ').trim();
                for (const candidate of [btnText, btnAria]) {
                    if (!candidate) continue;
                    if (
                        candidate.includes('hủy yêu cầu') ||
                        candidate.includes('cancel request') ||
                        candidate === 'requested' ||
                        candidate === 'đã gửi yêu cầu'
                    ) {
                        continue;
                    }
                    if (
                        candidate === 'truy cập' || candidate === 'visit' ||
                        candidate === 'đã tham gia' || candidate === 'joined' ||
                        candidate === 'xem nhóm' || candidate === 'view group' ||
                        /^(truy cập|visit|đã tham gia|joined)(\\s|$)/.test(candidate)
                    ) {
                        membershipStatus = 'joined';
                        break;
                    }
                    if (
                        candidate === 'tham gia nhóm' || candidate === 'join group' ||
                        candidate === 'tham gia' || candidate === 'join' ||
                        candidate === 'chưa tham gia' || candidate === 'not joined'
                    ) {
                        membershipStatus = 'not_joined';
                        break;
                    }
                }
                if (membershipStatus !== 'unknown') break;
            }

            for (let lineIdx = 0; lineIdx < lines.length; lineIdx++) {
                const line = lines[lineIdx];
                const lower = line.toLowerCase();
                const trimmed = lower.trim();

                // Chỉ phân tích các token phân tách bằng · / • / | hoặc dòng badge độc lập để tránh khớp nhầm tên nhóm/mô tả.
                if (!privacyLocked) {
                    const tokens = trimmed.split(/[·•|]/).map(t => t.trim()).filter(Boolean);
                    for (const tok of tokens) {
                        if (/^(nhóm riêng tư|riêng tư|nhóm kín|private|private group|closed|closed group)$/.test(tok)) {
                            privacy = 'private';
                            privacyLocked = true;
                            break;
                        }
                        if (/^(nhóm công khai|công khai|public|public group)$/.test(tok)) {
                            privacy = 'public';
                            privacyLocked = true;
                            break;
                        }
                    }
                    if (!privacyLocked && lineIdx > 0) {
                        const cleanLine = lower.replace(/quyền riêng tư|privacy policy|chính sách quyền riêng tư/g, '');
                        if (/\\b(nhóm riêng tư|private group|nhóm kín|closed group)\\b/.test(cleanLine)) {
                            privacy = 'private';
                        } else if (/\\b(nhóm công khai|public group)\\b/.test(cleanLine)) {
                            privacy = 'public';
                        }
                    }
                }

                if (membershipStatus === 'unknown') {
                    const tokens = trimmed.split(/[·•|]/).map(t => t.trim()).filter(Boolean);
                    for (const tok of tokens) {
                        if (/^(đã tham gia|joined|truy cập|visit)$/.test(tok)) {
                            membershipStatus = 'joined';
                            break;
                        }
                        if (/^(chưa tham gia|not joined|tham gia nhóm|join group|tham gia|join)$/.test(tok)) {
                            membershipStatus = 'not_joined';
                            break;
                        }
                    }
                }

                // Tìm số thành viên (vd: 120K thành viên, 50 nghìn thành viên, 1,2 tr thành viên, 150.000 thành viên, 1.2M members)
                const memMatch = line.match(/([\\d]+(?:[.,][\\d]+)*\\s*(?:k|triệu|trieu|nghìn|nghin|ngàn|ngan|tr|m|b|tỷ|ty)?)\\s*(thành viên|members?)/i);
                if (memMatch) {
                    const norm = memMatch[1]
                        .toUpperCase()
                        .replace(/NGHÌN|NGHIN|NGÀN|NGAN/g, 'K')
                        .replace(/TRIỆU|TRIEU|TR/g, 'M')
                        .replace(/TỶ|TY/g, 'B')
                        .replace(/\\s+/g, '');
                    members = /[KMB]$/.test(norm) ? norm : norm + ' thành viên';
                }

                // Tìm tần suất bài đăng (hỗ trợ ngày/tuần/tháng/năm, dấu phân cách hàng nghìn và chữ K)
                const freqMatch =
                    line.match(/([\\d]+(?:[.,][\\d]+)*\\s*(?:k|nghìn)?\\+?\\s*(?:bài viết mới|bài mới|bài viết|bài|new posts?|posts?)?\\s*(?:\\/|mỗi|trên|một|1|trong|per|a)?\\s*(?:ngày|day|tuần|week|tháng|month|năm|year))/i) ||
                    line.match(/(hôm nay có\\s+[\\d.,]+\\s+bài viết mới|[\\d.,]+\\s+(?:bài viết mới|bài mới|new posts?)\\s*(?:hôm nay|today))/i);
                if (freqMatch) {
                    frequency = freqMatch[0].trim();
                }
            }
            
            seen.add(fullHref);
            results.push({
                url: fullHref,
                name: name || 'Nhóm Facebook',
                privacy: privacy,
                membership_status: membershipStatus,
                members: members,
                frequency: frequency
            });
        }
        return results;
        """

        has_restrictive_filter = any(
            value != "all"
            for value in (member_filter, group_type, membership_filter, frequency_filter)
        )
        target_matches = (
            min(max_results * 3, max_results + 60)
            if (include_activity and frequency_filter and frequency_filter != "all")
            else max_results
        )
        if group_type == "private":
            scroll_count = min(300, max(120, max_results * 2))
            max_raw_items = max(3000, max_results * 20)
            stale_limit = 6
            max_duration_seconds = 240.0
        elif has_restrictive_filter:
            scroll_count = min(260, max(30, max_results * 2))
            max_raw_items = max(2500, max_results * 15)
            stale_limit = 6
            max_duration_seconds = 240.0
        else:
            scroll_count = min(60, max(6, (max_results + 5) // 6))
            max_raw_items = max(400, max_results * 4)
            stale_limit = 3
            max_duration_seconds = 120.0

        def live_match_predicate(item: Dict[str, Any]) -> bool:
            return _item_matches_search_filters(
                item,
                keyword=clean_keyword,
                member_filter=member_filter,
                group_type=group_type,
                membership_filter=membership_filter,
                frequency_filter=frequency_filter,
                allow_unknown_frequency=bool(include_activity and frequency_filter and frequency_filter != "all"),
            )

        raw_items = collect_group_search_results(
            driver,
            js_extract_script,
            scroll_count,
            target_matches,
            match_predicate=live_match_predicate,
            max_raw_items=max_raw_items,
            max_duration_seconds=max_duration_seconds,
            stale_limit=stale_limit,
        )
        logger.info(f"[{target_uid}] Trích xuất được {len(raw_items)} nhóm Facebook phù hợp từ DOM.")

        posted_set = get_posted_group_keys(owner)
        parsed_groups: List[Dict[str, Any]] = []

        for item in raw_items:
            clean_url = clean_group_url(item["url"])
            uid = extract_group_identifier(clean_url)
            name = clean_scraped_group_name(item.get("name") or "")
            if not live_match_predicate(item):
                continue

            group_key = f"group_{uid}"
            is_already_posted = (group_key.lower() in posted_set) or (clean_url.lower() in posted_set)
            mem_raw = item.get("members") or "—"
            mem_k = _parse_member_count_k(mem_raw)
            if mem_k >= 1000:
                mem_display = f"{mem_k / 1000:.1f}M"
            elif mem_k >= 1:
                mem_display = f"{mem_k:.1f}K"
            elif mem_k > 0:
                mem_display = f"{int(round(mem_k * 1000))} thành viên"
            else:
                mem_display = str(mem_raw)

            grp_dict = {
                "id": f"{len(parsed_groups) + 1:02d}",
                "key": group_key,
                "name": name or f"Nhóm Facebook [ID: {uid}]",
                "url": clean_url,
                "uid": uid,
                "frequency": item.get("frequency") or "—",
                "members": mem_display,
                "privacy": item.get("privacy") or "unknown",
                "membership_status": item.get("membership_status") or "unknown",
                "already_posted": is_already_posted,
                "mem_num": mem_k,
            }
            parsed_groups.append(grp_dict)
            if len(parsed_groups) >= target_matches:
                break

        if include_activity:
            confirmed_count = sum(
                1
                for group in parsed_groups
                if _item_matches_search_filters(
                    group,
                    keyword=clean_keyword,
                    member_filter=member_filter,
                    group_type=group_type,
                    membership_filter=membership_filter,
                    frequency_filter=frequency_filter,
                    allow_unknown_frequency=False,
                )
            )
            for group in parsed_groups:
                if confirmed_count >= max_results:
                    break
                if group["frequency"] in {"", "—"}:
                    activity = read_group_activity_from_about(driver, group["uid"])
                    if activity:
                        group["frequency"] = activity
                        if _item_matches_search_filters(
                            group,
                            keyword=clean_keyword,
                            member_filter=member_filter,
                            group_type=group_type,
                            membership_filter=membership_filter,
                            frequency_filter=frequency_filter,
                            allow_unknown_frequency=False,
                        ):
                            confirmed_count += 1

        keep_driver = reusable_driver
        return parsed_groups

    except GroupSearchAuthenticationRequired:
        raise
    except Exception as e:
        logger.error(f"Lỗi khi cào nhóm Facebook thật qua trình duyệt: {e}")
        return []
    finally:
        if driver and reusable_driver:
            if keep_driver:
                _schedule_group_source_driver_expiry(driver)
            else:
                with suppress(Exception):
                    driver.quit()
        if acquired_lock and lock:
            with suppress(Exception):
                lock.release()


class GroupSearchAuthenticationRequired(Exception):
    """Facebook redirected the scraping account to login or checkpoint."""


def search_facebook_groups(
    keyword: str,
    max_results: int = 10,
    member_filter: str = "all",
    group_type: str = "all",
    frequency_filter: str = "all",
    account_uid: Optional[str] = None,
    owner: str | None = None,
    membership_filter: str = "all",
    account_uids: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """
    Tìm kiếm nhóm Facebook thật theo từ khóa và bộ lọc.
    Kế thừa nghiệp vụ từ FaceBook_Post_Group.py:905-918.
    Ưu tiên cào dữ liệu thật từ Facebook bằng tài khoản đầu tiên (hoặc tài khoản chỉ định).
    Tự động lọc theo quyền riêng tư, số lượng thành viên, tần suất bài đăng và lịch sử đã đăng.
    """
    clean_keyword = keyword.strip()
    if not clean_keyword:
        return []

    # 1. Cào trực tiếp nhóm Facebook thật bằng trình duyệt Chrome, đếm đủ số lượng theo bộ lọc.
    browser_results = search_facebook_via_browser(
        clean_keyword,
        account_uid,
        max_results,
        owner,
        account_uids=account_uids,
        frequency_filter=frequency_filter,
        member_filter=member_filter,
        group_type=group_type,
        membership_filter=membership_filter,
    )
    if browser_results:
        filtered: List[Dict[str, Any]] = []
        for grp in browser_results:
            clean_name = clean_scraped_group_name(grp.get("name") or "")
            clean_url = clean_group_url(grp.get("url") or "")
            grp["name"] = clean_name
            grp["url"] = clean_url
            if not _item_matches_search_filters(
                grp,
                keyword=clean_keyword,
                member_filter=member_filter,
                group_type=group_type,
                membership_filter=membership_filter,
                frequency_filter=frequency_filter,
                allow_unknown_frequency=False,
            ):
                continue

            filtered.append(grp)
            if len(filtered) >= max_results:
                break

        if filtered:
            for idx, item in enumerate(filtered, 1):
                item["id"] = f"{idx:02d}"
            return filtered

    return []


def get_sample_template() -> str:
    """Nội dung file text danh sách link nhóm mẫu chuẩn."""
    return (
        "# ==========================================================================\n"
        "# DANH SÁCH LINK NHÓM FACEBOOK ĐĂNG BÀI (Mỗi dòng 1 link hoặc UID nhóm)\n"
        "# Hỗ trợ: https://www.facebook.com/groups/<tên_hoặc_uid_nhóm>\n"
        "# Tự động loại bỏ dấu '?' và các tham số ref không cần thiết\n"
        "# ==========================================================================\n"
        "https://www.facebook.com/groups/vieclamonline2024\n"
        "https://www.facebook.com/groups/muabanonline2024\n"
        "https://www.facebook.com/groups/tuyendungctvhn\n"
        "https://www.facebook.com/groups/congdongmarketingvn\n"
        "https://www.facebook.com/groups/khoinghiepkinhdoanh2024\n"
        "https://www.facebook.com/groups/sinhvientimvieclam\n"
        "https://www.facebook.com/groups/chodocu247\n"
        "https://www.facebook.com/groups/freelancervietnam\n"
        "https://www.facebook.com/groups/kinhdoanhonlinevietnam\n"
        "https://www.facebook.com/groups/mebimsuakinhdoanh\n"
        "https://www.facebook.com/groups/timvieclamnhanh24h\n"
        "https://www.facebook.com/groups/hoicongdongthietkeweb\n"
    )
