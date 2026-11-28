"""
=============================================================================
MODULE 11: FACEBOOK PAGE SCANNER - SCANNER ENGINE & HARVEST LOOP
=============================================================================
Triển khai vòng lặp cuộn trang thu hoạch theo batch, khử trùng tuyệt đối bằng
page_key, lưu DB tăng dần theo batch, và quản lý dừng phiên theo đúng Section 3.
"""
from __future__ import annotations

import base64
import json
import logging
import random
import re
import threading
import time
import unicodedata
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import quote_plus

from core.database.connection import db
from .page_source import (
    clean_page_url,
    extract_page_identifier,
    parse_follower_count,
    normalize_hashtag,
    parse_hashtags_input,
    classify_header_action,
    normalize_page_candidate_key,
    calculate_page_relevance_score,
    is_media_facebook_url,
    is_valid_author_candidate_url,
    author_name_looks_like_url,
    author_verify_cache_key,
    purge_invalid_author_cache_keys,
)
from . import verify_cache as _verify_cache
from .entity_classify import (
    build_about_url,
    classify_page_entity,
    should_open_about,
    is_valid_profile_header,
)
from .header_select import author_tab_url_matches

logger = logging.getLogger(__name__)


def _json_default(obj: Any) -> Any:
    """
    Chuyển các kiểu Python không tự JSON-serializable về dạng an toàn khi
    json.dumps(..., default=_json_default):
    - set / frozenset -> list đã sắp xếp (ổn định, không phụ thuộc thứ tự
      duyệt của set — đây là nguyên nhân lỗi "Object of type set is not
      JSON serializable" ở luồng HASHTAG, nơi matched_hashtags là set).
    - datetime / date -> chuỗi ISO.
    """
    if isinstance(obj, (set, frozenset)):
        return sorted(obj, key=lambda v: str(v))
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    raise TypeError(
        f"Object of type {type(obj).__name__} is not JSON serializable"
    )


def _dumps_json(value: Any) -> str:
    """json.dumps an toàn cho dữ liệu quét (page dict, settings, evidence)."""
    return json.dumps(value, ensure_ascii=False, default=_json_default)

# Quản lý cờ dừng / tạm dừng phiên (pause ≠ stop — chỉ dẫn 1.1)
_ACTIVE_STOP_EVENTS: Dict[int, threading.Event] = {}
_ACTIVE_PAUSE_EVENTS: Dict[int, threading.Event] = {}  # set = đang PAUSED
_ACTIVE_SESSIONS_LOCK = threading.Lock()
# Phiên mà worker ĐÃ treo hẳn tại điểm an toàn (checkpoint đã lưu) — UI chỉ mở nút "Tiếp tục" khi có mặt ở đây
_PARKED_SESSIONS: Set[int] = set()


def is_pause_requested(session_id: int) -> bool:
    """Người dùng đã bấm Tạm dừng phiên này (worker có thể chưa tới điểm an toàn)."""
    with _ACTIVE_SESSIONS_LOCK:
        pause_ev = _ACTIVE_PAUSE_EVENTS.get(session_id)
        return bool(pause_ev and pause_ev.is_set())


def is_pause_settled(session_id: int) -> bool:
    """Worker của phiên đã dừng hẳn tại điểm an toàn chưa (đang treo trong vòng chờ tạm dừng)."""
    with _ACTIVE_SESSIONS_LOCK:
        return session_id in _PARKED_SESSIONS


# Heartbeat: mỗi engine (mỗi máy) ghi heartbeat_at cho các phiên nó đang chạy.
# Phiên RUNNING/PAUSED quá lâu không heartbeat = engine đã tắt → mồ côi (browser_session).
HEARTBEAT_INTERVAL_SEC = 30
_HEARTBEAT_THREAD: Optional[threading.Thread] = None
_HEARTBEAT_GUARD = threading.Lock()


def get_local_active_session_ids() -> List[int]:
    """Phiên đang có worker chạy trong CHÍNH tiến trình này."""
    with _ACTIVE_SESSIONS_LOCK:
        return list(_ACTIVE_STOP_EVENTS.keys())


def _heartbeat_once() -> int:
    ids = get_local_active_session_ids()
    if not ids:
        return 0
    db.execute(
        """
        UPDATE page_scan_sessions SET heartbeat_at = NOW()
        WHERE id = ANY(%s) AND status IN ('RUNNING', 'PAUSED')
        """,
        (ids,),
    )
    return len(ids)


def _heartbeat_loop() -> None:
    while True:
        time.sleep(HEARTBEAT_INTERVAL_SEC)
        try:
            _heartbeat_once()
        except Exception as exc:
            logger.debug(f"[Scanner] heartbeat: {exc}")


def ensure_session_heartbeat() -> None:
    """Khởi động (1 lần / tiến trình) luồng nền ghi heartbeat cho phiên đang chạy."""
    global _HEARTBEAT_THREAD
    with _HEARTBEAT_GUARD:
        if _HEARTBEAT_THREAD is not None and _HEARTBEAT_THREAD.is_alive():
            return
        _HEARTBEAT_THREAD = threading.Thread(
            target=_heartbeat_loop, daemon=True, name="page_scan_heartbeat"
        )
        _HEARTBEAT_THREAD.start()


def request_stop_session(session_id: int) -> bool:
    """Dừng hẳn phiên (DỪNG KHẨN CẤP). Đồng thời gỡ pause nếu đang treo."""
    with _ACTIVE_SESSIONS_LOCK:
        pause_ev = _ACTIVE_PAUSE_EVENTS.get(session_id)
        if pause_ev:
            pause_ev.clear()
        event = _ACTIVE_STOP_EVENTS.get(session_id)
        if event:
            event.set()
            return True
    return False


def request_pause_session(session_id: int) -> bool:
    """Tạm dừng tại điểm an toàn (không dùng stop event)."""
    with _ACTIVE_SESSIONS_LOCK:
        if session_id not in _ACTIVE_STOP_EVENTS:
            return False
        if session_id not in _ACTIVE_PAUSE_EVENTS:
            _ACTIVE_PAUSE_EVENTS[session_id] = threading.Event()
        _ACTIVE_PAUSE_EVENTS[session_id].set()
    try:
        db.execute(
            "UPDATE page_scan_sessions SET status = 'PAUSED' WHERE id = %s AND status = 'RUNNING'",
            (session_id,),
        )
    except Exception as exc:
        logger.warning(f"[Scanner] Không cập nhật PAUSED cho phiên #{session_id}: {exc}")
    return True


def request_resume_session(session_id: int) -> bool:
    """Tiếp tục đúng phiên đang PAUSED."""
    with _ACTIVE_SESSIONS_LOCK:
        pause_ev = _ACTIVE_PAUSE_EVENTS.get(session_id)
        if pause_ev:
            pause_ev.clear()
        if session_id not in _ACTIVE_STOP_EVENTS:
            return False
    try:
        db.execute(
            "UPDATE page_scan_sessions SET status = 'RUNNING' WHERE id = %s AND status = 'PAUSED'",
            (session_id,),
        )
    except Exception as exc:
        logger.warning(f"[Scanner] Không cập nhật RUNNING cho phiên #{session_id}: {exc}")
    return True


# Thời điểm ghi log gần nhất của mỗi phiên — dùng để báo "vẫn đang chạy" khi im lặng lâu
_LAST_LOG_AT: Dict[int, float] = {}


def append_session_log(
    session_id: int,
    message: str,
    level: str = "info",
    max_lines: int = 500,
) -> None:
    """Lưu log kèm phiên (tối đa ~500 dòng gần nhất) — reload vẫn còn lịch sử."""
    _LAST_LOG_AT[session_id] = time.time()
    try:
        row = db.fetch_one(
            "SELECT logs FROM page_scan_sessions WHERE id = %s",
            (session_id,),
        )
        logs: List[Dict[str, Any]] = []
        raw = (row or {}).get("logs")
        if raw:
            if isinstance(raw, str):
                try:
                    logs = json.loads(raw) or []
                except Exception:
                    logs = []
            elif isinstance(raw, list):
                logs = list(raw)
        logs.append(
            {
                "ts": datetime.now().strftime("%H:%M:%S"),
                "level": level,
                "message": str(message)[:1000],
            }
        )
        logs = logs[-max_lines:]
        db.execute(
            "UPDATE page_scan_sessions SET logs = %s WHERE id = %s",
            (_dumps_json(logs), session_id),
        )
    except Exception as exc:
        logger.debug(f"[Scanner] append_session_log #{session_id}: {exc}")


def _wait_if_paused_timed(
    session_id: int,
    stop_event: threading.Event,
    poll_sec: float = 0.4,
) -> Tuple[bool, float]:
    """
    Treo tại điểm an toàn khi pause. Trả (bị_stop, số_giây_đã_treo).
    Nơi gọi dùng số giây treo để lùi mốc idle / timeout — thời gian tạm dừng
    không được tính là "không có kết quả mới" hay "chạy quá lâu".
    """
    paused_since: Optional[float] = None
    try:
        while True:
            with _ACTIVE_SESSIONS_LOCK:
                pause_ev = _ACTIVE_PAUSE_EVENTS.get(session_id)
                paused = bool(pause_ev and pause_ev.is_set())
                if paused:
                    _PARKED_SESSIONS.add(session_id)
                else:
                    _PARKED_SESSIONS.discard(session_id)
            if not paused:
                waited = (time.time() - paused_since) if paused_since is not None else 0.0
                if waited >= 1:
                    append_session_log(
                        session_id,
                        f"Tiếp tục sau {waited:.0f}s tạm dừng (không tính vào idle / timeout)",
                        "info",
                    )
                return False, waited
            if paused_since is None:
                paused_since = time.time()
                append_session_log(
                    session_id,
                    "Đã tạm dừng tại điểm an toàn (đã lưu tiến độ) — có thể bấm Tiếp tục.",
                    "info",
                )
            if stop_event.is_set():
                return True, time.time() - paused_since
            time.sleep(poll_sec)
    finally:
        with _ACTIVE_SESSIONS_LOCK:
            _PARKED_SESSIONS.discard(session_id)


def pick_page_delay(
    min_s: Optional[float],
    max_s: Optional[float],
    fallback_s: float = 2.0,
) -> float:
    """Giãn cách giữa 2 Page: ngẫu nhiên trong [min_s, max_s]; không có khoảng → fallback_s."""
    if min_s is None and max_s is None:
        return max(0.0, float(fallback_s or 0))
    lo = max(0.0, float(min_s if min_s is not None else max_s))
    hi = max(lo, float(max_s if max_s is not None else lo))
    return random.uniform(lo, hi)


def sleep_page_delay(delay_s: float, stop_event: threading.Event) -> bool:
    """Chờ giãn cách giữa 2 Page; bấm dừng thì thoát ngay. Trả True nếu bị stop."""
    if delay_s <= 0:
        return stop_event.is_set()
    return stop_event.wait(delay_s)


def _wait_if_paused(session_id: int, stop_event: threading.Event) -> bool:
    """Như _wait_if_paused_timed nhưng chỉ trả True nếu bị stop trong lúc pause."""
    return _wait_if_paused_timed(session_id, stop_event)[0]


def _dom_scroll_metrics(driver) -> Tuple[frozenset, int, int]:
    """Lấy chữ ký page_key hiện có + scrollY + scrollHeight."""
    cards = extract_page_cards_from_driver(driver)
    keys = frozenset(c["page_key"] for c in cards if c.get("page_key"))
    try:
        metrics = driver.execute_script(
            "return [window.scrollY || 0, document.documentElement.scrollHeight || document.body.scrollHeight || 0];"
        )
        scroll_y = int(metrics[0] or 0)
        scroll_h = int(metrics[1] or 0)
    except Exception:
        scroll_y, scroll_h = 0, 0
    return keys, scroll_y, scroll_h


def _scroll_results_step(driver, use_container: bool = False) -> None:
    """Cuộn 1 nấc ~85% viewport; tuỳ chọn cuộn container gần thẻ kết quả."""
    if use_container:
        try:
            driver.execute_script(
                """
                const links = Array.from(document.querySelectorAll('a[href*="facebook.com/"]'));
                let el = null;
                for (const a of links) {
                  const href = (a.getAttribute('href') || '');
                  if (/search|login|watch|marketplace|gaming|events|help/.test(href)) continue;
                  let p = a.parentElement;
                  while (p && p !== document.body) {
                    const st = window.getComputedStyle(p);
                    const oy = st.overflowY;
                    if ((oy === 'auto' || oy === 'scroll') && p.scrollHeight > p.clientHeight + 40) {
                      el = p; break;
                    }
                    p = p.parentElement;
                  }
                  if (el) break;
                }
                if (el) {
                  el.scrollBy(0, Math.floor(el.clientHeight * 0.85));
                  return true;
                }
                window.scrollBy(0, window.innerHeight * 0.85);
                return false;
                """
            )
            return
        except Exception:
            pass
    driver.execute_script("window.scrollBy(0, window.innerHeight * 0.85);")


def _nudge_feed(driver, use_container: bool = False, stop_event: Optional[threading.Event] = None) -> None:
    """
    Feed FB đứng (cuộn mà không tải thêm bài) → cuộn lên ~2 màn rồi xuống đáy để đánh thức
    lazy-load (giống thao tác tay). Lỗi gì cũng bỏ qua — không làm hỏng phiên.
    """
    def _pause(sec: float) -> bool:
        if stop_event is not None:
            return stop_event.wait(sec)
        time.sleep(sec)
        return False

    try:
        driver.execute_script("window.scrollBy(0, -Math.floor(window.innerHeight * 2));")
        if _pause(1.5):
            return
        driver.execute_script(
            "window.scrollTo(0, document.documentElement.scrollHeight || document.body.scrollHeight || 0);"
        )
        if use_container:
            _scroll_results_step(driver, use_container=True)
        _pause(2.5)
    except Exception:
        pass


def _wait_dom_settle_after_scroll(
    driver,
    keys_before: frozenset,
    scroll_h_before: int,
    timeout_sec: float = 6.0,
    poll_sec: float = 0.5,
) -> None:
    """
    Sau scroll: poll tối đa ~6s đến khi tập page_key hoặc scrollHeight đổi.
    Hết giờ vẫn tiếp tục — không treo phiên.
    """
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        time.sleep(poll_sec)
        keys_now, _, h_now = _dom_scroll_metrics(driver)
        if keys_now != keys_before or h_now != scroll_h_before:
            return


BLOCKED_ACCOUNT_STATUSES = ("DIE", "CHECKPOINT", "ERROR")


PROFILE_LOCK_WAIT_SEC = 30.0


def accounts_owner_for(owner_key: Optional[str]) -> Optional[str]:
    """
    owner_key của Module 11 → giá trị accounts.user_id (cùng quy ước Module 02):
    'system' / rỗng = chưa đăng nhập = user_id NULL.
    """
    owner = str(owner_key or "").strip()
    return None if not owner or owner == "system" else owner


def get_scraping_account(
    account_uid: Optional[str] = None,
    owner_key: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """
    Lấy tài khoản quét từ Module 02 — CHỈ trong số acc của đúng owner (như Module 02/07):
    - Có account_uid: đúng nick đó của owner. Không thuộc owner hoặc đang
      DIE/CHECKPOINT/ERROR → ValueError (API trả 422), không âm thầm đổi sang nick khác.
    - Không có account_uid: BẮT BUỘC người dùng phải chọn tài khoản, không tự ý chọn nick đầu tiên.
      Nếu account_uid rỗng -> raise ValueError("Chưa chọn tài khoản")
    """
    owner = accounts_owner_for(owner_key)
    uid = str(account_uid or "").strip()

    if not uid:
        raise ValueError("Chưa chọn tài khoản")

    try:
        acc = db.fetch_one(
            """
            SELECT id, uid, user_id, cookie, proxy, profile_name, status
            FROM accounts
            WHERE uid = %s AND user_id IS NOT DISTINCT FROM %s
            LIMIT 1
            """,
            (uid, owner),
        )
    except Exception as exc:
        logger.warning(f"[Scanner] Lỗi truy vấn tài khoản cào {uid}: {exc}")
        return None
    if not acc:
        raise ValueError(f"Tài khoản {uid} không tồn tại hoặc không thuộc về bạn")
    status = str(acc.get("status") or "").strip().upper()
    if status in BLOCKED_ACCOUNT_STATUSES:
        raise ValueError(f"Tài khoản {uid} đang ở trạng thái {status} — không dùng để quét")
    return acc


def resolve_scan_accounts(
    account_uids: Optional[List[str]] = None,
    account_uid: Optional[str] = None,
    owner_key: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Danh sách acc dùng cho 1 phiên (xoay vòng), theo đúng thứ tự người dùng chọn.
    - Không tự động chọn acc nếu người dùng chưa chọn.
    - Bắt buộc phải có account_uids hoặc account_uid hợp lệ.
    - Nếu không có: raise ValueError("Chưa chọn tài khoản")
    - Acc không thuộc owner / DIE / CHECKPOINT bị loại; nếu không còn acc nào → ValueError
    """
    raw = [str(u or "").strip() for u in (account_uids or [])]
    if not any(raw) and account_uid:
        raw = [str(account_uid).strip()]
    uids: List[str] = []
    for u in raw:
        if u and u not in uids:
            uids.append(u)
    if not uids:
        raise ValueError("Chưa chọn tài khoản")

    accounts: List[Dict[str, Any]] = []
    errors: List[str] = []
    for u in uids:
        try:
            acc = get_scraping_account(u, owner_key=owner_key)
        except ValueError as exc:
            errors.append(str(exc))
            continue
        if acc:
            accounts.append(acc)
    if not accounts and errors:
        raise ValueError(errors[0])
    if not accounts:
        raise ValueError("Chưa chọn tài khoản")
    return accounts


def create_scan_session(
    owner_key: str,
    keyword: Optional[str],
    account_uid: Optional[str],
    source_type: str,
    max_results: int = 100,
    settings: Optional[Dict[str, Any]] = None,
    campaign_id: Optional[str] = None,
) -> int:
    """Khởi tạo bản ghi phiên quét mới trong CSDL với trạng thái RUNNING."""
    settings_str = _dumps_json(settings or {})
    query = """
    INSERT INTO page_scan_sessions (
        owner_key, keyword, account_uid, source_type, status,
        max_results, total_seen, total_unique, total_duplicates,
        total_sponsored, batches_count, duration_seconds, settings,
        campaign_id, logs,
        heartbeat_at, started_at, created_at
    ) VALUES (
        %s, %s, %s, %s, 'RUNNING',
        %s, 0, 0, 0,
        0, 0, 0, %s,
        %s, %s,
        NOW(), NOW(), NOW()
    ) RETURNING id;
    """
    ensure_session_heartbeat()
    row = db.fetch_one(
        query,
        (
            owner_key,
            keyword,
            account_uid,
            source_type.upper(),
            max_results,
            settings_str,
            campaign_id,
            _dumps_json([]),
        ),
    )
    if not row:
        raise RuntimeError("Không thể tạo phiên quét trong CSDL")
    return int(row["id"])


def finalize_scan_session(
    session_id: int,
    status: str,
    stop_reason: str,
    total_seen: int,
    total_unique: int,
    total_duplicates: int,
    total_sponsored: int,
    batches_count: int,
    duration_seconds: int,
    error_message: Optional[str] = None,
):
    """Cập nhật trạng thái cuối cùng và thống kê tổng kết cho phiên quét."""
    query = """
    UPDATE page_scan_sessions
    SET status = %s,
        stop_reason = %s,
        total_seen = %s,
        total_unique = %s,
        total_duplicates = %s,
        total_sponsored = %s,
        batches_count = %s,
        duration_seconds = %s,
        error_message = %s,
        finished_at = NOW()
    WHERE id = %s
    """
    db.execute(
        query,
        (
            status,
            stop_reason,
            total_seen,
            total_unique,
            total_duplicates,
            total_sponsored,
            batches_count,
            duration_seconds,
            error_message,
            session_id,
        ),
    )


def save_batch_pages(
    session_id: int,
    owner_key: str,
    batch_index: int,
    pages: List[Dict[str, Any]],
    account_uid: Optional[str],
    source_type: str = "SEARCH",
) -> Tuple[int, int]:
    """
    Lưu tăng dần các trang cào được vào kho scanned_pages và page_scan_session_pages.
    Trả về: (số trang mới toàn cục, số trang đã tồn tại từ trước).
    """
    if not pages:
        return (0, 0)

    new_global_count = 0
    existing_count = 0

    for page in pages:
        page_key = page.get("page_key")
        if not page_key:
            continue

        # page của luồng HASHTAG chứa matched_hashtags là set -> phải dumps
        # qua _dumps_json (có default chuyển set thành list), dumps thường sẽ
        # ném TypeError "Object of type set is not JSON serializable".
        raw_data_str = _dumps_json(page)
        is_verified = page.get("is_verified")
        is_sponsored = bool(page.get("is_sponsored", False))

        # Trích các trường chấm điểm relevance (nếu nguồn là HASHTAG)
        rel_score = int(page.get("relevance_score") or 0)
        rel_status = str(page.get("relevance_status") or "RELEVANT")
        matched_tags = page.get("matched_hashtags")
        if isinstance(matched_tags, (list, set, frozenset)):
            # sorted: thứ tự ổn định, không để thứ tự duyệt set thay đổi dữ liệu
            matched_tags = ", ".join(sorted(str(t) for t in matched_tags))
        hashtag_post_count = int(page.get("hashtag_post_count") or 0)

        evidence = page.get("evidence_posts")
        if isinstance(evidence, (list, dict)):
            evidence = _dumps_json(evidence)
        latest_post_at = str(page.get("latest_post_at") or "")

        # 1. Upsert vào kho tổng scanned_pages
        detail_scanned = page.get("detail_status") == "SCANNED"
        upsert_query = """
        INSERT INTO scanned_pages (
            owner_key, page_key, page_name, page_url, avatar_url,
            category, phone, follower_count, follower_text, is_verified,
            is_sponsored, identifier_quality, relevance_score, relevance_status,
            matched_hashtags, hashtag_post_count, first_found_by_account_uid,
            first_source_type, first_session_id, raw_data,
            email, website, address, description,
            detail_status, detail_scanned_at, detail_session_id,
            created_at, updated_at
        ) VALUES (
            %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s,
            %s, %s, %s, %s,
            %s, %s, %s,
            %s, %s, %s,
            %s, %s, %s, %s,
            %s, %s, %s,
            NOW(), NOW()
        )
        ON CONFLICT (owner_key, page_key) DO UPDATE
        SET page_name = COALESCE(EXCLUDED.page_name, scanned_pages.page_name),
            page_url = EXCLUDED.page_url,
            avatar_url = COALESCE(EXCLUDED.avatar_url, scanned_pages.avatar_url),
            category = CASE
                WHEN EXCLUDED.detail_status = 'SCANNED' THEN NULLIF(EXCLUDED.category, '')
                ELSE COALESCE(NULLIF(EXCLUDED.category, ''), scanned_pages.category)
            END,
            phone = CASE
                WHEN EXCLUDED.detail_status = 'SCANNED' THEN EXCLUDED.phone
                ELSE COALESCE(EXCLUDED.phone, scanned_pages.phone)
            END,
            email = CASE
                WHEN EXCLUDED.detail_status = 'SCANNED' THEN EXCLUDED.email
                ELSE COALESCE(EXCLUDED.email, scanned_pages.email)
            END,
            website = CASE
                WHEN EXCLUDED.detail_status = 'SCANNED' THEN EXCLUDED.website
                ELSE COALESCE(EXCLUDED.website, scanned_pages.website)
            END,
            address = CASE
                WHEN EXCLUDED.detail_status = 'SCANNED' THEN EXCLUDED.address
                ELSE COALESCE(EXCLUDED.address, scanned_pages.address)
            END,
            description = CASE
                WHEN EXCLUDED.detail_status = 'SCANNED' THEN EXCLUDED.description
                ELSE COALESCE(EXCLUDED.description, scanned_pages.description)
            END,
            detail_status = CASE
                WHEN EXCLUDED.detail_status = 'SCANNED' THEN 'SCANNED'
                ELSE COALESCE(scanned_pages.detail_status, EXCLUDED.detail_status)
            END,
            detail_scanned_at = CASE
                WHEN EXCLUDED.detail_status = 'SCANNED' THEN EXCLUDED.detail_scanned_at
                ELSE scanned_pages.detail_scanned_at
            END,
            detail_session_id = CASE
                WHEN EXCLUDED.detail_status = 'SCANNED' THEN EXCLUDED.detail_session_id
                ELSE scanned_pages.detail_session_id
            END,
            follower_count = COALESCE(EXCLUDED.follower_count, scanned_pages.follower_count),
            follower_text = COALESCE(EXCLUDED.follower_text, scanned_pages.follower_text),
            is_verified = COALESCE(EXCLUDED.is_verified, scanned_pages.is_verified),
            relevance_score = GREATEST(scanned_pages.relevance_score, EXCLUDED.relevance_score),
            relevance_status = EXCLUDED.relevance_status,
            matched_hashtags = COALESCE(EXCLUDED.matched_hashtags, scanned_pages.matched_hashtags),
            hashtag_post_count = GREATEST(scanned_pages.hashtag_post_count, EXCLUDED.hashtag_post_count),
            updated_at = NOW()
        RETURNING (xmax = 0) AS is_new;
        """
        try:
            res = db.fetch_one(
                upsert_query,
                (
                    owner_key,
                    page_key,
                    page.get("page_name"),
                    page.get("page_url"),
                    page.get("avatar_url"),
                    (page.get("category") or "").strip()[:255] or None,
                    (page.get("phone") or "").strip()[:100] or None,
                    page.get("follower_count"),
                    (page.get("follower_text") or "").strip()[:100] or None,
                    is_verified,
                    is_sponsored,
                    page.get("identifier_quality", "high"),
                    rel_score,
                    rel_status,
                    matched_tags,
                    hashtag_post_count,
                    account_uid,
                    source_type,
                    session_id,
                    raw_data_str,
                    (page.get("email") or "").strip()[:255] or None,
                    page.get("website") or None,
                    page.get("address") or None,
                    page.get("description") or None,
                    "SCANNED" if detail_scanned else "NOT_SCANNED",
                    page.get("detail_scanned_at") if detail_scanned else None,
                    session_id if detail_scanned else None,
                ),
            )
            is_new = bool(res and res.get("is_new"))
        except Exception as exc:
            logger.warning(f"[Scanner] upsert scanned_pages failed for {page_key}: {exc}")
            is_new = True

        if is_new:
            new_global_count += 1
        else:
            existing_count += 1

        # 2. Ghi liên kết vào page_scan_session_pages
        link_query = """
        INSERT INTO page_scan_session_pages (
            session_id, page_key, batch_index, is_new_globally,
            relevance_score, relevance_status, hashtag_post_count,
            matched_hashtags, evidence_posts, latest_post_at, created_at
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
        ON CONFLICT (session_id, page_key) DO UPDATE
        SET relevance_score = EXCLUDED.relevance_score,
            relevance_status = EXCLUDED.relevance_status,
            hashtag_post_count = EXCLUDED.hashtag_post_count,
            matched_hashtags = EXCLUDED.matched_hashtags,
            evidence_posts = EXCLUDED.evidence_posts,
            latest_post_at = EXCLUDED.latest_post_at;
        """
        try:
            db.execute(
                link_query,
                (
                    session_id,
                    page_key,
                    batch_index,
                    is_new,
                    rel_score,
                    rel_status,
                    hashtag_post_count,
                    matched_tags,
                    evidence,
                    latest_post_at,
                ),
            )
        except Exception as exc:
            logger.debug(f"[Scanner] Session page link insert: {exc}")

    return (new_global_count, existing_count)


def extract_page_cards_from_driver(driver) -> List[Dict[str, Any]]:
    """
    Trích xuất danh sách thẻ kết quả Fanpage đang hiện diện trong DOM của container chính.
    Bóc tách nông: Tên, Link, Avatar, Danh mục, Lượng theo dõi, Tích xanh, Tài trợ.
    """
    extracted_cards: List[Dict[str, Any]] = []
    try:
        from selenium.webdriver.common.by import By

        # Tìm các link hoặc container có chứa link dẫn tới Fanpage
        # Facebook search results thường là các block div[role='article'] hoặc các thẻ a có href chứa fanpage
        script = """
        const results = [];

        // 1. Thu thập map avatar theo đường dẫn href (thẻ a bọc ảnh/svg avatar)
        const avatarMap = new Map();
        const allAvatarImgs = Array.from(document.querySelectorAll('a svg image, a image, a img'));
        for (const im of allAvatarImgs) {
            const anchor = im.closest('a');
            if (!anchor) continue;
            const h = anchor.getAttribute('href');
            if (!h || h.includes('/search/') || h.includes('/groups/')) continue;
            const src = im.getAttribute('xlink:href') || im.getAttribute('href') || im.getAttribute('src') || '';
            if (!src || src.startsWith('data:') || src.includes('rsrc.php')) continue;
            if (!/\\/t\\d+\\.\\d+-1\\//.test(src) || /[?&]stp=[^&]*_fb\\d+/.test(src)) continue;
            try {
                const u = new URL(h, location.origin);
                const p = u.pathname.replace(/\\/+$/, '').toLowerCase();
                if (p && !avatarMap.has(p)) {
                    avatarMap.set(p, src);
                }
            } catch (e) {}
        }

        // 2. Lấy tất cả các thẻ a dẫn tới profile/page
        const links = Array.from(document.querySelectorAll('a[role="presentation"], a[attributionsrc], div[role="feed"] a, div[role="main"] a'));
        const seenHrefs = new Set();

        for (const a of links) {
            const href = a.getAttribute('href');
            if (!href || href.includes('/search/') || href.includes('/groups/') || seenHrefs.has(href)) continue;

            // Tìm container thẻ cha bao quanh thẻ a
            let card = a.closest('div[role="article"]') || a.closest('div[data-virtualized="false"]');
            if (!card) {
                let curr = a.parentElement;
                for (let i = 0; i < 7 && curr && curr !== document.body; i++) {
                    if (curr.querySelector('image, img[src*="scontent"], img[src*="fbcdn"]')) {
                        card = curr;
                        if ((curr.innerText || '').length > 5) break;
                    }
                    curr = curr.parentElement;
                }
            }
            if (!card) card = a.parentElement;

            let cardText = card ? card.innerText : a.innerText;
            if (!cardText || cardText.length < 3) continue;

            // Tìm avatar từ avatarMap hoặc query bên trong card
            let avatarUrl = null;
            try {
                const u = new URL(href, location.origin);
                const p = u.pathname.replace(/\\/+$/, '').toLowerCase();
                if (avatarMap.has(p)) {
                    avatarUrl = avatarMap.get(p);
                }
            } catch (e) {}

            if (!avatarUrl && card) {
                const imgCandidates = Array.from(card.querySelectorAll('svg image, image, img'));
                for (const im of imgCandidates) {
                    const src = im.getAttribute('xlink:href') || im.getAttribute('href') || im.getAttribute('src') || '';
                    if (!src || src.startsWith('data:') || src.includes('rsrc.php')) continue;
                    if (!/\\/t\\d+\\.\\d+-1\\//.test(src) || /[?&]stp=[^&]*_fb\\d+/.test(src)) continue;
                    const w = parseFloat(im.getAttribute('width') || im.width || 0);
                    const h = parseFloat(im.getAttribute('height') || im.height || 0);
                    if ((w > 0 && w < 24) || (h > 0 && h < 24)) continue;
                    if (src.includes('scontent') || src.includes('fbcdn')) {
                        avatarUrl = src;
                        break;
                    }
                }
            }

            // Kiểm tra tích xanh (Verified)
            let isVerified = card ? false : null;
            if (card) {
                const verifiedEl = card.querySelector(
                    'svg[aria-label*="xác minh"], svg[aria-label*="Verified"], div[aria-label*="Đã xác minh"], ' +
                    '[title*="Verified"], [title*="verified"], [title*="xác minh"], [title*="Xác minh"]'
                );
                if (verifiedEl || Array.from(card.querySelectorAll('svg title')).some((el) => /verified|xác minh/i.test(el.textContent || ''))) {
                    isVerified = true;
                }
            }

            // Kiểm tra Được tài trợ (Sponsored)
            let isSponsored = false;
            if (cardText.includes('Được tài trợ') || cardText.includes('Sponsored')) {
                isSponsored = true;
            }

            seenHrefs.add(href);
            results.push({
                href: href,
                raw_text: cardText,
                avatar_url: avatarUrl,
                is_verified: isVerified,
                is_sponsored: isSponsored
            });
        }
        return results;
        """
        raw_items = driver.execute_script(script) or []

        for item in raw_items:
            href = item.get("href") or ""
            cleaned = clean_page_url(href)
            if not cleaned:
                continue

            page_key, quality = extract_page_identifier(cleaned)
            if not page_key:
                continue

            raw_text = item.get("raw_text") or ""
            text_lines = [l.strip() for l in raw_text.splitlines() if l.strip()]

            # Tên page thường là dòng đầu tiên
            page_name = text_lines[0] if text_lines else page_key

            # Phân tích follower count từ text
            follower_count, follower_text = parse_follower_count(raw_text)

            # Phân tích category (dòng thứ 2 hoặc dòng chứa Trang / Page / Dịch vụ...)
            category = None
            for l in text_lines[1:4]:
                if any(k in l.lower() for k in ["trang", "page", "dịch vụ", "công ty", "bán lẻ", "thương mại"]):
                    category = l
                    break
            if not category and len(text_lines) > 1:
                category = text_lines[1]

            extracted_cards.append({
                "page_key": page_key,
                "page_name": page_name,
                "page_url": cleaned,
                "avatar_url": item.get("avatar_url"),
                "category": category,
                "follower_count": follower_count,
                "follower_text": follower_text,
                "is_verified": item.get("is_verified"),
                "is_sponsored": bool(item.get("is_sponsored", False)),
                "identifier_quality": quality,
            })
    except Exception as exc:
        logger.warning(f"[Scanner] Lỗi bóc tách DOM thẻ: {exc}")

    return extracted_cards


def run_page_search_flow(
    keyword: str,
    account_uid: Optional[str] = None,
    max_results: int = 100,
    include_sponsored: bool = False,
    owner_key: str = "system",
    headless: bool = False,
    allow_direct_fallback: bool = True,
    session_id: Optional[int] = None,
    campaign_id: Optional[str] = None,
    keep_browser: bool = False,
) -> Dict[str, Any]:
    """
    Thực thi trọn vẹn 1 phiên tìm kiếm Fanpage theo từ khóa qua trình duyệt:
    - Tạo session RUNNING trong DB (nếu chưa có)
    - Bật Chrome & vào trang tìm kiếm Fanpage của Facebook
    - Vòng scroll thu hoạch chống lặp theo batch (Mục 3.4)
    - Tự động dừng theo stop_reason chuẩn xác và lưu kết quả tăng dần
    - keep_browser=True: giữ Chrome page_scanner khi kết thúc bình thường (job kế cùng acc)
    """
    clean_keyword = keyword.strip()
    if not clean_keyword:
        raise ValueError("Từ khóa tìm kiếm không được để trống")

    max_results = max(1, min(max_results, 500))

    # 1. Chọn tài khoản & Preflight check
    account = get_scraping_account(account_uid, owner_key=owner_key)
    if not account:
        raise RuntimeError("Không tìm thấy tài khoản Facebook nào hợp lệ trong Module 02 để quét")

    target_uid = str(account.get("uid") or "").strip()
    owner = account.get("user_id") or owner_key
    cookie_str = account.get("cookie") or ""
    proxy = account.get("proxy")

    # 2. Tạo phiên RUNNING (nếu chưa có)
    if session_id is None:
        session_id = create_scan_session(
            owner_key=owner_key,
            keyword=clean_keyword,
            account_uid=target_uid,
            source_type="SEARCH",
            max_results=max_results,
            settings={
                "include_sponsored": include_sponsored,
                "headless": headless,
                "allow_direct_fallback": allow_direct_fallback,
                "keep_browser": keep_browser,
            },
            campaign_id=campaign_id,
        )

    with _ACTIVE_SESSIONS_LOCK:
        if session_id not in _ACTIVE_STOP_EVENTS:
            _ACTIVE_STOP_EVENTS[session_id] = threading.Event()
        if session_id not in _ACTIVE_PAUSE_EVENTS:
            _ACTIVE_PAUSE_EVENTS[session_id] = threading.Event()
        stop_event = _ACTIVE_STOP_EVENTS[session_id]

    # 3. Khởi tạo biến trạng thái vòng scroll
    kho: Dict[str, Dict[str, Any]] = {}
    seen_batch_signatures: Set[frozenset] = set()
    no_new_streak = 0
    batch_no = 0
    total_seen = 0
    total_duplicates = 0
    total_sponsored = 0
    stop_reason = "COMPLETED"
    error_message: Optional[str] = None
    start_time = time.time()
    paused_total = 0.0  # giây tạm dừng — không tính vào MAX_DURATION_SEC
    stagnant_scroll_streak = 0
    use_container_scroll = False

    MAX_SCROLL_BATCHES = 100
    NO_NEW_LIMIT = 5  # SEARCH: 5 (chỉ dẫn 3.2); HASHTAG giữ 3
    MAX_DURATION_SEC = 480

    driver = None
    created_new_driver = False
    lock = None
    acquired_lock = False

    try:
        from core.browser import human_sleep

        try:
            driver, created_new_driver, lock, acquired_lock = _acquire_page_scanner_browser(
                target_uid=target_uid,
                owner=owner,
                proxy=proxy,
                cookie_str=cookie_str,
                headless=headless,
                allow_direct_fallback=allow_direct_fallback,
                session_id=session_id,
            )
        except RuntimeError as lock_err:
            is_busy = "bị khóa" in str(lock_err).lower() or "busy" in str(lock_err).lower()
            stop_reason = "BUSY_LOCKED" if is_busy else "CHECKPOINT"
            error_message = str(lock_err)
            finalize_scan_session(session_id, "PARTIAL", stop_reason, 0, 0, 0, 0, 0, 0, error_message)
            return {"session_id": session_id, "count": 0, "pages": [], "stop_reason": stop_reason}

        if created_new_driver:
            logger.debug(f"[Scanner] Khởi chạy Chrome Profile {target_uid} · proxy={proxy or 'direct'}")
            append_session_log(session_id, f"Đã mở trình duyệt bằng tài khoản {target_uid}.", "info")
        else:
            logger.debug(f"[Scanner] Tái sử dụng Chrome profile {target_uid}")

        # Kiểm tra / đăng nhập lại (mất cookie → mật khẩu + 2FA) như Module 3 — dùng chung cơ chế với các luồng quét khác
        from .browser_session import AccountLoginError, AccountRotation

        login_guard = AccountRotation(
            session_id,
            "SEARCH",
            [{"uid": target_uid, "user_id": account.get("user_id"), "cookie": cookie_str}],
            owner_key,
            log=lambda message, level="info": append_session_log(session_id, message, level),
        )
        login_guard.driver = driver
        try:
            login_guard.ensure_login(load_home=True)
        except AccountLoginError as login_err:
            raise RuntimeError(f"{login_err} — kiểm tra mật khẩu / 2FA ở Quản lý tài khoản") from login_err

        # 4. Điều hướng tới Facebook Search Pages
        encoded_kw = quote_plus(clean_keyword)
        search_url = f"https://www.facebook.com/search/pages/?q={encoded_kw}"
        driver.get(search_url)
        time.sleep(3)
        append_session_log(
            session_id,
            f"Bắt đầu quét từ khóa \"{clean_keyword}\" (mục tiêu {max_results} Page).",
            "info",
        )

        # 5. Vòng scroll thu hoạch chống lặp (chỉ dẫn mục 3)
        while True:
            stopped_in_pause, paused_s = _wait_if_paused_timed(session_id, stop_event)
            paused_total += paused_s
            if stopped_in_pause:
                stop_reason = "USER_STOPPED"
                break

            batch_no += 1
            if stop_event.is_set():
                stop_reason = "USER_STOPPED"
                break

            elapsed = int(time.time() - start_time - paused_total)
            if elapsed >= MAX_DURATION_SEC:
                stop_reason = "TIMEOUT"
                break

            curr_url = driver.current_url.lower()
            if "/checkpoint" in curr_url or not login_guard.session_ok():
                # Mất cookie giữa chừng → đăng nhập lại rồi mở lại trang tìm kiếm; không được thì dừng
                if "/checkpoint" in curr_url or not login_guard.ensure_session(search_url):
                    stop_reason = "CHECKPOINT"
                    error_message = (
                        "Tài khoản mất đăng nhập và đăng nhập lại không thành công"
                        " (checkpoint / sai mật khẩu / 2FA) — kiểm tra ở Quản lý tài khoản"
                    )
                    append_session_log(session_id, error_message, "error")
                    break
                seen_batch_signatures.clear()
                no_new_streak = 0

            cards = extract_page_cards_from_driver(driver)
            total_seen += len(cards)

            valid_cards: List[Dict[str, Any]] = []
            for c in cards:
                if c.get("is_sponsored") and not include_sponsored:
                    total_sponsored += 1
                    continue
                valid_cards.append(c)

            keys_batch = [c["page_key"] for c in valid_cards if c.get("page_key")]
            new_cards = [c for c in valid_cards if c["page_key"] not in kho]
            new_keys_count = len(new_cards)

            duplicates_in_batch = len(valid_cards) - len(new_cards)
            total_duplicates += duplicates_in_batch

            for c in new_cards:
                kho[c["page_key"]] = c

            if new_cards:
                save_batch_pages(session_id, owner_key, batch_no, new_cards, target_uid, "SEARCH")
                for c in new_cards[:3]:
                    fl_disp = c.get("follower_text") or (
                        f"{int(c['follower_count']):,} người theo dõi" if c.get("follower_count") else "chưa rõ lượt theo dõi"
                    )
                    append_session_log(
                        session_id,
                        f"Đã lưu Page \"{c.get('page_name')}\" · {fl_disp}.",
                        "success",
                    )

            try:
                db.execute(
                    """
                    UPDATE page_scan_sessions
                    SET total_seen = %s, total_unique = %s, total_duplicates = %s,
                        total_sponsored = %s, batches_count = %s, duration_seconds = %s
                    WHERE id = %s
                    """,
                    (total_seen, len(kho), total_duplicates, total_sponsored, batch_no, int(time.time() - start_time), session_id),
                )
            except Exception:
                pass

            if len(kho) >= max_results:
                stop_reason = "TARGET_REACHED"
                break

            # CYCLE: chỉ khi batch 0 Page mới VÀ chữ ký đã từng xuất hiện
            signature = frozenset(keys_batch)
            if new_keys_count == 0 and signature and signature in seen_batch_signatures:
                stop_reason = "CYCLE_DETECTED"
                append_session_log(
                    session_id,
                    "Facebook lặp lại các kết quả đã quét (trùng kết quả) — kết thúc tìm kiếm.",
                    "info",
                )
                break
            if signature:
                seen_batch_signatures.add(signature)

            if new_keys_count == 0:
                no_new_streak += 1
                if no_new_streak >= NO_NEW_LIMIT:
                    stop_reason = "NO_NEW_RESULTS"
                    append_session_log(
                        session_id,
                        f"Không còn Page mới sau {NO_NEW_LIMIT} lần cuộn — kết thúc tìm kiếm.",
                        "info",
                    )
                    break
            else:
                no_new_streak = 0

            try:
                page_source_text = driver.page_source.lower()
                if "hết kết quả" in page_source_text or "end of results" in page_source_text:
                    stop_reason = "END_MARKER"
                    break
            except Exception:
                pass

            if batch_no >= MAX_SCROLL_BATCHES:
                stop_reason = "MAX_SCROLLS"
                break

            # Scroll + chờ DOM ổn định (chỉ dẫn 3.2 điểm 2–3)
            keys_before, scroll_y_before, scroll_h_before = _dom_scroll_metrics(driver)
            _scroll_results_step(driver, use_container=use_container_scroll)
            try:
                human_sleep(1.5, 3.5, config=getattr(driver, "browser_config", None))
            except Exception:
                time.sleep(2.0)
            _wait_dom_settle_after_scroll(driver, keys_before, scroll_h_before)

            _, scroll_y_after, scroll_h_after = _dom_scroll_metrics(driver)
            if scroll_y_after == scroll_y_before and scroll_h_after == scroll_h_before:
                stagnant_scroll_streak += 1
            else:
                stagnant_scroll_streak = 0
            # 2 batch liên tiếp scroll không hiệu lực → cuộn container kết quả
            if stagnant_scroll_streak >= 2 and not use_container_scroll:
                use_container_scroll = True
                logger.debug(f"[Scanner] #{session_id} Scroll window đứng yên — chuyển cuộn container kết quả")

            logger.debug(
                f"[Scanner] #{session_id} Batch {batch_no}: DOM={len(keys_batch)} mới={new_keys_count} unique={len(kho)} scrollY={scroll_y_after}"
            )

    except (Exception, ScanStopped) as exc:
        if stop_event.is_set():
            # Dừng khẩn cấp đóng Chrome giữa chừng → lỗi WebDriver là hệ quả của việc dừng
            logger.info(f"[Scanner] Phiên #{session_id} dừng giữa thao tác trình duyệt: {exc}")
            stop_reason = "USER_STOPPED"
        else:
            logger.error(f"[Scanner] Lỗi thực thi phiên #{session_id}: {exc}", exc_info=True)
            stop_reason = "ERROR"
            error_message = str(exc)
    finally:
        with _ACTIVE_SESSIONS_LOCK:
            _ACTIVE_STOP_EVENTS.pop(session_id, None)
            _ACTIVE_PAUSE_EVENTS.pop(session_id, None)

        duration = int(time.time() - start_time)
        final_status = "COMPLETED" if stop_reason in ["TARGET_REACHED", "NO_NEW_RESULTS", "CYCLE_DETECTED", "END_MARKER"] else "PARTIAL"
        if stop_reason == "ERROR":
            final_status = "FAILED"
        elif stop_reason == "USER_STOPPED":
            final_status = "STOPPED"

        # Nhả trước khi ghi DB: DB lỗi không làm kẹt khóa; không có khóa thì không đóng Chrome của phiên khác
        if acquired_lock:
            _release_page_scanner_browser(
                stop_reason=stop_reason,
                keep_browser=keep_browser,
                acquired_lock=acquired_lock,
                lock=lock,
                target_uid=target_uid,
            )

        finalize_scan_session(
            session_id=session_id,
            status=final_status,
            stop_reason=stop_reason,
            total_seen=total_seen,
            total_unique=len(kho),
            total_duplicates=total_duplicates,
            total_sponsored=total_sponsored,
            batches_count=batch_no,
            duration_seconds=duration,
            error_message=error_message,
        )

    return {
        "session_id": session_id,
        "count": len(kho),
        "pages": list(kho.values())[:max_results],
        "stop_reason": stop_reason,
        "status": final_status,
        "error_message": error_message,
    }


def start_page_search_background(
    keyword: str,
    account_uid: Optional[str] = None,
    max_results: int = 100,
    include_sponsored: bool = False,
    owner_key: str = "system",
    headless: bool = False,
    allow_direct_fallback: bool = True,
    campaign_id: Optional[str] = None,
    settings: Optional[Dict[str, Any]] = None,
    keep_browser: bool = False,
) -> int:
    """
    Khởi động phiên tìm kiếm Fanpage trong background thread không chặn HTTP request.
    Tạo bản ghi session RUNNING ngay lập tức và trả về session_id cho client.
    """
    clean_keyword = keyword.strip()
    if not clean_keyword:
        raise ValueError("Từ khóa tìm kiếm không được để trống")

    max_results = max(1, min(max_results, 500))

    account = get_scraping_account(account_uid, owner_key=owner_key)
    if not account:
        raise RuntimeError("Không tìm thấy tài khoản Facebook nào hợp lệ trong Module 02 để quét")

    target_uid = str(account.get("uid") or "").strip()

    # Khóa 1 job / 1 acc (chung với HASHTAG / FOLLOW / POST_SCAN) — BUSY trước khi tạo phiên
    from .browser_session import (
        AccountBusyError,
        get_active_job_for_account,
        release_account_job,
        try_acquire_account_job,
    )

    busy = get_active_job_for_account(target_uid)
    if busy:
        raise AccountBusyError(
            target_uid, int(busy["session_id"]), str(busy.get("job_type") or "")
        )

    merged_settings = {
        "include_sponsored": include_sponsored,
        "headless": headless,
        "allow_direct_fallback": allow_direct_fallback,
        "keep_browser": keep_browser,
        **(settings or {}),
    }
    keep_browser = bool(merged_settings.get("keep_browser", keep_browser))

    # 1. Tạo bản ghi phiên RUNNING trong DB
    session_id = create_scan_session(
        owner_key=owner_key,
        keyword=clean_keyword,
        account_uid=target_uid,
        source_type="SEARCH",
        max_results=max_results,
        settings=merged_settings,
        campaign_id=campaign_id,
    )

    # 2. Đăng ký stop/pause event ngay
    with _ACTIVE_SESSIONS_LOCK:
        _ACTIVE_STOP_EVENTS[session_id] = threading.Event()
        _ACTIVE_PAUSE_EVENTS[session_id] = threading.Event()

    # 2b. Giữ slot acc ngay (trước khi thread chạy) để race không double-start
    try:
        try_acquire_account_job(target_uid, session_id, "SEARCH")
    except AccountBusyError:
        try:
            finalize_scan_session(
                session_id, "FAILED", "ERROR", 0, 0, 0, 0, 0, 0,
                "BUSY race — acc vừa bị chiếm",
            )
        except Exception:
            pass
        with _ACTIVE_SESSIONS_LOCK:
            _ACTIVE_STOP_EVENTS.pop(session_id, None)
            _ACTIVE_PAUSE_EVENTS.pop(session_id, None)
        raise

    def _search_runner(**kwargs):
        try:
            run_page_search_flow(**kwargs)
        finally:
            release_account_job(target_uid, session_id)

    # 3. Kích hoạt worker trong daemon thread
    worker_thread = threading.Thread(
        target=_search_runner,
        kwargs={
            "keyword": clean_keyword,
            "account_uid": target_uid,
            "max_results": max_results,
            "include_sponsored": include_sponsored,
            "owner_key": owner_key,
            "headless": headless,
            "allow_direct_fallback": allow_direct_fallback,
            "session_id": session_id,
            "campaign_id": campaign_id,
            "keep_browser": keep_browser,
        },
        daemon=True,
        name=f"page_scan_worker_{session_id}",
    )
    worker_thread.start()

    return session_id


# =============================================================================
# HASHTAG SEARCH HARVEST FLOW (Section 10 of Detail Plan)
# =============================================================================

# Ô Search Facebook (cùng bộ locator Module 10 — EN trước, VI sau)
_FB_SEARCH_INPUT_LOCATORS = [
    '//input[@aria-label="Search Facebook"]',
    '//input[@placeholder="Search Facebook"]',
    '//input[@type="search" and @aria-label="Search Facebook"]',
    '//input[@role="combobox" and @aria-label="Search Facebook"]',
    '//input[@aria-label="Tìm kiếm trên Facebook"]',
    '//input[@placeholder="Tìm kiếm trên Facebook"]',
    '//input[@type="search" and (@aria-label="Tìm kiếm trên Facebook" or @aria-label="Search Facebook")]',
    '//input[@role="combobox" and (contains(@aria-label,"Tìm kiếm trên Facebook") or contains(@aria-label,"Search Facebook"))]',
    '//input[@type="search" and (contains(@aria-label,"Tìm kiếm") or contains(@aria-label,"Search") or contains(@placeholder,"Tìm kiếm") or contains(@placeholder,"Search Facebook"))]',
]

# Tab Posts: ưu tiên href /search/posts (ổn định hơn text), rồi role=tab / span
_FB_POSTS_TAB_LOCATORS = [
    '//a[contains(@href,"/search/posts")]',
    '//a[contains(@href,"search/posts/?q=")]',
    '//*[@role="tab"][contains(@href,"/search/posts") or .//span[normalize-space()="Posts" or normalize-space()="Bài viết"]]',
    '//*[@role="tab"][normalize-space()="Posts" or normalize-space()="Bài viết"]',
    '//div[@role="list"]//a[.//span[normalize-space()="Posts" or normalize-space()="Bài viết"]]',
    '//div[@role="navigation"]//a[contains(@href,"/search/posts")]',
    '//span[normalize-space()="Posts" or normalize-space()="Bài viết"]/ancestor::a[1]',
    '//span[normalize-space()="Posts" or normalize-space()="Bài viết"]/ancestor::*[@role="link" or @role="tab" or @role="button"][1]',
    '//*[@role="list"]//span[normalize-space()="Posts" or normalize-space()="Bài viết"]',
    '//*[@role="list"]//*[@role="listitem" or @role="link" or @role="button"][.//span[normalize-space()="Posts" or normalize-space()="Bài viết"]]',
    '//*[@role="link" or @role="button"][normalize-space()="Posts" or normalize-space()="Bài viết"]',
]


def _clear_fb_search_input(driver, search_el) -> None:
    from selenium.webdriver.common.keys import Keys

    try:
        search_el.click()
    except Exception:
        try:
            driver.execute_script("arguments[0].click();", search_el)
        except Exception:
            pass
    try:
        search_el.clear()
    except Exception:
        pass
    try:
        search_el.send_keys(Keys.CONTROL, "a")
        search_el.send_keys(Keys.BACKSPACE)
    except Exception:
        pass
    try:
        driver.execute_script(
            "arguments[0].value='';"
            "arguments[0].dispatchEvent(new Event('input',{bubbles:true}));",
            search_el,
        )
    except Exception:
        pass


def _click_posts_search_tab(driver, wait_and_find, human_sleep) -> bool:
    """
    Click tab Posts/Bài viết trên trang kết quả search.
    Chờ filter bar render (poll ngắn), ưu tiên link /search/posts;
    xác nhận URL đổi sang posts. Fallback caller giữ search_posts URL.
    """
    from selenium.webdriver.common.by import By

    # Cho filter bar render — poll thay vì sleep dài cố định
    human_sleep(0.6, 1.0)
    el = None
    last_err = None
    for attempt_timeout in (4, 6, 8):
        try:
            el = wait_and_find(driver, _FB_POSTS_TAB_LOCATORS, timeout=attempt_timeout)
            if el:
                break
        except Exception as exc:
            last_err = exc
            human_sleep(0.4, 0.7)
    if not el:
        logger.debug(f"[Scanner] Posts tab không tìm thấy: {last_err}")
        return False

    targets = [el]
    try:
        parent = el.find_element(
            By.XPATH,
            "./ancestor::a[1] | ./ancestor::*[@role='link' or @role='button' or @role='tab' or @role='listitem'][1]",
        )
        if parent and parent not in targets:
            targets.insert(0, parent)
    except Exception:
        pass

    before_url = (driver.current_url or "").lower()
    for target in targets:
        try:
            driver.execute_script(
                "arguments[0].scrollIntoView({block:'center', inline:'nearest'});",
                target,
            )
        except Exception:
            pass
        clicked = False
        try:
            target.click()
            clicked = True
        except Exception:
            try:
                driver.execute_script("arguments[0].click();", target)
                clicked = True
            except Exception:
                continue
        if not clicked:
            continue
        # Chờ URL/filter chuyển sang posts (tối đa ~2.5s)
        deadline = time.time() + 2.5
        while time.time() < deadline:
            cur = (driver.current_url or "").lower()
            if "/search/posts" in cur or ("posts" in cur and "search" in cur):
                human_sleep(0.4, 0.8)
                return True
            # Một số UI đổi filter không đổi URL ngay — kiểm tra aria-selected
            try:
                selected = driver.execute_script(
                    """
                    const t = arguments[0];
                    const tab = t.closest('[role="tab"]') || t;
                    return (tab.getAttribute('aria-selected') === 'true')
                      || (tab.getAttribute('aria-current') === 'page');
                    """,
                    target,
                )
                if selected and cur != before_url:
                    human_sleep(0.4, 0.8)
                    return True
                if selected:
                    human_sleep(0.5, 0.9)
                    return True
            except Exception:
                pass
            time.sleep(0.2)
        # Click được nhưng chưa chắc URL — vẫn coi thành công nếu không lỗi
        human_sleep(0.5, 1.0)
        return True
    return False


# Nguồn feed thay thế khi feed tìm kiếm mặc định đã cạn / đứng: mỗi nguồn trả về bộ bài khác
# → có bài mới ngay, không phải mở lại feed cũ rồi lướt qua bài đã quét (tốn 2–3 phút / lần).
HASHTAG_ALT_SOURCES = ("latest", "hashtag_page")
HASHTAG_SOURCE_LABELS = {
    "latest": "Bài viết mới nhất",
    "hashtag_page": "trang hashtag",
}
# Bộ lọc "Bài viết mới nhất" của Facebook Search (filters = base64 JSON)
_FB_RECENT_POSTS_FILTER = base64.b64encode(
    json.dumps(
        {"recent_posts:0": json.dumps({"name": "recent_posts", "args": ""}, separators=(",", ":"))},
        separators=(",", ":"),
    ).encode("utf-8")
).decode("ascii")


def open_hashtag_feed_source(driver, current_tag: str, source: str, session_id: int) -> str:
    """
    Mở 1 nguồn feed khác cho cùng hashtag. Trả về nav_channel (search_posts | hashtag_url).
    latest: /search/posts/?q=%23tag + bộ lọc Bài viết mới nhất · hashtag_page: /hashtag/tag
    """
    from core.browser import human_sleep

    tag = (current_tag or "").strip().lstrip("#")
    if source == "hashtag_page":
        url, channel = f"https://www.facebook.com/hashtag/{quote_plus(tag)}", "hashtag_url"
    else:
        url = (
            f"https://www.facebook.com/search/posts/?q={quote_plus('#' + tag)}"
            f"&filters={quote_plus(_FB_RECENT_POSTS_FILTER)}"
        )
        channel = "search_posts"
    logger.debug(f"[Scanner] #{session_id} Mở nguồn feed {source}: {url}")
    driver.get(url)
    human_sleep(2.5, 3.5)
    return channel


def navigate_hashtag_via_search_box(
    driver,
    current_tag: str,
    session_id: int,
    *,
    reset_home: bool = True,
) -> str:
    """
    Gõ #tag vào ô Search Facebook → Enter → tab Posts/Bài viết.
    Fallback lần lượt: /search/posts/?q=%23tag → /hashtag/tag.
    Trả về kênh đã vào: search_box | search_posts | hashtag_url
    """
    from selenium.webdriver.common.keys import Keys
    from core.browser import wait_and_find, human_sleep, human_type

    tag = (current_tag or "").strip().lstrip("#")
    query = f"#{tag}"

    if reset_home:
        logger.debug(f"[Scanner] #{session_id} Về trang chủ rồi gõ ô Search \"{query}\"")
        try:
            driver.get("https://www.facebook.com/")
            human_sleep(2.0, 3.0)
        except Exception as exc:
            logger.debug(f"[Scanner] #{session_id} Không về được trang chủ: {exc}")

    typed = False
    try:
        search_el = wait_and_find(driver, _FB_SEARCH_INPUT_LOCATORS, timeout=20)
        _clear_fb_search_input(driver, search_el)
        human_sleep(0.25, 0.45)
        try:
            search_el = wait_and_find(driver, _FB_SEARCH_INPUT_LOCATORS, timeout=8)
        except Exception:
            pass
        human_type(search_el, query)
        human_sleep(0.3, 0.6)
        logger.debug(f"[Scanner] #{session_id} Đã gõ \"{query}\" vào ô Search — Enter")
        search_el.send_keys(Keys.ENTER)
        human_sleep(2.5, 3.5)
        typed = True
    except Exception as exc:
        logger.debug(f"[Scanner] #{session_id} Không gõ được ô Search (\"{query}\"): {exc}")

    if typed:
        logger.debug(f"[Scanner] #{session_id} \"{query}\" — click tab Posts / Bài viết")
        clicked = _click_posts_search_tab(driver, wait_and_find, human_sleep)
        if clicked:
            try:
                cur = (driver.current_url or "").lower()
                if "/search/posts" not in cur and "posts" not in cur:
                    driver.get(f"https://www.facebook.com/search/posts/?q={quote_plus(query)}")
                    human_sleep(2.0, 3.0)
            except Exception:
                pass
            logger.debug(f"[Scanner] #{session_id} Đã vào kết quả Posts qua ô Search \"{query}\"")
            return "search_box"

        # Đã gõ nhưng không click được tab → URL search posts
        posts_url = f"https://www.facebook.com/search/posts/?q={quote_plus(query)}"
        logger.debug(f"[Scanner] #{session_id} Không click được Posts — mở {posts_url}")
        driver.get(posts_url)
        human_sleep(2.5, 3.5)
        return "search_posts"

    # Không gõ được ô search → fallback URL
    posts_url = f"https://www.facebook.com/search/posts/?q={quote_plus(query)}"
    logger.debug(f"[Scanner] #{session_id} Fallback search posts: {posts_url}")
    try:
        driver.get(posts_url)
        human_sleep(2.5, 3.5)
        if check_search_posts_availability(driver):
            return "search_posts"
    except Exception:
        pass

    hashtag_url = f"https://www.facebook.com/hashtag/{quote_plus(tag)}"
    logger.debug(f"[Scanner] #{session_id} Fallback cuối /hashtag/: {hashtag_url}")
    driver.get(hashtag_url)
    human_sleep(2.5, 3.5)
    return "hashtag_url"


def check_search_posts_availability(driver) -> bool:
    """True nếu đang ở trang search (posts/top) và không hiện lỗi unavailable."""
    try:
        curr = (driver.current_url or "").lower()
        if "facebook.com/search" not in curr:
            return False
        page_text = driver.execute_script(
            "return (document.body ? (document.body.innerText || '') : '');"
        ).lower()
        for sig in (
            "this content isn't available",
            "isn't available right now",
            "trang này hiện không khả dụng",
            "nội dung này hiện không khả dụng",
        ):
            if sig in page_text:
                return False
        return True
    except Exception:
        return True


def check_hashtag_page_availability(driver) -> Tuple[bool, str]:
    """
    Kiểm tra trang hashtag (fallback cuối) có mở được không.
    Trả về (is_available, unavailable_reason)
    """
    try:
        curr = driver.current_url.lower()
        if "facebook.com/hashtag" not in curr:
            return (False, f"URL chuyển hướng ra ngoài hashtag: {curr}")

        page_text = driver.execute_script(
            "return (document.body ? (document.body.innerText || '') : '');"
        ).lower()

        signatures = [
            ("this content isn't available", "This content isn't available right now"),
            ("isn't available right now", "This content isn't available right now"),
            ("trang này hiện không khả dụng", "Trang này hiện không khả dụng"),
            ("nội dung này hiện không khả dụng", "Nội dung này hiện không khả dụng"),
            ("content not found", "Content Not Found"),
            ("liên kết bạn đã theo dõi có thể bị hỏng", "Liên kết có thể bị hỏng"),
        ]
        for sig, label in signatures:
            if sig in page_text:
                return (False, label)

        return (True, "")
    except Exception:
        return (True, "")


def _fold_hashtag_text(text: str) -> str:
    """Bỏ dấu tiếng Việt để so khớp #thoitrang ≈ #thờitrang."""
    if not text:
        return ""
    norm = unicodedata.normalize("NFD", str(text).lower())
    return "".join(c for c in norm if unicodedata.category(c) != "Mn")


def _post_matches_hashtag(content: str, tags_found: List[str], target_tag: str) -> bool:
    """True nếu bài có hashtag mục tiêu (kể cả khác dấu / hoa thường)."""
    tag = (target_tag or "").lower().lstrip("#").strip()
    if not tag:
        return False
    content_l = (content or "").lower()
    if f"#{tag}" in content_l or tag in [(t or "").lower() for t in tags_found]:
        return True
    tag_f = _fold_hashtag_text(tag)
    content_f = _fold_hashtag_text(content)
    tags_f = {_fold_hashtag_text(t) for t in tags_found}
    if f"#{tag_f}" in content_f or tag_f in tags_f:
        return True
    # Text cắt ngắn đôi khi mất dấu # nhưng còn token hashtag
    if tag_f and re.search(rf"(?<![a-z0-9_]){re.escape(tag_f)}(?![a-z0-9_])", content_f):
        return True
    return False


_TAGGED_BEFORE_RE = re.compile(
    r"(?:\bis in|\bis at|\bat|\bin|\bwith|\band|đang ở|đang tại|ở|tại|cùng với|cùng|với|và)\s*$",
    re.IGNORECASE,
)


def _is_tagged_place_or_person(content: str, author_name: str) -> bool:
    """
    Dòng đầu bài "Tác giả is in Delhi, India." / "A is at X with B" / "A đang ở Hà Nội":
    tên đứng sau "is in / at / with / đang ở / cùng…" là địa điểm hoặc người được gắn thẻ, KHÔNG phải tác giả.
    """
    name = (author_name or "").strip()
    if not name:
        return False
    for line in [ln.strip() for ln in (content or "").split("\n") if ln.strip()][:3]:
        idx = line.find(name)
        if idx <= 0:
            continue  # tên đứng đầu dòng = tác giả
        if _TAGGED_BEFORE_RE.search(line[:idx]):
            return True
    return False


def extract_hashtag_posts_from_driver(driver, current_tag: str) -> List[Dict[str, Any]]:
    """
    Bóc tách bài viết feed hashtag / search posts.
    Chỉ lấy link tác giả gốc (/tenpage hoặc profile.php?id=…); loại reel/story/watch.
    Không click Follow — chỉ đọc href + chữ hành động.
    """
    extracted_posts: List[Dict[str, Any]] = []
    try:
        script = r"""
        const ACTION_RE = /^(Follow|Following|Theo dõi|Đang theo dõi|Join|Tham gia)$/i;
        const MEDIA_RE = /\/(reels?|stories?|watch|videos?|photos?|posts|permalink|share)(\/|$|\?)|story\.php/i;
        const LPHP_RE = /(?:^|\/)l\.php(?:\?|$)|l\.facebook\.com|lm\.facebook\.com/i;
        const URLISH_NAME_RE = /^(?:https?:\/\/|www\.)|[\w\-]+\.(?:com|vn|net|org|ly|me|shop|store|io)\b/i;
        const posts = [];

        function isFacebookHost(host) {
          const h = (host || '').toLowerCase();
          return h === 'facebook.com' || h === 'www.facebook.com' || h === 'm.facebook.com'
            || h === 'fb.com' || h === 'www.fb.com';
        }

        function isAuthorHref(href) {
          if (!href || href.startsWith('#') || href.includes('/hashtag/') || href.includes('/search/')) return false;
          if (MEDIA_RE.test(href)) return false;
          if (LPHP_RE.test(href)) return false;
          try {
            const u = new URL(href, location.origin);
            if (!isFacebookHost(u.hostname)) return false;
            const path = u.pathname || '';
            if (/\/l\.php$/i.test(path) || path.toLowerCase().includes('/l.php')) return false;
            if (path.includes('profile.php')) {
              return !!(new URLSearchParams(u.search).get('id'));
            }
            const people = path.match(/^\/people\/[^/]+\/(\d{6,})\/?$/i);
            if (people) return true;
            const parts = path.split('/').filter(Boolean);
            // Chỉ 1 đoạn path = link gốc tác giả (không sub-path)
            if (parts.length !== 1) return false;
            const slug = (parts[0] || '').toLowerCase();
            if (slug === 'l.php' || slug === 'ls.php') return false;
            return true;
          } catch (e) { return false; }
        }

        function isMediaHref(href) {
          return !!(href && MEDIA_RE.test(href));
        }

        function looksLikeUrlName(txt) {
          const t = (txt || '').trim();
          if (!t) return true;
          return URLISH_NAME_RE.test(t);
        }

        const articles = Array.from(document.querySelectorAll(
          'div[role="feed"] > div, div[role="article"], div[data-ad-preview="message"]'
        ));
        const elements = articles.length > 0
          ? articles
          : Array.from(document.querySelectorAll('div[data-virtualized="false"]'));

        for (const el of elements) {
            const rawText = (el.innerText || '').trim();
            if (rawText.length < 15) continue;

            let authorLink = '';
            let authorName = '';
            let postLink = '';
            let headerAction = '';

            // Ưu tiên anchor bao quanh ĐÚNG tên tác giả (h2/h3/strong/profile_name)
            const nameAnchors = Array.from(el.querySelectorAll(
              'h2 a[href], h3 a[href], h4 a[href], strong a[href], [data-ad-rendering-role="profile_name"] a[href]'
            ));
            const earlyAnchors = Array.from(el.querySelectorAll('a[role="link"][href], a[href]')).slice(0, 12);

            // Dòng tên "Tác giả is in USA" / "Tác giả with A at Địa điểm": chỉ link ĐẦU TIÊN của dòng là tác giả,
            // các link sau là người được gắn thẻ / địa điểm → không bao giờ lấy làm tác giả
            const NAME_BOX_SEL = 'h2, h3, h4, [data-ad-rendering-role="profile_name"]';
            function isTaggedNotAuthor(a) {
              const box = a.closest(NAME_BOX_SEL);
              if (!box || !el.contains(box)) return false;
              const lead = box.querySelector('a[href]');
              return !!lead && lead !== a;
            }

            function tryPickAuthor(anchors, requireNameText) {
              for (const a of anchors) {
                if (isTaggedNotAuthor(a)) continue;
                const href = a.getAttribute('href') || '';
                if (!href || href.includes('/hashtag/') || href.includes('/search/') || href.startsWith('#')) continue;
                if (isMediaHref(href)) {
                  if (!postLink) postLink = href;
                  continue;
                }
                if (LPHP_RE.test(href) || !isAuthorHref(href)) continue;
                const txt = (a.innerText || '').trim().replace(/\s+/g, ' ');
                if (ACTION_RE.test(txt)) continue;
                if (txt.length < 2) continue;
                if (looksLikeUrlName(txt)) continue; // tên đã là URL → bỏ
                if (requireNameText && txt.length < 2) continue;
                return { href, name: txt.split('\n')[0].trim() };
              }
              return null;
            }

            // Bài có khung tên tác giả (profile_name): CHỈ link đầu của khung là tác giả. Không đoán sang link khác
            // (địa điểm check-in, thẻ bản đồ / tiêu đề bài chia sẻ…) — trước đây lấy nhầm "Delhi, India", "USA".
            const headerBox = el.querySelector('[data-ad-rendering-role="profile_name"]');
            let picked = null;
            if (headerBox) {
              const lead = headerBox.querySelector('a[href]');
              if (lead) picked = tryPickAuthor([lead], true);
            } else {
              picked = tryPickAuthor(nameAnchors, true);
              // Link nằm trong khung tên khác (thẻ đính kèm, bài chia sẻ) không phải tác giả
              if (!picked) picked = tryPickAuthor(earlyAnchors.filter((a) => !a.closest(NAME_BOX_SEL)), true);
            }
            if (picked) {
              authorLink = picked.href;
              authorName = picked.name;
            }

            // Chữ hành động gần header — chỉ ĐỌC, không click
            const headerNodes = Array.from(el.querySelectorAll('a, span, div[role="button"]')).slice(0, 40);
            for (const node of headerNodes) {
                const t = (node.innerText || '').trim().replace(/\s+/g, ' ');
                if (ACTION_RE.test(t)) {
                    headerAction = t;
                    break;
                }
            }
            if (!headerAction) {
                const firstLine = rawText.split('\n').map(l => l.trim()).filter(Boolean)[0] || '';
                const m = firstLine.match(/[·•|]\s*(Follow|Following|Theo dõi|Đang theo dõi|Join|Tham gia)\s*$/i);
                if (m) headerAction = m[1];
            }

            // Không fallback sang links[0] mù quáng (thường là reel/story/l.php)
            if (!authorLink) continue;

            const lines = rawText.split('\n').map(l => l.trim()).filter(Boolean);
            const subtitle = lines.length > 1 ? lines.slice(1, 4).join(' • ') : '';

            posts.push({
                author_name: authorName,
                author_url: authorLink,
                author_subtitle: subtitle,
                header_action: headerAction,
                post_url: postLink || authorLink,
                content_text: rawText
            });
        }
        return posts;
        """
        raw_items = driver.execute_script(script) or []
        target_tag_lower = current_tag.lower().lstrip("#")

        for item in raw_items:
            content = item.get("content_text") or ""
            tags_found = [t.lower() for t in re.findall(r"#([\w\d_]+)", content, flags=re.UNICODE)]

            exact_match = _post_matches_hashtag(content, tags_found, target_tag_lower)

            author_url = item.get("author_url") or ""
            author_name = item.get("author_name") or ""
            # Lọc media / l.php / ngoài FB / tên là URL — không mở tab
            if is_media_facebook_url(author_url):
                logger.info(
                    f"[Scanner] skipped_non_author media: name={author_name!r} url={author_url!r}"
                )
                continue
            if author_name_looks_like_url(author_name):
                logger.info(
                    f"[Scanner] skipped_non_author urlish_name: name={author_name!r} url={author_url!r}"
                )
                continue
            ok, _q, skip_reason = is_valid_author_candidate_url(author_url)
            if not ok:
                logger.info(
                    f"[Scanner] skipped_non_author {skip_reason}: name={author_name!r} url={author_url!r}"
                )
                continue
            if _is_tagged_place_or_person(content, author_name):
                logger.info(
                    f"[Scanner] skipped_non_author tagged_place: name={author_name!r} url={author_url!r}"
                )
                continue

            post_raw_url = item.get("post_url") or author_url
            header_action = (item.get("header_action") or "").strip()

            extracted_posts.append({
                "post_url": post_raw_url,
                "author_name": author_name,
                "author_url": author_url,
                "author_subtitle": item.get("author_subtitle") or "",
                "header_action": header_action,
                "content_text": content[:500],
                "hashtags_in_post": tags_found,
                "exact_match": exact_match,
            })
    except Exception as exc:
        logger.warning(f"[Scanner] Lỗi bóc tách bài viết hashtag: {exc}")

    return extracted_posts


# Chọn ảnh đại diện Page. CDN Facebook: avatar có path ".../t39.30808-1/..."; ảnh bìa / ảnh bài là "-6",
# và bản nền mờ của chúng có "fb50" trong tham số stp. Thà để null còn hơn lưu nhầm ảnh bìa / avatar người khác.
_PICK_AVATAR_JS = r"""
const _cleanImgSrc = (el) => {
  if (!el) return '';
  const s = el.getAttribute('xlink:href') || el.getAttribute('href') || el.getAttribute('src') || '';
  if (!/^https?:/i.test(s) || s.includes('rsrc.php')) return '';
  if (!s.includes('scontent') && !s.includes('fbcdn')) return '';
  return s;
};
const _isAvatarSrc = (s) => /\/t\d+\.\d+-1\//.test(s) && !/[?&]stp=[^&]*_fb\d+/.test(s);
const _pickAvatar = (headerRoot) => {
  const SEL = 'image, img';
  // Không lấy avatar của nick đang đăng nhập (banner/nav) hay của người đăng / bình luận
  const outside = (el) => !!el.closest(
    '[role="banner"], [role="navigation"], [role="article"], [role="dialog"], [role="feed"]');
  const scan = (els, minSize) => {
    for (const im of els) {
      const src = _cleanImgSrc(im);
      if (!src || !_isAvatarSrc(src) || outside(im)) continue;
      const r = im.getBoundingClientRect();
      if (r.width > 0 && r.width < minSize) continue;  // facepile / icon nhỏ
      return src;
    }
    return null;
  };
  // Tầng 1: phần tử có nhãn ảnh đại diện
  const wraps = Array.from(document.querySelectorAll(
    '[aria-label*="ảnh đại diện" i], [aria-label*="profile picture" i]'));
  const labelled = [];
  for (const w of wraps) labelled.push(...Array.from(w.querySelectorAll(SEL)));
  const main = document.querySelector('[role="main"]');
  return scan(labelled, 60)
    || (headerRoot ? scan(Array.from(headerRoot.querySelectorAll(SEL)), 60) : null)
    || (main ? scan(Array.from(main.querySelectorAll(SEL)), 90) : null);
};
"""

# JS collector: h1 + role=heading + aria-level=1 + text khớp tên trong main.
# arguments[0] = authorName từ feed
_VERIFY_EXTRACT_HEADER_JS = _PICK_AVATAR_JS + r"""
const authorName = (arguments[0] || '').toString().trim();
const href = (location.href || '');
const mainRoot = document.querySelector('[role="main"]') || document.body;

const GENERIC = new Set([
  'notifications','thông báo','home','trang chủ','search','tìm kiếm',
  'messages','tin nhắn','menu','facebook','feeds','watch','marketplace',
  'groups','nhóm','friends','bạn bè','profile','your profile'
]);

function norm(s) {
  return (s || '').toString().trim().replace(/\s+/g, ' ').toLowerCase();
}
function isGeneric(text) {
  const n = norm(text);
  if (!n) return true;
  if (GENERIC.has(n)) return true;
  if (n.startsWith('notification') || n.startsWith('thông báo')) return true;
  return false;
}
function namesMatch(candText, author) {
  const a = norm(author);
  const h = norm(candText);
  if (!a || !h || isGeneric(h)) return false;
  if (h === a || h.indexOf(a) >= 0 || a.indexOf(h) >= 0) return true;
  const strip = t => t.replace(/[^\p{L}\p{N}\s]/gu, '');
  const a2 = strip(a), h2 = strip(h);
  return !!(a2 && h2 && (h2 === a2 || h2.indexOf(a2) >= 0 || a2.indexOf(h2) >= 0));
}
function isVisible(el) {
  if (!el) return false;
  try {
    if (el.getAttribute('aria-hidden') === 'true') return false;
    let p = el;
    for (let i = 0; i < 8 && p; i++) {
      if (p.getAttribute && p.getAttribute('aria-hidden') === 'true') return false;
      p = p.parentElement;
    }
    const st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden' || Number(st.opacity) === 0) return false;
    const r = el.getBoundingClientRect();
    if (!r || r.width <= 0 || r.height <= 0) return false;
    // Không phụ thuộc offsetParent (FB fixed/sticky vẫn hiện)
    return true;
  } catch (e) { return false; }
}
function exactLabel(el) {
  const aria = (el.getAttribute('aria-label') || '').trim();
  const txt = (el.innerText || el.textContent || '').trim().replace(/\s+/g, ' ');
  return { aria, txt };
}

const CATEGORY_LIST = [
  // Tiếng Việt
  "Kênh TV", "TV Channel", "Đài truyền hình", "Tin tức", "Báo chí", "Tạp chí",
  "Cửa hàng", "Cửa hàng thời trang", "Cửa hàng mỹ phẩm", "Mỹ phẩm", "Làm đẹp", "Spa",
  "Thẩm mỹ viện", "Nhà hàng", "Quán cà phê", "Quán ăn", "Thời trang", "Giày dép",
  "Túi xách", "Trang sức", "Đồng hồ", "Điện thoại", "Điện tử", "Nội thất", "Xe cộ",
  "Bất động sản", "Du lịch", "Khách sạn", "Giáo dục", "Trường học", "Y tế", "Phòng khám",
  "Nha khoa", "Thể thao", "Gym", "Âm nhạc", "Ca sĩ", "Diễn viên", "Người nổi tiếng",
  "Blog cá nhân", "Cộng đồng", "Tổ chức", "Dịch vụ", "Vận chuyển", "Siêu thị", "Chợ",
  "Nông sản", "Thú cưng", "Trẻ em", "Đồ chơi", "Sách", "Phim", "Game",
  // Tiếng Anh & DB 19/11
  "Cosmetics store", "Health/beauty", "Beauty Store", "Product/service", "Makeup Artist",
  "Shopping & retail", "Furniture", "Fashion Accessories", "Personal blog",
  "Media/news company", "Entertainment website", "Flea Market", "News", "Restaurant",
  "Beauty", "Fashion", "Shopping", "Community", "Organization", "Music", "Sports",
  "Education", "Health", "Travel", "Hotel", "Digital creator", "Artist", "Musician/band",
  "Public figure", "Author", "Entrepreneur", "Doctor", "Lawyer", "Real Estate",
  "Apparel & clothing", "Clothing store", "Convenience store", "Grocery store", "Bakery",
  "Cafe", "Coffee shop", "Bar", "Pub", "Night club", "Jewelry/watches", "E-commerce website",
  "Baby & children's clothing store", "Commercial & industrial", "Consulting agency",
  "Advertising/marketing", "Science, technology & engineering", "Blogger", "Writer",
  "Photographer", "Video creator", "Graphic designer", "Web designer", "Software company"
];

const CATEGORY_NORM_MAP = new Map();
CATEGORY_LIST.forEach(cat => {
  const k = cat.toLowerCase().replace(/\s*\/\s*/g, '/').replace(/\s*&\s*/g, ' & ').replace(/\s+/g, ' ').trim();
  CATEGORY_NORM_MAP.set(k, cat);
});

function matchCategory(str) {
  if (!str) return null;
  const s = str.toString().trim();
  if (!s || s.length > 50) return null;
  const k = s.toLowerCase().replace(/\s*\/\s*/g, '/').replace(/\s*&\s*/g, ' & ').replace(/\s+/g, ' ').trim();
  if (CATEGORY_NORM_MAP.has(k)) {
    return CATEGORY_NORM_MAP.get(k);
  }
  const k2 = k.replace(/[·•]/g, '').trim();
  if (CATEGORY_NORM_MAP.has(k2)) {
    return CATEGORY_NORM_MAP.get(k2);
  }
  return null;
}
function isCategory(str) {
  return !!matchCategory(str);
}

function cleanPhoneVN(s) {
  if (!s) return '';
  const digits = s.toString().replace(/[^\d]/g, '');
  if (digits.startsWith('84') && (digits.length === 11 || digits.length === 12)) {
    return '0' + digits.slice(2);
  }
  return digits;
}

function isPhoneVN(str) {
  if (!str) return false;
  const raw = str.toString().trim();
  if (raw.includes('$') || raw.includes('₫') || raw.includes('%')) return false;
  const digits = cleanPhoneVN(raw);
  if (/^0(?:3[2-9]|5[2689]|7[06-9]|8[1-9]|9[0-9])\d{7}$/.test(digits)) return true;
  if (/^02[0-9]\d{7,8}$/.test(digits)) return true;
  return false;
}
function describeEl(el, source) {
  const text = ((el.innerText || el.textContent || '').trim().split('\n')[0] || '').trim();
  const r = el.getBoundingClientRect();
  return {
    el: el,
    text: text,
    tag: (el.tagName || '').toLowerCase(),
    role: (el.getAttribute('role') || ''),
    visible: isVisible(el),
    aria_hidden: el.getAttribute('aria-hidden') === 'true',
    width: r ? r.width : 0,
    height: r ? r.height : 0,
    generic: isGeneric(text),
    in_main: !!(mainRoot && mainRoot.contains(el)),
    source: source
  };
}
function isPostOnlyContainer(node) {
  if (!node) return false;
  const sample = ((node.innerText || '') + '').slice(0, 1200);
  if (/Actions for this post|Tùy chọn bài viết|Tuỳ chọn bài viết/i.test(sample)) return true;
  const btns = Array.from(node.querySelectorAll('[role="button"], a[role="link"]')).slice(0, 40);
  let profileAction = 0;
  let postOnly = 0;
  for (const el of btns) {
    const t = ((el.getAttribute('aria-label') || '') + ' ' + (el.innerText || '')).trim().replace(/\s+/g, ' ');
    if (!t || t.length > 80) continue;
    if (/Theo dõi|Follow|Nhắn tin|Message|Thêm bạn|Add friend|Bạn bè|Friends|Subscribe|Learn more|Call now/i.test(t)) {
      profileAction++;
    } else if (/^(Like|React|Leave a comment|Comment|Share|Thích|Bình luận|Chia sẻ)$/i.test(t)) {
      postOnly++;
    }
  }
  if (postOnly >= 2 && profileAction === 0) return true;
  const fbHits = (sample.match(/\bFacebook\b/gi) || []).length;
  if (fbHits >= 3 && profileAction === 0 && !/(người theo dõi|followers?)/i.test(sample)) return true;
  return false;
}

function getAuthorHeaderRoot(seed, preferCover) {
  if (!seed) return null;
  // preferCover: neo gần đầu main / cover thay vì leo quá sâu vào bài đăng
  if (preferCover && mainRoot) {
    const coverCand = mainRoot.querySelector('[data-pagelet*="Profile"], [data-pagelet*="profile"], [role="banner"]')
      || seed.closest('[data-pagelet]')
      || null;
    if (coverCand && !isPostOnlyContainer(coverCand)) {
      const hasName = namesMatch((coverCand.innerText || '').slice(0, 400), authorName);
      if (hasName || !authorName) return coverCand;
    }
  }
  let best = seed.parentElement;
  let node = seed.parentElement;
  for (let depth = 0; depth < 7 && node; depth++) {
    const role = (node.getAttribute && node.getAttribute('role')) || '';
    if (role === 'main' || role === 'navigation' || role === 'complementary') break;
    if (node === document.body || node === document.documentElement) break;
    try { if ((node.innerText || '').length > 12000) break; } catch (e) {}
    if (isPostOnlyContainer(node)) {
      node = node.parentElement;
      continue;
    }
    best = node;
    const hasAction = Array.from(node.querySelectorAll('[role="button"], a[role="link"], a')).slice(0, 60).some(el => {
      if (el.closest('[role="navigation"]')) return false;
      if (el.closest('[aria-label="Notifications"], [aria-label="Thông báo"]')) return false;
      const t = ((el.getAttribute('aria-label') || '') + ' ' + (el.innerText || '')).trim().replace(/\s+/g, ' ');
      if (t.length < 2 || t.length > 80) return false;
      if (/^(Like|React|Leave a comment|Comment|Share)$/i.test(t)) return false;
      return /Theo dõi|Follow|Nhắn tin|Message|Thêm bạn|Add friend|Bạn bè|Friends|Subscribe|Learn more|Call now/i.test(t);
    });
    if (hasAction && depth >= 1) return node;
    node = node.parentElement;
  }
  if (best && isPostOnlyContainer(best)) return null;
  return best;
}

// —— Collector mở rộng (không chỉ h1) ——
const seen = new Set();
const collected = [];
function pushCand(el, source) {
  if (!el || seen.has(el)) return;
  seen.add(el);
  collected.push(describeEl(el, source));
}
Array.from(document.querySelectorAll('h1')).forEach(el => pushCand(el, 'h1'));
Array.from(document.querySelectorAll('[role="heading"]')).forEach(el => pushCand(el, 'heading'));
Array.from(document.querySelectorAll('[aria-level="1"]')).forEach(el => pushCand(el, 'aria-level-1'));
// Trong main: element text ngắn khớp tên tác giả
if (authorName && mainRoot) {
  const want = norm(authorName);
  const walk = Array.from(mainRoot.querySelectorAll('h1, h2, span, div, a, strong')).slice(0, 400);
  for (const el of walk) {
    const t = ((el.innerText || el.textContent || '').trim().split('\n')[0] || '').trim();
    if (!t || t.length > 120) continue;
    if (!namesMatch(t, authorName)) continue;
    // Ưu tiên node gần đúng độ dài tên (tránh cả khối lớn)
    if (Math.abs(norm(t).length - want.length) > Math.max(40, want.length)) continue;
    pushCand(el, 'main_text');
  }
}

const allH1s = collected.map(c => ({
  text: c.text, tag: c.tag, role: c.role, visible: c.visible,
  aria_hidden: c.aria_hidden, width: c.width, height: c.height,
  generic: c.generic, in_main: c.in_main, source: c.source
}));

const authorInMain = !!(authorName && mainRoot && namesMatch(
  ((mainRoot.innerText || '').slice(0, 2500)), authorName
));

let chosenEl = null;
let chosenMeta = null;
if (authorName) {
  // Ưu tiên heading-like visible khớp tên
  const rank = (c) => {
    if (c.source === 'h1') return 0;
    if (c.source === 'heading' || c.source === 'aria-level-1') return 1;
    return 2;
  };
  const ranked = collected.slice().sort((a, b) => rank(a) - rank(b));
  for (const c of ranked) {
    if (!c.visible || c.aria_hidden || c.generic) continue;
    if (c.width <= 0 || c.height <= 0) continue;
    if (!namesMatch(c.text, authorName)) continue;
    chosenEl = c.el;
    chosenMeta = c;
    break;
  }
}

const preferCover = !!(arguments[1]);
const h1Matched = !!chosenEl;
let pageName = chosenMeta ? chosenMeta.text : '';
let headerRoot = chosenEl ? getAuthorHeaderRoot(chosenEl, preferCover) : null;
if (headerRoot && isPostOnlyContainer(headerRoot)) {
  headerRoot = chosenEl ? getAuthorHeaderRoot(chosenEl, true) : null;
  if (headerRoot && isPostOnlyContainer(headerRoot)) headerRoot = null;
}

let headerText = '';
let headerButtons = [];
let headerTabs = [];
let category = '';
let phone = '';
let followerText = '';
let headerContainerHint = '';

if (headerRoot && chosenEl) {
  // Chỉ lấy trong container của h1 đúng — không lấy topbar/Notifications / bài đăng
  headerContainerHint = (headerRoot.getAttribute && (headerRoot.getAttribute('data-pagelet') || headerRoot.getAttribute('role'))) || (headerRoot.tagName || '');
  headerText = (headerRoot.innerText || '').slice(0, 1500).replace(/\s+/g, ' ').trim();
  const seenBtn = new Set();
  const nodes = Array.from(headerRoot.querySelectorAll(
    '[role="button"], a[role="link"], a, div[role="button"], [aria-label]'
  )).slice(0, 100);
  for (const el of nodes) {
    if (el.closest('[role="navigation"]')) continue;
    if (el.closest('[aria-label="Notifications"], [aria-label="Thông báo"]')) continue;
    const { aria, txt } = exactLabel(el);
    // Cho phép aria dài hơn (Add Friend + tên)
    const label = (aria && aria.length <= 80) ? aria : txt;
    if (!label || label.length < 2 || label.length > 80) continue;
    if (/notification/i.test(label)) continue;
    const key = label.toLowerCase();
    if (seenBtn.has(key)) continue;
    seenBtn.add(key);
    headerButtons.push(label);
  }
  Array.from(headerRoot.querySelectorAll('[role="tab"]')).slice(0, 24).forEach(t => {
    const lab = (t.innerText || t.getAttribute('aria-label') || '').trim();
    if (lab) headerTabs.push(lab.split('\n')[0].trim());
  });

  // 1. Tầng 1: regex Trang • X (chỉ nhận khi X khớp từ điển danh mục)
  const catMatch = headerText.match(/(?:Trang|Page)\s*[·•]\s*([^\n·•|]{2,80})/i);
  if (catMatch) {
    const matched = matchCategory(catMatch[1]);
    if (matched) category = matched;
  }

  // 2. Tìm vị trí "Highlighted details" trong headerButtons
  const hlIdx = headerButtons.findIndex(b => (b || '').trim().toLowerCase() === 'highlighted details');
  if (hlIdx !== -1) {
    const candidates = headerButtons.slice(hlIdx + 1, hlIdx + 12);
    for (const item of candidates) {
      const raw = (item || '').trim();
      if (!raw) continue;
      const matchedCat = matchCategory(raw);
      if (matchedCat && !category) {
        category = matchedCat;
      } else if (isPhoneVN(raw) && !phone) {
        phone = cleanPhoneVN(raw);
      }
    }
  }

  // 3. Quét thêm trong các dòng Highlighted details của headerRoot hoặc headerText (dạng "Danh mục · username · $$ · SĐT")
  if (!category || !phone) {
    const rawLines = ((headerRoot && headerRoot.innerText) || headerText || '')
      .split('\n')
      .map(l => l.trim())
      .filter(Boolean);
    for (const line of rawLines) {
      if (line.includes('·') || line.includes('•')) {
        const parts = line.split(/[·•]/).map(p => p.trim()).filter(Boolean);
        for (const part of parts) {
          const matchedCat = matchCategory(part);
          if (matchedCat && !category) {
            category = matchedCat;
          } else if (isPhoneVN(part) && !phone) {
            phone = cleanPhoneVN(part);
          }
        }
      }
    }
  }

  // 4. Nếu phone vẫn chưa có, quét regex SĐT VN trong headerText
  if (!phone && headerText) {
    const phoneMatch = headerText.match(/(?:^|[^\d])(0(?:3[2-9]|5[2689]|7[06-9]|8[1-9]|9[0-9])[\s.-]?\d{3}[\s.-]?\d{4})(?:[^\d]|$)/);
    if (phoneMatch) {
      phone = cleanPhoneVN(phoneMatch[1]);
    } else {
      const telMatch = headerText.match(/(?:^|[^\d])(02[0-9][\s.-]?\d{3,4}[\s.-]?\d{4})(?:[^\d]|$)/);
      if (telMatch) {
        phone = cleanPhoneVN(telMatch[1]);
      }
    }
  }

  // 5. Tầng 2 fallback theo dòng: Tìm dòng chứa "người theo dõi"/"followers", rồi trong 12 dòng sau lấy dòng đầu tiên khớp từ điển danh mục
  if (!category) {
    const rawLines = ((headerRoot && headerRoot.innerText) || (mainRoot && mainRoot.innerText) || '')
      .split('\n')
      .map(s => s.trim())
      .filter(Boolean);
    const flIdx = rawLines.findIndex(l => /người\s*theo\s*dõi|followers?/i.test(l));
    if (flIdx !== -1) {
      const windowLines = rawLines.slice(flIdx + 1, flIdx + 13);
      for (const line of windowLines) {
        if (line.length > 40 || line.includes('•') || line.includes('·')) continue;
        if (norm(line) === norm(authorName) || norm(line) === norm(pageName)) continue;
        if (/^(Nhắn tin|Message|Theo dõi|Follow|Xem ngay|Thích|Like|Chia sẻ|Share|Lưu|Save|Tìm kiếm|Search)$/i.test(line)) continue;
        const matchedCat = matchCategory(line);
        if (matchedCat) {
          category = matchedCat;
          break;
        }
      }
    }
  }

  const likeFollow = headerText.match(
    /([\d.,]+)\s*(?:nghìn|ngàn|triệu|k|m)?\s*(?:lượt\s*thích|likes?)\s*[·•]\s*([\d.,]+)\s*(?:nghìn|ngàn|triệu|n|k|m)?\s*(?:người\s*theo\s*dõi|followers?)/i
  );
  if (likeFollow) followerText = likeFollow[0];
  else {
    const mFl = headerText.match(
      /([\d]+(?:[.,][\d]+)*)\s*(nghìn|ngàn|triệu|n|k|tr|m)?\s*(người\s*theo\s*dõi|followers?)\b/i
    );
    if (mFl) followerText = mFl[0];
  }
}

const mainSample = ((mainRoot && mainRoot.innerText) || '').slice(0, 3500);
let isVerified = headerRoot ? false : null;
if (headerRoot && (
  headerRoot.querySelector(
    '[aria-label*="Verified"], [aria-label*="verified"], [aria-label*="Đã xác minh"], [aria-label*="Xác minh"], [aria-label*="xác minh"], ' +
    '[title*="Verified"], [title*="verified"], [title*="xác minh"], [title*="Xác minh"]'
  ) ||
  Array.from(headerRoot.querySelectorAll('svg title')).some((el) => /verified|xác minh/i.test(el.textContent || ''))
)) {
  isVerified = true;
}
const avatarUrl = _pickAvatar(headerRoot);

// Có dòng phụ / nút / follower trong container → header "đủ"
const hasSubtitle = !!(followerText || category || phone ||
  /(?:Trang|Page)\s*[·•]|người theo dõi|followers?|lượt thích|likes?/i.test(headerText));
const headerReady = h1Matched && (!!hasSubtitle || headerButtons.length > 0);

return {
  page_name: pageName,
  page_url: href,
  header_text: headerText,
  header_buttons: headerButtons,
  header_tabs: headerTabs,
  follower_text: followerText,
  category: category,
  phone: phone || null,
  main_sample: mainSample.slice(0, 2000),
  is_verified: isVerified,
  avatar_url: avatarUrl,
  header_root_found: !!headerRoot,
  header_container_selector: headerContainerHint || '',
  h1_found: h1Matched,
  h1_matched_author: h1Matched,
  header_ready: headerReady,
  author_in_main: authorInMain,
  all_h1s: allH1s.slice(0, 30),
  author_name_arg: authorName,
  chosen_tag: chosenMeta ? (chosenMeta.tag || '') : '',
  chosen_source: chosenMeta ? (chosenMeta.source || '') : '',
  prefer_cover: preferCover
};
"""


_VERIFY_ABOUT_TEXT_JS = r"""
const body = (document.body && document.body.innerText) ? document.body.innerText : '';
let category = '';
const catMatch = body.match(/(?:Hạng mục|Category)\s*[:\n]\s*([^\n]{2,80})/i);
if (catMatch) category = catMatch[1].trim();
return { about_text: body.slice(0, 5000), category: category };
"""

_EXTRACT_AVATAR_ONLY_JS = _PICK_AVATAR_JS + "return _pickAvatar(null);"


def _wait_late_avatar(driver, wait_s: float = 1.5) -> Optional[str]:
    """Chờ avatar thật gắn vào DOM (poll 0.25s); không có → None."""
    end = time.time() + wait_s
    while True:
        src = driver.execute_script(_EXTRACT_AVATAR_ONLY_JS)
        if src or time.time() >= end:
            return src or None
        time.sleep(0.25)


VERIFY_AUTHOR_DEADLINE_SEC = 15.0
VERIFY_PAGE_LOAD_TIMEOUT_SEC = 18.0
_FIXTURE_DUMP_PATH = None  # set khi cần dump live


def _remaining_timeout(deadline: float, step_cap: float) -> float:
    left = max(0.05, deadline - time.time())
    return min(step_cap, left)


def _deadline_exceeded(deadline: float) -> bool:
    return time.time() >= deadline


def _is_tab_closed_exc(exc: BaseException) -> bool:
    """NoSuchWindow / target closed / invalid session khi tab verify bị đóng."""
    name = type(exc).__name__
    msg = str(exc).lower()
    if name in ("NoSuchWindowException", "NoSuchFrameException"):
        return True
    if "no such window" in msg or "target window already closed" in msg:
        return True
    if "web view not found" in msg or "invalid session id" in msg:
        return True
    if name == "WebDriverException" and (
        "no such window" in msg or "already closed" in msg or "not connected" in msg
    ):
        return True
    return False


def _ensure_scanner_page_load_timeout(driver) -> None:
    try:
        driver.set_page_load_timeout(int(VERIFY_PAGE_LOAD_TIMEOUT_SEC))
    except Exception:
        pass


def _window_stop(driver) -> None:
    """Chặn load tiếp sau khi header đã đủ — không chờ vòng xoay."""
    try:
        driver.execute_script("try { window.stop(); } catch (e) {}")
    except Exception:
        pass


def _probe_header_name_follower(driver, author_name: str) -> Dict[str, Any]:
    """
    Probe nhẹ: tên + follower trong vùng chính/header.
    Không chờ readyState complete / spinner biến mất.
    """
    script = r"""
const authorName = (arguments[0] || '').toString().trim();
function norm(s) {
  return (s || '').toString().trim().replace(/\s+/g, ' ').toLowerCase();
}
const main = document.querySelector('[role="main"]') || document.body;
const sample = ((main && main.innerText) || '').slice(0, 3500);
const sampleN = norm(sample);
const nameN = norm(authorName);
const hasName = !!(nameN && sampleN.indexOf(nameN) >= 0);
const flRe = /([\d]+(?:[.,][\d]+)*)\s*(nghìn|ngàn|triệu|n|k|tr|m)?\s*(người\s*theo\s*dõi|followers?)\b/i;
const likeFl = /(?:lượt\s*thích|likes?)\s*[·•].*(?:người\s*theo\s*dõi|followers?)/i;
const hasFollower = flRe.test(sample) || likeFl.test(sample);
let spinner = false;
try {
  const spins = document.querySelectorAll('[role="progressbar"], [aria-busy="true"], svg[aria-valuetext]');
  for (const el of spins) {
    const r = el.getBoundingClientRect();
    if (r && r.width > 8 && r.height > 8) { spinner = true; break; }
  }
} catch (e) {}
return {
  has_name: hasName,
  has_follower: hasFollower,
  readyState: (document.readyState || ''),
  spinner: spinner,
  sample_len: sample.length
};
"""
    try:
        return driver.execute_script(script, author_name or "") or {}
    except Exception as exc:
        if _is_tab_closed_exc(exc):
            raise
        logger.debug(f"[Scanner] probe header: {exc}")
        return {}


def _read_header_signals(
    driver,
    author_name: str = "",
    *,
    prefer_cover: bool = False,
) -> Dict[str, Any]:
    try:
        return driver.execute_script(
            _VERIFY_EXTRACT_HEADER_JS, author_name or "", bool(prefer_cover)
        ) or {}
    except Exception as exc:
        if _is_tab_closed_exc(exc):
            raise
        logger.warning(f"[Scanner] _read_header_signals exception: {exc}")
        return {"_extract_error": str(exc)[:200]}


def _format_all_h1s_log(all_h1s: Any) -> str:
    rows = []
    for h in (all_h1s or [])[:30]:
        if not isinstance(h, dict):
            continue
        rows.append(
            f"tag={h.get('tag') or h.get('source')!r} text={h.get('text')!r} "
            f"visible={h.get('visible')} hidden={h.get('aria_hidden')} "
            f"generic={h.get('generic')} size={h.get('width')}x{h.get('height')} "
            f"src={h.get('source')!r}"
        )
    return " | ".join(rows) if rows else "(none)"


def _safe_current_url(driver) -> Tuple[Optional[str], Optional[str]]:
    """Đọc current_url; không nuốt exception — trả (url_or_None, error_or_None)."""
    try:
        url = driver.current_url
        if url is None:
            return None, "current_url_returned_None"
        return str(url), None
    except Exception as exc:
        if _is_tab_closed_exc(exc):
            raise
        logger.warning(f"[Scanner] đọc current_url exception: {exc}")
        return None, f"{type(exc).__name__}:{exc}"


def _open_and_switch_verify_tab(
    driver,
    author_url: str,
    cleaned_author: str,
    deadline: float,
    main_handle: str,
) -> Tuple[Optional[str], Optional[str], Dict[str, Any]]:
    """
    window.open → chờ handle mới → switch → chờ current_url chứa slug/id tác giả.
    Trả (new_handle, current_url, meta). meta.reason = tab_switch_failed nếu lỗi.
    """
    meta: Dict[str, Any] = {
        "main_handle": main_handle,
        "handles_before": list(driver.window_handles),
    }
    before = set(driver.window_handles)
    try:
        driver.execute_script("window.open(arguments[0], '_blank');", author_url)
    except Exception as exc:
        meta["reason"] = "tab_switch_failed"
        meta["detail"] = f"window_open_exc:{exc}"
        logger.warning(f"[Scanner] window.open exception: {exc}")
        return None, None, meta

    tab_wait_end = time.time() + _remaining_timeout(deadline, 2.5)
    opened: List[str] = []
    while time.time() < tab_wait_end and not opened:
        opened = list(set(driver.window_handles) - before)
        if opened:
            break
        time.sleep(0.12)
    if not opened:
        handles = list(driver.window_handles)
        meta["handles_after"] = handles
        if len(handles) <= 1:
            meta["reason"] = "tab_switch_failed"
            meta["detail"] = "no_new_handle"
            return None, None, meta
        new_handle = handles[-1]
    else:
        new_handle = opened[0]

    meta["new_handle"] = new_handle
    meta["handles_after"] = list(driver.window_handles)
    try:
        driver.switch_to.window(new_handle)
    except Exception as exc:
        meta["reason"] = "tab_switch_failed"
        meta["detail"] = f"switch_exc:{exc}"
        logger.warning(f"[Scanner] switch_to window exception: {exc}")
        return None, None, meta

    # Timeout + chặn media ngay sau switch — trước khi poll URL/header
    _ensure_scanner_page_load_timeout(driver)
    try:
        meta["cdp_blocked"] = _cdp_block_heavy_resources(driver)
    except Exception:
        meta["cdp_blocked"] = False

    # Chờ URL ổn định & khớp tác giả (không chờ document complete)
    curr: Optional[str] = None
    url_err: Optional[str] = None
    url_deadline = time.time() + _remaining_timeout(deadline, 4.0)
    ok_url = False
    url_detail = "pending"
    while time.time() < url_deadline:
        curr, url_err = _safe_current_url(driver)
        if url_err:
            meta["url_error"] = url_err
        if curr:
            ok_url, url_detail = author_tab_url_matches(curr, cleaned_author)
            if ok_url:
                break
            cl = curr.lower()
            if cl not in ("about:blank", "") and url_detail not in (
                "blank_tab",
                "empty_current_url",
            ):
                # URL đã resolve nhưng không phải author → fail sớm
                break
        time.sleep(0.12)
    else:
        curr, url_err = _safe_current_url(driver)
        if url_err:
            meta["url_error"] = url_err
        if curr:
            ok_url, url_detail = author_tab_url_matches(curr, cleaned_author)
        else:
            ok_url, url_detail = False, url_err or "empty_current_url"

    meta["current_url"] = curr
    meta["url_match"] = ok_url
    meta["url_detail"] = url_detail
    logger.info(
        f"[Scanner] tab switch: main={main_handle!r} new={new_handle!r}"
        f" handles={len(meta.get('handles_after') or [])}"
        f" current_url={curr!r} match={ok_url} detail={url_detail!r}"
        f" url_err={url_err!r}"
    )

    if not curr or not ok_url:
        meta["reason"] = "tab_switch_failed"
        meta["detail"] = url_detail if curr else (url_err or "empty_current_url")
        return new_handle, curr, meta

    meta["reason"] = "ok"
    return new_handle, curr, meta


def _wait_header_ready(
    driver,
    deadline: float,
    author_name: str = "",
    poll_sec: float = 0.5,
    stop_load: bool = True,
) -> Dict[str, Any]:
    """
    Chỉ chờ tên tác giả + follower trong vùng chính/header (poll 0.5s).
    Không chờ readyState complete, không chờ spinner biến mất, không chờ network idle.
    Đủ → (stop_load) window.stop() → đọc header đầy đủ.
    stop_load=False: KHÔNG window.stop() — để panel trái (Chi tiết / Liên hệ) tiếp tục render,
    nơi gọi tự stop sau khi đọc panel.
    """
    last_probe: Dict[str, Any] = {}
    while not _deadline_exceeded(deadline):
        last_probe = _probe_header_name_follower(driver, author_name)
        has_name = bool(last_probe.get("has_name"))
        has_fl = bool(last_probe.get("has_follower"))
        # Đủ tên + follower → dừng load rồi extract
        if has_name and has_fl:
            if stop_load:
                _window_stop(driver)
            info = _read_header_signals(driver, author_name)
            info["readyState"] = last_probe.get("readyState")
            info["spinner"] = last_probe.get("spinner")
            info["probed_early"] = True
            logger.info(
                f"[Scanner] header đủ (name+follower) readyState={last_probe.get('readyState')!r}"
                f" spinner={last_probe.get('spinner')} — {'window.stop() rồi ' if stop_load else ''}đọc"
            )
            return info
        # Có tên + nút hành động (profile không follower) — vẫn stop & đọc
        if has_name:
            peek = _read_header_signals(driver, author_name)
            if peek.get("h1_matched_author") and (
                peek.get("follower_text")
                or peek.get("header_buttons")
                or peek.get("category")
            ):
                if stop_load:
                    _window_stop(driver)
                peek["readyState"] = last_probe.get("readyState")
                peek["spinner"] = last_probe.get("spinner")
                peek["probed_early"] = True
                return peek
        time.sleep(min(poll_sec, _remaining_timeout(deadline, poll_sec)))

    # Hết deadline — thử stop + đọc lần cuối (có thể thiếu follower)
    _window_stop(driver)
    info = _read_header_signals(driver, author_name) or {}
    info["readyState"] = last_probe.get("readyState")
    info["spinner"] = last_probe.get("spinner")
    info["probed_early"] = False
    info["probe_has_name"] = last_probe.get("has_name")
    info["probe_has_follower"] = last_probe.get("has_follower")
    if not info.get("h1_matched_author") and not last_probe.get("has_name"):
        info["_page_load_timeout"] = True
    return info


def _fetch_about_text(driver, author_url: str, deadline: float) -> Dict[str, Any]:
    try:
        cleaned = clean_page_url(author_url) or author_url
        about_url = build_about_url(cleaned)
        if not about_url or _deadline_exceeded(deadline):
            return {}
        try:
            driver.get(about_url)
        except Exception as get_exc:
            # Timeout / eager: trang có thể đã có nội dung — tiếp tục nếu còn cửa sổ
            if _is_tab_closed_exc(get_exc):
                raise
            logger.debug(f"[Scanner] about get (có thể timeout): {get_exc}")
        wait_left = _remaining_timeout(deadline, 2.0)
        time.sleep(min(0.4, wait_left))
        if _deadline_exceeded(deadline):
            return {}
        _window_stop(driver)
        res = driver.execute_script(_VERIFY_ABOUT_TEXT_JS) or {}
        if res.get("category"):
            try:
                from .page_detail_scan import clean_category
                res["category"] = clean_category(res.get("category")) or ""
            except Exception:
                pass
        return res
    except Exception as exc:
        if _is_tab_closed_exc(exc):
            raise
        logger.debug(f"[Scanner] about fetch lỗi: {exc}")
        return {}


def _is_media_current_url(url: str) -> bool:
    lower = (url or "").lower()
    return any(
        x in lower
        for x in ("/reel", "/stories", "/story", "/watch", "/reels/")
    )


def _cdp_block_heavy_resources(driver) -> bool:
    """Chặn ảnh/video/font trên tab hiện tại. Trả True nếu bật được."""
    try:
        driver.execute_cdp_cmd("Network.enable", {})
        driver.execute_cdp_cmd(
            "Network.setBlockedURLs",
            {
                "urls": [
                    "*.png", "*.jpg", "*.jpeg", "*.gif", "*.webp", "*.svg",
                    "*.mp4", "*.webm", "*.m4v",
                    "*.woff", "*.woff2", "*.ttf", "*.otf",
                ]
            },
        )
        return True
    except Exception:
        return False


# ── Đọc panel Chi tiết / Liên kết / Thông tin liên hệ ngay trong tab verify ──
_PANEL_BUDGET_SEC = 3.0   # tổng thời gian tối đa cho cả bước đọc panel
_PANEL_WAIT_SEC = 2.0     # chờ mục "Thông tin liên hệ" sau khi bấm "Xem thêm về ..."
_PANEL_POLL_SEC = 0.25

_PANEL_STATE_JS = r"""
const doClick = !!arguments[0];
const norm = (s) => (s || '').replace(/\s+/g, ' ').trim();
const main = document.querySelector('[role="main"]') || document.body;
const seen = new Set();
for (const el of Array.from(main.querySelectorAll('span, div, h2, h3, [role="heading"]'))) {
  const t = norm(el.innerText || el.textContent);
  if (!t || t.length > 40) continue;
  if (/^(thông tin liên hệ|contact info|contact)$/i.test(t)) seen.add('contact');
  else if (/^(chi tiết|details)$/i.test(t)) seen.add('details');
  else if (/^(liên kết|links|trang web và liên kết|websites and social links)$/i.test(t)) seen.add('links');
  else if (/^(giới thiệu|intro)$/i.test(t)) seen.add('intro');
}
const has = seen.has('contact'), any = seen.size > 0, headings = Array.from(seen);
if (has || !doClick) return { has: has, any: any, headings: headings, clicked: false };
let best = null, bestLen = 1e9;
for (const el of Array.from(document.querySelectorAll('span, div, a, [role="button"]'))) {
  const t = norm(el.innerText || el.textContent);
  if (!t || t.length > 80 || t.length >= bestLen) continue;
  if (/^(xem thêm về |see more about )/i.test(t)) { best = el; bestLen = t.length; }
}
if (!best) return { has: false, any: any, headings: headings, clicked: false };
try {
  (best.closest('[role="button"], a, button') || best).click();
} catch (e) {
  try { best.click(); } catch (e2) { return { has: false, any: any, headings: headings, clicked: false }; }
}
return { has: false, any: any, headings: headings, clicked: true };
"""

# Panel coi như ổn định khi chừng này giây liên tiếp không có thêm heading mới
# (FB render Chi tiết / Liên kết trước, Thông tin liên hệ sau)
_PANEL_CONTACT_GRACE_SEC = 1.5
# Đọc lần 2 khi thiếu SĐT + email: tổng chờ thêm so với lần thấy heading đầu + grace không quá chừng này
_PANEL_RETRY_WAIT_SEC = 1.5
_PANEL_HEADING_ORDER = ("details", "links", "contact", "intro")
_MAIN_PANEL_SETTLE_GRACE_SEC = 0.8


def _bio_phone(header_text: str) -> Optional[str]:
    """SĐT trong bio/giới thiệu ở header của chính Page (không quét bài đăng)."""
    try:
        from .page_detail_scan import find_phone, intro_text

        return find_phone(intro_text(header_text or ""))
    except Exception:
        return None


def _format_panel_headings(seen) -> str:
    return ",".join(h for h in _PANEL_HEADING_ORDER if h in seen)


def _read_detail_in_verify_tab(
    driver,
    page_url: str,
    page_name: str,
    page_key: str,
    deadline: float,
    stop_event: Optional[threading.Event] = None,
) -> Dict[str, Any]:
    """
    Đọc đầy đủ thông tin Page ngay trong tab verify (đồng bộ với luồng Dán link):
    1. Đang ở trang chính: chờ ngắn để cột trái (Details / Links / Intro) kịp render rồi đọc
       _READ_HEADER_JS (header_text nguyên dòng, links, panel_items, category).
    2. Gọi page_detail_scan.scan_page_contacts(...) để mở /about → /directory_contact_info
       (và /directory_links hoặc /about_contact_and_basic_info nếu cần), gộp cùng trang chính.
    3. Chỉ đặt detail_status='SCANNED' khi thực sự đọc được nội dung (tránh ghi đè rỗng khi lỗi).
    """
    result: Dict[str, Any] = {"detail_status": "NOT_SCANNED"}
    try:
        from .page_detail_scan import (
            _EXTRA_DETAIL_FIELDS,
            _READ_HEADER_JS,
            clean_category,
            exec_json_js,
            dump_debug_text,
            extract_category,
            extract_contact_info,
            intro_text,
            scan_page_contacts,
        )

        # 1. Chờ ngắn cột trái trên trang chính (tối đa _PANEL_BUDGET_SEC)
        t0 = time.time()
        wait_cap = max(0.5, min(_PANEL_BUDGET_SEC, max(0.5, deadline - t0)))
        t_end = t0 + wait_cap
        seen: set = set()
        last_new_at: Optional[float] = None
        while True:
            if stop_event and stop_event.is_set():
                break
            state = driver.execute_script(_PANEL_STATE_JS, False) or {}
            now = time.time()
            new_headings = set(state.get("headings") or []) - seen
            if new_headings:
                seen |= new_headings
                last_new_at = now
                result["panel_headings"] = _format_panel_headings(seen)
            if now >= t_end:
                break
            # FB vẽ Chi tiết / Liên kết trước, "Thông tin liên hệ" sau → có mục liên hệ là đủ
            if "contact" in seen:
                break
            if last_new_at is not None and (now - last_new_at) >= _PANEL_CONTACT_GRACE_SEC:
                break
            time.sleep(_PANEL_POLL_SEC)

        raw_main = exec_json_js(driver, _READ_HEADER_JS) or {}
        main_header_text = raw_main.get("header_text") or ""
        main_links = raw_main.get("links") or []
        main_panel_items = raw_main.get("panel_items") or []
        main_category = clean_category(extract_category(main_header_text, page_name=page_name))
        result["main_header_text"] = main_header_text
        if main_category:
            result["category"] = main_category

        # 2. Cột trái trang chính đã có liên hệ → dùng luôn, KHÔNG mở /about (nhanh ~2s thay vì 8–19s).
        #    Chưa có mục liên hệ / SĐT / email → mới mở /about -> /directory_contact_info (đồng bộ luồng Dán link).
        ev = stop_event if stop_event is not None else threading.Event()
        main_contacts = extract_contact_info(
            intro_text(main_header_text),
            main_links,
            main_panel_items,
            page_url=page_url,
            page_name=page_name,
        )
        main_has_contact_rows = any((p or {}).get("section") == "contact" for p in main_panel_items)
        # Chỉ có website / địa chỉ chưa đủ: SĐT + email thường nằm ở /directory_contact_info
        main_enough = bool(
            main_has_contact_rows or main_contacts.get("phone") or main_contacts.get("email")
        )
        if ev.is_set() or main_enough:
            if main_enough:
                logger.debug(f"[Scanner] detail({page_key}): đủ liên hệ trên trang chính — bỏ qua /about")
            contacts = dict(main_contacts)
            contacts.setdefault("category", None)
            raw_abouts: List[Dict[str, Any]] = []
        else:
            contacts = scan_page_contacts(
                driver,
                page_url,
                main_header_text,
                ev,
                header_panel_items=main_panel_items,
                header_links=main_links,
                page_name=page_name,
            )
            raw_abouts = contacts.get("_raw") or []

        has_about_content = any(
            bool(((r or {}).get("about_text") or "").strip()) for r in raw_abouts
        )
        has_any_contact = any(
            contacts.get(k) for k in ("phone", "email", "website", "address")
        )
        if not (has_about_content or main_panel_items or has_any_contact):
            logger.info(
                f"[Scanner] detail_not_loaded sau {time.time() - t0:.1f}s ({page_key}) — giữ NOT_SCANNED"
            )
            return result

        final_category = main_category or clean_category(contacts.get("category"))
        extra = {k: contacts.get(k) for k in _EXTRA_DETAIL_FIELDS}
        result.update(
            {
                "category": final_category,
                "phone": contacts.get("phone") or None,
                "email": contacts.get("email") or None,
                "website": contacts.get("website") or None,
                "address": contacts.get("address") or None,
                "description": (
                    json.dumps(extra, ensure_ascii=False)
                    if any(v is not None for v in extra.values())
                    else None
                ),
                "detail_status": "SCANNED",
                "detail_scanned_at": datetime.now(timezone.utc)
                .replace(tzinfo=None)
                .isoformat(sep=" ", timespec="seconds"),
            }
        )
        if page_key:
            dump_debug_text(
                page_key,
                main_header_text,
                raw_abouts,
                {
                    "page_name": page_name,
                    "follower_text": None,
                    "category": final_category,
                    "phone": result.get("phone"),
                    "email": result.get("email"),
                    "website": result.get("website"),
                    "address": result.get("address"),
                },
            )
        logger.debug(
            f"[Scanner] detail({page_key}) cat={final_category!r} phone={result['phone']!r}"
            f" email={result['email']!r} website={result['website']!r} address={result['address']!r}"
        )
    except Exception as exc:
        if _is_tab_closed_exc(exc):
            raise
        logger.debug(f"[Scanner] đọc chi tiết trong tab verify lỗi (bỏ qua): {exc}")
        result = {"detail_status": "NOT_SCANNED", "panel_headings": result.get("panel_headings")}
    return result


def _read_panel_in_verify_tab(driver, deadline: float) -> Dict[str, Any]:
    """
    Đọc panel liên hệ của Page ngay trên tab verify (không mở /about, không thêm tab).
    Chờ panel render (FB vẽ header trước, panel trái sau) tối đa _PANEL_BUDGET_SEC rồi mới đọc:
      - bấm "Xem thêm về ..." 1 lần nếu chưa có mục "Thông tin liên hệ" (chờ tối đa _PANEL_WAIT_SEC);
      - chờ ít nhất 1 heading panel (Chi tiết / Liên kết / Thông tin liên hệ) xuất hiện;
      - chưa có "Thông tin liên hệ" → chờ tới khi _PANEL_CONTACT_GRACE_SEC liên tiếp không có heading mới.
    Đọc xong mà thiếu cả SĐT lẫn email, đồng thời chưa có dòng liên hệ nào → chờ thêm rồi đọc lại 1 lần,
    chỉ bù field còn trống. "panel_headings" trong kết quả chỉ để ghi log.
    Không bao giờ ném lỗi / không đặt FAILED: đọc được >= 1 mục panel → SCANNED, ngược lại
    NOT_SCANNED ("panel_not_loaded") để job DETAIL backfill. Không vượt deadline của verify.
    """
    result: Dict[str, Any] = {"detail_status": "NOT_SCANNED"}
    try:
        # Import trong hàm: page_detail_scan import ngược scanner ở đầu file
        from .page_detail_scan import _EXTRA_DETAIL_FIELDS, _READ_HEADER_JS, exec_json_js, extract_contact_info

        t0 = time.time()
        t_end = min(t0 + _PANEL_BUDGET_SEC, deadline)
        if t0 >= t_end:
            return result

        state = driver.execute_script(_PANEL_STATE_JS, True) or {}
        clicked = bool(state.get("clicked"))
        click_end = time.time() + _PANEL_WAIT_SEC if clicked else None
        seen: set = set()
        first_seen_at: Optional[float] = None
        last_new_at: Optional[float] = None
        while True:
            now = time.time()
            new_headings = set(state.get("headings") or []) - seen
            if new_headings:
                seen |= new_headings
                last_new_at = now
                if first_seen_at is None:
                    first_seen_at = now
                result["panel_headings"] = _format_panel_headings(seen)
            if state.get("has") or now >= t_end:
                break
            if clicked and now >= click_end:
                break
            if not clicked and last_new_at is not None and now - last_new_at >= _PANEL_CONTACT_GRACE_SEC:
                break
            time.sleep(_PANEL_POLL_SEC)
            state = driver.execute_script(_PANEL_STATE_JS, False) or {}
        if time.time() >= deadline:
            return result  # hết deadline verify: bỏ qua panel

        if not state.get("any"):
            logger.info(f"[Scanner] panel_not_loaded sau {time.time() - t0:.1f}s — giữ NOT_SCANNED")
            return result

        raw = exec_json_js(driver, _READ_HEADER_JS) or {}
        panel_items = raw.get("panel_items") or []
        info = extract_contact_info("", raw.get("links") or [], panel_items) if panel_items else {}
        has_contact_rows = any(p.get("section") == "contact" for p in panel_items)

        if not info.get("phone") and not info.get("email") and not has_contact_rows:
            try:
                # Phần grace đã chờ dài hơn "heading đầu + grace" được trừ vào lần chờ này
                now = time.time()
                waited_extra = 0.0
                if not clicked and first_seen_at is not None:
                    waited_extra = max(0.0, now - min(first_seen_at + _PANEL_CONTACT_GRACE_SEC, t_end))
                retry_end = min(now + max(0.0, _PANEL_RETRY_WAIT_SEC - waited_extra), deadline)
                had_contact = "contact" in seen
                while True:
                    left = retry_end - time.time()
                    if left <= 0:
                        break
                    time.sleep(min(_PANEL_POLL_SEC, left))
                    if had_contact:
                        continue  # đã có heading, chỉ chờ các dòng bên dưới render
                    seen |= set((driver.execute_script(_PANEL_STATE_JS, False) or {}).get("headings") or [])
                    if "contact" in seen:
                        # Heading vừa hiện: thêm 1 nhịp cho các dòng bên dưới
                        time.sleep(max(0.0, min(_PANEL_POLL_SEC, retry_end - time.time())))
                        break
                result["panel_headings"] = _format_panel_headings(seen)
                if time.time() < deadline:
                    raw2 = exec_json_js(driver, _READ_HEADER_JS) or {}
                    items2 = raw2.get("panel_items") or []
                    if items2:
                        info2 = extract_contact_info("", raw2.get("links") or [], items2)
                        for k, v in info2.items():
                            if v is not None and v != "" and info.get(k) in (None, ""):
                                info[k] = v
                        panel_items = panel_items or items2
            except Exception as exc:
                logger.debug(f"[Scanner] đọc lại panel lỗi (giữ kết quả lần 1): {exc}")

        if not panel_items:
            logger.info("[Scanner] panel_not_loaded (không đọc được mục nào) — giữ NOT_SCANNED")
            return result

        extra = {k: info.get(k) for k in _EXTRA_DETAIL_FIELDS}
        result.update(
            {
                # Cùng định dạng với SĐT từ "Highlighted details": chỉ gồm số (giữ + đầu nếu có)
                "phone": re.sub(r"[\s.\-]", "", info.get("phone") or "") or None,
                "email": info.get("email") or None,
                "website": info.get("website") or None,
                "address": info.get("address") or None,
                "description": (
                    json.dumps(extra, ensure_ascii=False)
                    if any(v is not None for v in extra.values())
                    else None
                ),
                "detail_status": "SCANNED",
                "detail_scanned_at": datetime.now(timezone.utc).replace(tzinfo=None).isoformat(sep=" ", timespec="seconds"),
            }
        )
        logger.debug(
            f"[Scanner] panel phone={result['phone']!r} email={result['email']!r}"
            f" website={result['website']!r}"
        )
    except Exception as exc:
        logger.debug(f"[Scanner] đọc panel trong tab verify lỗi (bỏ qua): {exc}")
        result = {"detail_status": "NOT_SCANNED", "panel_headings": result.get("panel_headings")}
    return result


def _cdp_unblock_resources(driver) -> None:
    try:
        driver.execute_cdp_cmd("Network.setBlockedURLs", {"urls": []})
    except Exception:
        pass


def _dump_classify_fixture(signals: Dict[str, Any], entity: str, reason: str) -> None:
    """Ghi một mẫu header khi chạy live (append JSONL) để bổ sung fixture."""
    try:
        import os
        dump_dir = os.path.join(os.path.dirname(__file__), "fixtures")
        os.makedirs(dump_dir, exist_ok=True)
        path = os.path.join(dump_dir, "classify_headers_live.jsonl")
        row = {
            "page_name": signals.get("page_name"),
            "url": signals.get("page_url"),
            "header_text": (signals.get("header_text") or "")[:800],
            "header_buttons": signals.get("header_buttons") or [],
            "header_tabs": signals.get("header_tabs") or [],
            "follower_text": signals.get("follower_text") or "",
            "entity": entity,
            "reason": reason,
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _cache_is_definitive(result: Optional[Dict[str, Any]]) -> bool:
    """Chỉ PAGE chắc / PROFILE reject cứng mới được cache — không cache soft-fail."""
    if not result or not isinstance(result, dict):
        return False
    if result.get("_soft_fail"):
        return False
    if result.get("_verify_rejected"):
        return True
    if result.get("page_key") and not result.get("_soft_fail"):
        return True
    return False


def load_known_page_keys(owner_key: str) -> Set[str]:
    """
    Khoá mọi Page trong Danh sách page (scanned_pages) của owner + alias + khoá tách từ page_url
    → so khớp với link tác giả trước khi mở tab. Lỗi DB → tập rỗng (không bỏ qua gì).
    """
    keys: Set[str] = set()
    try:
        for row in db.fetch_all(
            "SELECT page_key, page_url FROM scanned_pages WHERE owner_key = %s", (owner_key,)
        ) or []:
            if row.get("page_key"):
                keys.add(str(row["page_key"]))
            url = row.get("page_url")
            if url:
                pk, _q = extract_page_identifier(clean_page_url(url) or url)
                if pk:
                    keys.add(pk)
        for row in db.fetch_all(
            "SELECT alias_key FROM page_key_aliases WHERE owner_key = %s", (owner_key,)
        ) or []:
            if row.get("alias_key"):
                keys.add(str(row["alias_key"]))
    except Exception as exc:
        logger.warning(f"[Scanner] Không đọc được danh sách page để bỏ qua Page đã có: {exc}")
    keys.discard("")
    return keys


def _author_keys(*urls: str) -> Set[str]:
    """Các dạng khoá của link tác giả (khoá cache, page_key) để so với Danh sách page."""
    out: Set[str] = set()
    for url in urls:
        if not url:
            continue
        k = author_verify_cache_key(url)
        if k:
            out.add(k)
        cleaned = clean_page_url(url) or url
        pk, _q = extract_page_identifier(cleaned)
        if pk:
            out.add(pk)
    return out


def _reuse_note(verified: Optional[Dict[str, Any]]) -> str:
    """Ghi chú log khi tác giả dùng lại kết quả kiểm tra của phiên trước (không mở tab)."""
    if not (verified or {}).get("_persist_hit"):
        return ""
    age = (verified or {}).get("_persist_age_days")
    when = "hôm nay" if age == 0 else (f"{age} ngày trước" if age else "trước đó")
    return f" (dùng kết quả đã kiểm tra {when}, không mở lại trang)"


def _cache_lookup(
    author_cache: Optional[Dict[str, Any]],
    author_url: str,
) -> Optional[Dict[str, Any]]:
    if not author_cache:
        return None
    key = author_verify_cache_key(author_url)
    if not key or "l.php" in key.lower():
        return None
    hit = author_cache.get(key)
    if hit is not None and _cache_is_definitive(hit):
        return dict(hit)
    # Tương thích key cũ = cleaned URL
    cleaned = clean_page_url(author_url) or author_url
    if cleaned and "l.php" not in cleaned.lower():
        hit2 = author_cache.get(cleaned)
        if hit2 is not None and _cache_is_definitive(hit2):
            return dict(hit2)
    page_key, _ = extract_page_identifier(cleaned)
    if page_key and "l.php" not in page_key.lower():
        hit3 = author_cache.get(f"page_key:{page_key}") or author_cache.get(page_key)
        if hit3 is not None and _cache_is_definitive(hit3):
            return dict(hit3)
    return None


def _cache_store(
    author_cache: Optional[Dict[str, Any]],
    author_url: str,
    result: Dict[str, Any],
) -> None:
    """Chỉ ghi cache kết quả dứt khoát (PAGE / PROFILE). Không ghi soft-fail / l.php."""
    if author_cache is None or not author_url:
        return
    if not _cache_is_definitive(result):
        return
    key = author_verify_cache_key(author_url)
    if not key or "l.php" in key.lower():
        return
    author_cache[key] = dict(result)
    cleaned = clean_page_url(author_url) or ""
    if cleaned and "l.php" not in cleaned.lower():
        author_cache[cleaned] = dict(result)
    pk = result.get("page_key")
    if pk and "l.php" not in str(pk).lower():
        author_cache[f"page_key:{pk}"] = dict(result)
        author_cache[pk] = dict(result)


def _feed_tab_still_alive(driver, main_handle: Optional[str]) -> bool:
    try:
        handles = list(driver.window_handles or [])
    except Exception:
        return False
    if not handles:
        return False
    if main_handle and main_handle in handles:
        return True
    # Feed có thể đổi handle — còn ≥1 tab khác coi như còn phiên
    return len(handles) >= 1


def verify_and_extract_page_in_new_tab(
    driver,
    author_url: str,
    *,
    author_name: str = "",
    author_cache: Optional[Dict[str, Any]] = None,
    deadline_sec: float = VERIFY_AUTHOR_DEADLINE_SEC,
    dump_fixture: bool = True,
    stop_event: Optional[threading.Event] = None,
    min_followers: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """
    Mở tab verify (window.open), chờ tên+follower rồi classify.
    Không chờ page load complete / spinner. Tab đóng → soft-fail, không ném lên phiên.
    """
    if stop_event and stop_event.is_set():
        return {
            "_verify_rejected": False,
            "_soft_fail": True,
            "reason": "stopped",
            "entity_kind": "UNKNOWN",
            "follower_count": 0,
            "category": None,
            "raw_lines": [],
        }
    if not author_url:
        return None
    if is_media_facebook_url(author_url):
        logger.info(f"[Scanner] verify bỏ qua media url: {author_url}")
        return None
    ok_url, _aq, skip_r = is_valid_author_candidate_url(author_url)
    if not ok_url:
        logger.info(f"[Scanner] skipped_non_author {skip_r}: url={author_url!r}")
        return None
    if author_name_looks_like_url(author_name):
        logger.info(f"[Scanner] skipped_non_author urlish_name: name={author_name!r}")
        return None

    cleaned_author = clean_page_url(author_url) or author_url
    if "l.php" in cleaned_author.lower():
        logger.info(f"[Scanner] skipped_non_author lphp_cleaned: {cleaned_author!r}")
        return None
    author_name = (author_name or "").strip()
    if author_cache:
        purge_invalid_author_cache_keys(author_cache)
    cached = _cache_lookup(author_cache, author_url) or _cache_lookup(author_cache, cleaned_author)
    if cached is not None:
        cached["_cache_hit"] = True
        logger.info(f"[Scanner] verify cache hit: {author_verify_cache_key(author_url) or cleaned_author}")
        return cached

    deadline = time.time() + max(5.0, float(deadline_sec or VERIFY_AUTHOR_DEADLINE_SEC))
    try:
        main_handle = driver.current_window_handle
    except Exception as exc:
        if _is_tab_closed_exc(exc):
            return {
                "_soft_fail": True,
                "reason": "tab_closed_by_user_or_error",
                "detail": "feed_or_session_gone_before_verify",
                "_feed_gone": True,
            }
        raise
    new_handle = None
    cdp_on = False
    curr_url: Optional[str] = None
    out: Optional[Dict[str, Any]] = None
    try:
        _ensure_scanner_page_load_timeout(driver)
        new_handle, curr_url, switch_meta = _open_and_switch_verify_tab(
            driver, author_url, cleaned_author, deadline, main_handle
        )
        if switch_meta.get("reason") == "tab_switch_failed":
            # Phân biệt đóng tab vs switch fail thường
            detail = switch_meta.get("detail") or "tab_switch_failed"
            reason = "tab_switch_failed"
            if "no such window" in str(detail).lower() or "closed" in str(detail).lower():
                reason = "tab_closed_by_user_or_error"
            out = {
                "_soft_fail": True,
                "reason": reason,
                "detail": detail,
                "current_url": curr_url,
                "cleaned_author": cleaned_author,
                "main_handle": switch_meta.get("main_handle"),
                "new_handle": switch_meta.get("new_handle"),
                "handles": len(switch_meta.get("handles_after") or []),
                "url_error": switch_meta.get("url_error"),
                "_feed_gone": not _feed_tab_still_alive(driver, main_handle),
            }
            return out

        # CDP có thể đã bật trong _open_and_switch; bật lại an toàn nếu chưa
        cdp_on = bool(switch_meta.get("cdp_blocked")) or _cdp_block_heavy_resources(driver)

        if _deadline_exceeded(deadline):
            # Vẫn thử đọc nếu header đã có (không coi timeout Selenium là lỗi cứng)
            try:
                _window_stop(driver)
                info_early = _read_header_signals(driver, author_name)
                if info_early.get("h1_matched_author") and (
                    info_early.get("follower_text") or info_early.get("header_buttons")
                ):
                    info = info_early
                    info["readyState"] = info.get("readyState")
                    info["probed_early"] = True
                else:
                    probe_rs = None
                    probe_sp = None
                    try:
                        pr = _probe_header_name_follower(driver, author_name)
                        probe_rs, probe_sp = pr.get("readyState"), pr.get("spinner")
                    except Exception:
                        pass
                    return {
                        "_soft_fail": True,
                        "reason": "page_load_timeout",
                        "detail": "deadline_before_read",
                        "current_url": curr_url,
                        "header_text": (info_early or {}).get("header_text"),
                        "header_buttons": (info_early or {}).get("header_buttons"),
                        "follower_text": (info_early or {}).get("follower_text"),
                        "all_h1s": (info_early or {}).get("all_h1s"),
                        "all_h1s_log": _format_all_h1s_log((info_early or {}).get("all_h1s")),
                        "readyState": (info_early or {}).get("readyState") or probe_rs,
                        "spinner": (info_early or {}).get("spinner") if (info_early or {}).get("spinner") is not None else probe_sp,
                        "header_container_selector": (info_early or {}).get("header_container_selector") or "",
                        "header_valid": False,
                    }
            except Exception as early_exc:
                if _is_tab_closed_exc(early_exc):
                    raise
                return {
                    "_soft_fail": True,
                    "reason": "page_load_timeout",
                    "detail": "deadline_before_read",
                    "current_url": curr_url,
                    "header_valid": False,
                    "readyState": None,
                    "spinner": None,
                }
        else:
            # stop_load=False: window.stop() sẽ gọi SAU khi đọc panel (xem bên dưới)
            info = _wait_header_ready(driver, deadline, author_name=author_name, poll_sec=0.5, stop_load=False)
        # Refresh URL sau khi chờ header (có thể navigate)
        curr2, url_err2 = _safe_current_url(driver)
        if curr2:
            curr_url = curr2
        elif url_err2:
            logger.warning(f"[Scanner] current_url sau header: {url_err2}")

        def _soft_out(reason: str, detail: str = "", **extra: Any) -> Dict[str, Any]:
            """Soft-fail thống nhất log — không cache."""
            base = {
                "_soft_fail": True,
                "reason": reason,
                "detail": detail,
                "header_text": (info.get("header_text") or "")[:400],
                "header_buttons": list(info.get("header_buttons") or []),
                "header_tabs": list(info.get("header_tabs") or []),
                "follower_text": (info.get("follower_text") or "").strip(),
                "page_name": (info.get("page_name") or "").strip(),
                "category": (info.get("category") or "").strip() or None,
                "phone": info.get("phone") or None,
                "current_url": curr_url,
                "readyState": info.get("readyState"),
                "spinner": info.get("spinner"),
                "header_container_selector": info.get("header_container_selector") or "",
                "header_valid": extra.pop("header_valid", False),
                "all_h1s_log": _format_all_h1s_log(info.get("all_h1s")),
                "author_name": author_name,
            }
            base.update(extra)
            return base

        page_name = (info.get("page_name") or "").strip()
        follower_raw = (info.get("follower_text") or "").strip()
        header_text = info.get("header_text") or ""
        header_buttons = list(info.get("header_buttons") or [])
        header_tabs = list(info.get("header_tabs") or [])
        main_sample = info.get("main_sample") or ""
        all_h1s = info.get("all_h1s") or []
        h1s_log = _format_all_h1s_log(all_h1s)

        # Probe readyState/spinner nếu extract chưa có
        if info.get("readyState") is None or info.get("spinner") is None:
            try:
                probe = _probe_header_name_follower(driver, author_name)
                if info.get("readyState") is None:
                    info["readyState"] = probe.get("readyState")
                if info.get("spinner") is None:
                    info["spinner"] = probe.get("spinner")
            except Exception:
                pass

        logger.info(
            f"[Scanner] header probe readyState={info.get('readyState')!r}"
            f" spinner={info.get('spinner')!r} matched={info.get('h1_matched_author')}"
            f" follower={follower_raw!r}"
            f" container={info.get('header_container_selector')!r}"
        )

        # Không lấy được heading khớp tên tác giả
        if not info.get("h1_matched_author"):
            detail = "page_load_timeout" if info.get("_page_load_timeout") else "no_author_h1"
            reason = "page_load_timeout" if info.get("_page_load_timeout") else "load"
            logger.warning(
                f"[Scanner] không tìm heading khớp {author_name!r}."
                f" current_url={curr_url!r} readyState={info.get('readyState')!r}"
                f" spinner={info.get('spinner')!r} candidates: {h1s_log}"
            )
            return _soft_out(reason, detail, header_valid=False, all_h1s=all_h1s,
                             chosen_tag=info.get("chosen_tag"),
                             author_in_main=info.get("author_in_main"))

        # Header vẫn là Notifications (phòng thủ)
        _ht0 = header_text.strip().lower()
        if _ht0 == "notifications" or _ht0.startswith("notifications"):
            logger.warning(
                f"[Scanner] header vẫn Notifications sau chọn heading. candidates: {h1s_log}"
            )
            return _soft_out("load", "header_still_notifications", header_valid=False, all_h1s=all_h1s)

        load_ok = bool(page_name) and bool(header_text)
        if not load_ok:
            return _soft_out("load", "no_header", header_valid=False, all_h1s=all_h1s)

        # Phân biệt header hợp lệ vs container bài đăng
        header_ok, header_why = is_valid_profile_header(
            header_text=header_text,
            header_buttons=header_buttons,
            follower_text=follower_raw,
            category=info.get("category") or "",
            page_name=page_name,
        )
        if not header_ok:
            # Retry 1 lần: cuộn đầu trang + prefer_cover
            if not _deadline_exceeded(deadline):
                try:
                    driver.execute_script("try { window.scrollTo(0, 0); } catch (e) {}")
                    time.sleep(min(0.35, _remaining_timeout(deadline, 0.35)))
                    _window_stop(driver)
                    info_retry = _read_header_signals(driver, author_name, prefer_cover=True)
                    if info_retry.get("readyState") is None:
                        try:
                            probe2 = _probe_header_name_follower(driver, author_name)
                            info_retry["readyState"] = probe2.get("readyState")
                            info_retry["spinner"] = probe2.get("spinner")
                        except Exception:
                            pass
                    pn2 = (info_retry.get("page_name") or "").strip()
                    fl2 = (info_retry.get("follower_text") or "").strip()
                    ht2 = info_retry.get("header_text") or ""
                    hb2 = list(info_retry.get("header_buttons") or [])
                    ok2, why2 = is_valid_profile_header(
                        header_text=ht2,
                        header_buttons=hb2,
                        follower_text=fl2,
                        category=info_retry.get("category") or "",
                        page_name=pn2,
                    )
                    if ok2 and info_retry.get("h1_matched_author"):
                        info = info_retry
                        page_name = pn2
                        follower_raw = fl2
                        header_text = ht2
                        header_buttons = hb2
                        header_tabs = list(info_retry.get("header_tabs") or [])
                        main_sample = info_retry.get("main_sample") or main_sample
                        all_h1s = info_retry.get("all_h1s") or all_h1s
                        h1s_log = _format_all_h1s_log(all_h1s)
                        header_ok, header_why = True, why2
                        logger.info(
                            f"[Scanner] header retry prefer_cover OK reason={why2!r}"
                            f" buttons={header_buttons[:6]!r}"
                        )
                    else:
                        logger.warning(
                            f"[Scanner] header_not_found after retry: why={why2!r}"
                            f" first_why={header_why!r}"
                            f" readyState={info_retry.get('readyState')!r}"
                            f" spinner={info_retry.get('spinner')!r}"
                            f" container={info_retry.get('header_container_selector')!r}"
                            f" header={ht2[:160]!r} buttons={hb2[:8]!r}"
                        )
                        info = info_retry or info
                        return _soft_out(
                            "header_not_found",
                            why2 or header_why,
                            header_valid=False,
                            header_invalid_reason=why2 or header_why,
                            all_h1s=info.get("all_h1s"),
                        )
                except Exception as retry_exc:
                    if _is_tab_closed_exc(retry_exc):
                        raise
                    logger.warning(f"[Scanner] header retry error: {retry_exc}")
                    return _soft_out(
                        "header_not_found",
                        header_why,
                        header_valid=False,
                        header_invalid_reason=header_why,
                    )
            else:
                return _soft_out(
                    "header_not_found",
                    header_why,
                    header_valid=False,
                    header_invalid_reason=header_why,
                )

        entity, reason, debug = classify_page_entity(
            url=info.get("page_url") or author_url,
            header_text=header_text,
            header_buttons=header_buttons,
            header_tabs=header_tabs,
            about_text="",
            main_sample=main_sample,
        )

        # /about chỉ khi thiếu follower VÀ thiếu friend signal
        if entity == "UNKNOWN" and should_open_about(
            entity, header_text, header_buttons, header_tabs
        ):
            if not _deadline_exceeded(deadline):
                about = _fetch_about_text(driver, cleaned_author, deadline)
                about_text = about.get("about_text") or ""
                if about.get("category") and not info.get("category"):
                    info["category"] = about["category"]
                entity, reason, debug = classify_page_entity(
                    url=info.get("page_url") or author_url,
                    header_text=header_text,
                    header_buttons=header_buttons,
                    header_tabs=header_tabs,
                    about_text=about_text,
                    main_sample=main_sample,
                )
                # Quay lại trang chính nếu cần follower (còn thời gian)
                if entity == "PAGE" and not follower_raw and not _deadline_exceeded(deadline):
                    try:
                        try:
                            driver.get(cleaned_author)
                        except Exception as nav_exc:
                            if _is_tab_closed_exc(nav_exc):
                                raise
                            logger.debug(f"[Scanner] reload author (timeout ok): {nav_exc}")
                        time.sleep(min(0.4, _remaining_timeout(deadline, 0.4)))
                        _window_stop(driver)
                        info2 = _read_header_signals(driver, author_name, prefer_cover=True)
                        if info2.get("follower_text"):
                            follower_raw = (info2.get("follower_text") or "").strip()
                            info["follower_text"] = follower_raw
                        if info2.get("page_name"):
                            page_name = (info2.get("page_name") or page_name).strip()
                        if info2.get("header_buttons"):
                            header_buttons = list(info2.get("header_buttons") or header_buttons)
                    except Exception as reload_exc:
                        if _is_tab_closed_exc(reload_exc):
                            raise
                        pass

        # Sau classify PAGE, nếu avatar_url vẫn null: unblock CDP, chờ 1.5s, đọc lại avatar trước khi đóng tab
        if entity == "PAGE" and not info.get("avatar_url"):
            try:
                handles_now = list(driver.window_handles or [])
                if new_handle and new_handle in handles_now:
                    driver.switch_to.window(new_handle)
                    if cdp_on:
                        _cdp_unblock_resources(driver)
                        cdp_on = False
                    late_avatar = _wait_late_avatar(driver)
                    if late_avatar:
                        info["avatar_url"] = late_avatar
            except Exception as e:
                logger.debug(f"[Scanner] late avatar extract error: {e}")

        if dump_fixture:
            _dump_classify_fixture(info, entity, reason)

        if entity == "PROFILE":
            _window_stop(driver)
            out = {
                "_verify_rejected": True,
                "reason": f"profile:{reason}",
                "classify_reason": reason,
                "friend_button_debug": {
                    "zone": debug.get("friend_zone") or "header",
                    "label": debug.get("friend_button"),
                    "source": debug.get("friend_signal_source") or "none",
                    "buttons": header_buttons[:10],
                },
                "header_text": header_text[:400],
                "header_buttons": header_buttons,
                "follower_text": follower_raw,
                "header_valid": True,
                "readyState": info.get("readyState"),
                "spinner": info.get("spinner"),
            }
            _cache_store(author_cache, author_url, out)
            return out

        if entity != "PAGE":
            _window_stop(driver)
            # Header hợp lệ nhưng không đủ tín hiệu → UNKNOWN, không cache, không retry
            return _soft_out(
                "unknown",
                reason or "no_strong_signal",
                header_valid=True,
                header_invalid_reason="",
                classify_reason=reason,
            )

        if reason == "fallback_page_no_friend_signal":
            logger.info(
                f"[Scanner] FALLBACK PAGE: {page_name!r} reason={reason}"
                f" friend_zone={debug.get('friend_zone')!r}"
                f" friend_signal_source={debug.get('friend_signal_source')!r}"
                f" header={header_text[:200]!r} buttons={header_buttons!r}"
            )

        if not page_name or not follower_raw:
            _window_stop(driver)
            return _soft_out(
                "load",
                "page_missing_name_or_follower",
                header_valid=True,
                classify_reason=reason,
            )

        page_url = clean_page_url(info.get("page_url") or author_url)
        if is_media_facebook_url(page_url):
            _window_stop(driver)
            return _soft_out("wrong_url", page_url, header_valid=True)
        page_key, quality = extract_page_identifier(page_url)
        if not page_key or quality == "weak":
            _window_stop(driver)
            return _soft_out("unknown", "weak_page_key", header_valid=True)

        follower_count, follower_text = parse_follower_count(follower_raw)
        if follower_count is None:
            _window_stop(driver)
            return _soft_out("load", "follower_parse_fail", header_valid=True)

        # Đọc đầy đủ chi tiết (trang chính + /about + /directory_contact_info) đồng bộ luồng Dán link.
        # Bỏ qua bước mở /about nếu Page không đạt ngưỡng min_followers để giữ tốc độ quét.
        passes_min_followers = (
            min_followers is None or int(follower_count) > int(min_followers)
        )
        panel: Dict[str, Any] = {}
        if passes_min_followers and not (stop_event and stop_event.is_set()):
            try:
                if new_handle and new_handle in list(driver.window_handles or []):
                    driver.switch_to.window(new_handle)
            except Exception:
                pass
            panel = _read_detail_in_verify_tab(
                driver,
                page_url,
                page_name,
                page_key,
                deadline,
                stop_event=stop_event,
            )
        _window_stop(driver)

        from .page_detail_scan import clean_category, find_phone

        bio_phone = None
        if not panel.get("phone"):
            bio_phone = _bio_phone(panel.get("main_header_text") or header_text)
        info_phone = find_phone(info.get("phone") or "") if info.get("phone") else None
        final_category = (
            clean_category(panel.get("category"))
            or clean_category(info.get("category"))
            or None
        )
        final_phone = panel.get("phone") or bio_phone or info_phone or None

        elapsed = time.time() - (deadline - max(5.0, float(deadline_sec or VERIFY_AUTHOR_DEADLINE_SEC)))
        logger.info(
            f"[Scanner] classify={entity} reason={reason!r} name={page_name!r}"
            f" category={final_category!r} phone={final_phone!r}"
            f" email={'có' if panel.get('email') else 'không'}"
            f" website={'có' if panel.get('website') else 'không'}"
            f" address={'có' if panel.get('address') else 'không'}"
            f" detail={panel.get('detail_status') or 'NOT_SCANNED'}"
            f" panel_headings={panel.get('panel_headings') or 'không'}"
            f" avatar={info.get('avatar_url')!r}"
            f" elapsed={elapsed:.1f}s readyState={info.get('readyState')!r}"
            f" spinner={info.get('spinner')!r} buttons={header_buttons[:6]!r}"
            f" follower={follower_raw!r} header_valid={header_ok}"
            f" friend_zone={debug.get('friend_zone')!r}"
            f" friend_src={debug.get('friend_signal_source')!r}"
            f" header={header_text[:120]!r}"
        )

        out = {
            "page_key": page_key,
            "page_name": page_name,
            "page_url": page_url,
            "avatar_url": info.get("avatar_url"),
            "category": final_category,
            "phone": final_phone,
            "email": panel.get("email"),
            "website": panel.get("website"),
            "address": panel.get("address"),
            "description": panel.get("description"),
            "detail_status": panel.get("detail_status") or "NOT_SCANNED",
            "detail_scanned_at": panel.get("detail_scanned_at"),
            "follower_count": follower_count,
            "follower_text": follower_text or follower_raw,
            "is_verified": info.get("is_verified"),
            "is_sponsored": False,
            "identifier_quality": quality,
            "classify_reason": reason,
            "header_text": header_text[:400],
            "header_buttons": header_buttons,
            "header_valid": True,
            "friend_zone": debug.get("friend_zone"),
            "friend_signal_source": debug.get("friend_signal_source"),
            "readyState": info.get("readyState"),
            "spinner": info.get("spinner"),
        }
        _cache_store(author_cache, author_url, out)
        return out
    except Exception as exc:
        if _is_tab_closed_exc(exc):
            feed_alive = _feed_tab_still_alive(driver, main_handle)
            logger.warning(
                f"[Scanner] tab verify đóng giữa chừng ({author_url}): {exc}"
                f" · feed_alive={feed_alive}"
            )
            out = {
                "_soft_fail": True,
                "reason": "tab_closed_by_user_or_error",
                "detail": f"{type(exc).__name__}:{exc}"[:240],
                "current_url": curr_url,
                "_feed_gone": not feed_alive,
            }
            # Không cache — lần sau / batch sau có thể thử lại
            return out
        logger.warning(f"[Scanner] Lỗi xác minh Page tab mới ({author_url}): {exc}")
        return {"_soft_fail": True, "reason": "load", "detail": str(exc)[:200]}
    finally:
        try:
            handles_now = list(driver.window_handles or [])
        except Exception:
            handles_now = []
        try:
            if new_handle and new_handle in handles_now:
                driver.switch_to.window(new_handle)
                if cdp_on:
                    _cdp_unblock_resources(driver)
                    cdp_on = False
                # Nếu là PAGE nhưng avatar_url vẫn null, đọc lại rồi mới đóng tab
                if (
                    out
                    and isinstance(out, dict)
                    and not out.get("_verify_rejected")
                    and not out.get("_soft_fail")
                    and not out.get("avatar_url")
                ):
                    try:
                        late_av = _wait_late_avatar(driver)
                        if late_av:
                            out["avatar_url"] = late_av
                            logger.info(f"[Scanner] avatar_url captured in finally before close: {late_av!r}")
                    except Exception:
                        pass
                driver.close()
        except Exception:
            pass
        try:
            handles_now = list(driver.window_handles or [])
            if main_handle and main_handle in handles_now:
                driver.switch_to.window(main_handle)
            elif handles_now:
                driver.switch_to.window(handles_now[0])
        except Exception:
            pass


def _feed_post_keys_and_height(driver, current_tag: str) -> Tuple[frozenset, int]:
    posts = extract_hashtag_posts_from_driver(driver, current_tag)
    keys = frozenset(p["post_url"] for p in posts if p.get("post_url"))
    try:
        h = int(
            driver.execute_script(
                "return document.documentElement.scrollHeight || document.body.scrollHeight || 0;"
            )
            or 0
        )
    except Exception:
        h = 0
    return keys, h


def _wait_feed_settle_after_scroll(
    driver,
    current_tag: str,
    keys_before: frozenset,
    scroll_h_before: int,
    timeout_sec: float = 6.0,
    poll_sec: float = 0.5,
) -> None:
    """Chờ feed đổi (post keys hoặc scrollHeight) sau scroll — chỉ dẫn 2.5 / 3.2."""
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        time.sleep(poll_sec)
        keys_now, h_now = _feed_post_keys_and_height(driver, current_tag)
        if keys_now != keys_before or h_now != scroll_h_before:
            return


class ScanStopped(BaseException):
    """
    Phiên đã bị bấm dừng. Kế thừa BaseException để các khối `except Exception` / vòng retry
    trong lúc quét không nuốt mất — worker phải thoát ngay và nhả khóa profile.
    """


def _guard_driver_for_session(driver, stop_event: Optional[threading.Event]) -> None:
    """
    Đã bấm dừng thì mọi lệnh Selenium của worker này ném ScanStopped ngay.
    Không có guard: chromedriver đã bị kill nhưng mỗi lệnh vẫn treo ~16s (urllib3 retry),
    worker giữ khóa profile nhiều phút → chạy lại bị BUSY_LOCKED.
    Luồng khác (API dừng, Module 02...) dùng driver này không bị ảnh hưởng.
    """
    raw = getattr(driver, "_m11_raw_execute", None)
    if raw is None:
        raw = driver.execute
        driver._m11_raw_execute = raw
    if stop_event is None:
        driver.execute = raw
        return
    worker_id = threading.get_ident()

    def execute(*args, **kwargs):
        if threading.get_ident() != worker_id:
            return raw(*args, **kwargs)
        if stop_event.is_set():
            raise ScanStopped("Phiên đã dừng")
        try:
            return raw(*args, **kwargs)
        except Exception as exc:
            if stop_event.is_set():
                raise ScanStopped("Phiên đã dừng") from exc
            raise

    driver.execute = execute


def _acquire_profile_lock(lock, stop_event: Optional[threading.Event]) -> bool:
    """Chờ khóa profile tối đa PROFILE_LOCK_WAIT_SEC; bấm dừng trong lúc chờ thì thoát ngay."""
    deadline = time.time() + PROFILE_LOCK_WAIT_SEC
    while True:
        if stop_event is not None and stop_event.is_set():
            raise ScanStopped("Dừng khi đang chờ khóa profile")
        remaining = deadline - time.time()
        if remaining <= 0:
            return False
        if lock.acquire(timeout=min(0.5, remaining)):
            return True


def _acquire_page_scanner_browser(
    target_uid: str,
    owner: str,
    proxy: Any,
    cookie_str: str,
    headless: bool,
    allow_direct_fallback: bool,
    session_id: Optional[int] = None,
) -> Tuple[Any, bool, Any, bool]:
    """
    1 browser / 1 acc trong scope page_scanner, luôn giữ khóa profile suốt phiên:
    - Có driver đúng uid còn sống → tái sử dụng (không mở thêm).
    - Không có → đóng Chrome page_scanner nhàn rỗi (giữ lại từ keep_browser của acc
      không còn job) rồi mở mới cho uid này. Chrome của acc đang chạy job khác được giữ.
    Trả về (driver, created_new_driver, lock, acquired_lock).
    """
    from .browser_session import get_busy_account_uids
    from core.browser import (
        close_driver_for_uid,
        get_active_drivers,
        get_profile_lock,
        load_cookies,
        open_browser,
        close_scoped_active_drivers,
    )

    stop_event = None
    if session_id is not None:
        with _ACTIVE_SESSIONS_LOCK:
            stop_event = _ACTIVE_STOP_EVENTS.get(int(session_id))

    lock = get_profile_lock(target_uid, owner=owner)
    # Vừa dừng khẩn cấp: worker cũ có thể mất vài giây mới thoát và nhả khóa → chờ, không cướp khóa
    # (khóa cũng có thể đang được module khác giữ hợp lệ).
    if not _acquire_profile_lock(lock, stop_event):
        raise RuntimeError(f"Profile của nick {target_uid} đang bị khóa bởi tiến trình khác")

    driver = None
    created = False
    try:
        for existing in get_active_drivers(target_uid, owner=owner, scope="page_scanner"):
            _guard_driver_for_session(existing, stop_event)
            try:
                alive = bool(existing.window_handles)
            except Exception:
                alive = False
            if alive:
                driver = existing
                logger.info(f"[{target_uid}] Tái sử dụng Chrome page_scanner đang mở")
                break

        if driver is None:
            # Đổi acc, phiên đầu hoặc Chrome cũ đã chết: chỉ dọn Chrome nhàn rỗi, không đụng acc đang chạy job khác
            try:
                close_scoped_active_drivers(
                    scope="page_scanner",
                    force=True,
                    exclude_uids=get_busy_account_uids() - {str(target_uid)},
                )
            except Exception:
                pass
            if stop_event is not None and stop_event.is_set():
                raise ScanStopped("Dừng trước khi mở Chrome")
            driver = open_browser(
                uid=target_uid,
                owner=owner,
                proxy=proxy,
                scope="page_scanner",
                headless=headless,
                verify_egress=False,
                allow_direct_fallback=allow_direct_fallback,
            )
            created = True
            _guard_driver_for_session(driver, stop_event)
            if cookie_str:
                load_cookies(driver, cookie_str)
        try:
            _ensure_scanner_page_load_timeout(driver)
        except Exception:
            pass
    except BaseException as exc:
        # Nơi gọi không nhận được lock khi hàm này ném lỗi → phải tự nhả ở đây,
        # nếu không profile bị khóa vĩnh viễn (kể cả Module 02) tới khi restart app.
        try:
            if isinstance(exc, ScanStopped):
                close_scoped_active_drivers(scope="page_scanner", force=True, uids=[str(target_uid)])
            elif driver is not None:
                _guard_driver_for_session(driver, None)
                close_driver_for_uid(target_uid, owner=owner)
        except Exception:
            pass
        finally:
            lock.release()
        raise

    return driver, created, lock, True


def _release_page_scanner_browser(
    stop_reason: str,
    keep_browser: bool,
    acquired_lock: bool,
    lock: Any,
    target_uid: str,
) -> None:
    """
    Giữ Chrome nếu phiên kết thúc bình thường và keep_browser=True (job kế cùng acc).
    Đóng Chrome của ĐÚNG acc phiên này khi dừng khẩn cấp / lỗi / hết đợt
    (keep_browser=False) — không đụng Chrome của job khác đang chạy song song.
    """
    force_close = stop_reason in ("USER_STOPPED", "CHECKPOINT", "ERROR")
    should_close = force_close or not keep_browser

    # Đóng Chrome trước rồi mới nhả khóa profile, để luồng khác không mở cùng profile giữa chừng
    if should_close and target_uid:
        try:
            from core.browser import close_scoped_active_drivers
            close_scoped_active_drivers(scope="page_scanner", force=True, uids=[str(target_uid)])
        except Exception:
            pass

    if acquired_lock and lock:
        try:
            lock.release()
        except Exception:
            pass


# Giới hạn an toàn số bài/hashtag chỉ để chống chạy vô hạn, KHÔNG phải điểm dừng thực tế:
# UI không có ô cấu hình này (gửi mặc định 100) nên luôn nâng lên tối thiểu mức này.
HASHTAG_SAFETY_MAX_POSTS_PER_TAG = 1000


def _hashtag_safety_cap(requested: Any) -> int:
    try:
        requested_n = int(requested or 0)
    except (TypeError, ValueError):
        requested_n = 0
    return max(HASHTAG_SAFETY_MAX_POSTS_PER_TAG, requested_n)


def resolve_hashtag_final_status(
    stop_reason: Optional[str],
    found_count: int,
    target_pages: Optional[int],
) -> str:
    """Chuẩn hóa trạng thái phiên hashtag: thiếu mục tiêu (vd 21/30) luôn đánh PARTIAL thay vì COMPLETED."""
    reason = str(stop_reason or "").upper()
    if reason == "ERROR":
        return "FAILED"
    if reason == "USER_STOPPED":
        return "STOPPED"
    if target_pages is not None and int(target_pages) > 0:
        if reason == "TARGET_REACHED" or int(found_count or 0) >= int(target_pages):
            return "COMPLETED"
        return "PARTIAL"
    if reason in ("TARGET_REACHED", "COMPLETED", "NO_NEW_RESULTS", "CYCLE_DETECTED", "END_MARKER"):
        return "COMPLETED"
    return "PARTIAL"


def run_hashtag_search_flow(
    hashtags: List[str],
    context_keywords: Optional[List[str]] = None,
    min_posts: int = 2,
    max_posts_per_hashtag: int = 100,
    account_uid: Optional[str] = None,
    owner_key: str = "system",
    headless: bool = False,
    allow_direct_fallback: bool = True,
    session_id: Optional[int] = None,
    campaign_id: Optional[str] = None,
    keep_browser: bool = False,
    min_followers: int = 1000,
    target_pages: Optional[int] = None,
    idle_timeout_s: float = 90.0,
    account_uids: Optional[List[str]] = None,
    rotate_every: int = 0,
    pages_on_acc_start: int = 0,
    skip_existing: bool = True,
) -> Dict[str, Any]:
    """
    Quét Fanpage theo Hashtag:
    1. Gõ #tag vào ô Search Facebook → tab Posts (fallback search/posts → /hashtag/).
    2. exact_match + header_action (chỉ loại Join/Group).
    3. Tab phụ xác minh Page + follower; chỉ lưu follower_count > min_followers.
    4. Dừng TARGET_REACHED khi đủ target_pages; idle_timeout_s không có page mới đạt lọc.
    Không dừng theo số bài: chỉ dừng khi TARGET_REACHED, idle_timeout_s không có Page mới đạt lọc,
    hết bài thật (NO_NEW_RESULTS) hoặc USER_STOPPED. max_posts_per_hashtag chỉ là giới hạn an toàn
    rất cao (>= HASHTAG_SAFETY_MAX_POSTS_PER_TAG); chạm giới hạn → stop_reason SAFETY_LIMIT.
    5. rotate_every > 0 và có nhiều acc: đủ N Page đạt lọc trên acc hiện tại → đổi acc kế tiếp, tìm lại
       hashtag và quét tiếp. pages_on_acc_start: số Page acc đầu đã quét ở các phiên trước trong đợt.
    """
    clean_tags = parse_hashtags_input(hashtags)
    if not clean_tags:
        raise ValueError("Danh sách hashtag không được để trống")

    context_kws = [k.strip() for k in (context_keywords or []) if k.strip()]
    max_posts = _hashtag_safety_cap(max_posts_per_hashtag)
    min_posts = max(1, min(min_posts, 10))
    min_followers = max(0, int(min_followers or 0))
    idle_timeout_s = max(5.0, float(idle_timeout_s or 90.0))
    if target_pages is not None:
        target_pages = max(1, int(target_pages))

    # 1. Chọn tài khoản & Preflight check
    from .browser_session import AccountLoginError, AccountRotation

    account = get_scraping_account(account_uid, owner_key=owner_key)
    if not account:
        raise RuntimeError("Không tìm thấy tài khoản Facebook nào hợp lệ trong Module 02 để quét")

    target_uid = str(account.get("uid") or "").strip()
    rotate_every = max(0, int(rotate_every or 0))
    accounts = [account]
    if rotate_every:
        for u in dict.fromkeys(str(u or "").strip() for u in (account_uids or [])):
            if not u or u == target_uid:
                continue
            try:
                extra = get_scraping_account(u, owner_key=owner_key)
            except ValueError as exc:
                logger.warning(f"[Scanner] Bỏ acc xoay vòng {u}: {exc}")
                continue
            if extra:
                accounts.append(extra)
    owner = account.get("user_id") or owner_key
    cookie_str = account.get("cookie") or ""
    proxy = account.get("proxy")

    # 2. Tạo phiên RUNNING (nếu chưa có)
    tag_keyword = ", ".join(f"#{t}" for t in clean_tags)
    session_max_results = target_pages if target_pages is not None else max_posts * len(clean_tags)
    if session_id is None:
        session_id = create_scan_session(
            owner_key=owner_key,
            keyword=tag_keyword,
            account_uid=target_uid,
            source_type="HASHTAG",
            max_results=session_max_results,
            settings={
                "hashtags": clean_tags,
                "context_keywords": context_kws,
                "min_posts": min_posts,
                "max_posts_per_hashtag": max_posts,
                "min_followers": min_followers,
                "target_pages": target_pages,
                "idle_timeout_s": idle_timeout_s,
                "headless": headless,
                "allow_direct_fallback": allow_direct_fallback,
                "keep_browser": keep_browser,
            },
            campaign_id=campaign_id,
        )

    with _ACTIVE_SESSIONS_LOCK:
        if session_id not in _ACTIVE_STOP_EVENTS:
            _ACTIVE_STOP_EVENTS[session_id] = threading.Event()
        if session_id not in _ACTIVE_PAUSE_EVENTS:
            _ACTIVE_PAUSE_EVENTS[session_id] = threading.Event()
        stop_event = _ACTIVE_STOP_EVENTS[session_id]

    # 3. Biến trạng thái phiên
    posts_kho: Set[str] = set()
    candidates: Dict[str, Dict[str, Any]] = {}
    # Chỉ chứa author đã xác nhận Profile / không phải Page
    rejected_author_urls: Set[str] = set()
    # Cache quyết định verify (chỉ PAGE / PROFILE cứng) theo page_key trong phiên
    author_verify_cache: Dict[str, Any] = {}
    persisted_hits = 0  # tác giả dùng lại kết quả kiểm tra của phiên trước (không mở tab)
    # Bỏ qua Page đã có trong Danh sách page: nạp sẵn khoá 1 lần → so khớp tức thì, bỏ TRƯỚC khi mở tab
    known_page_keys: Set[str] = load_known_page_keys(owner_key) if skip_existing else set()
    skipped_existing = 0
    skipped_existing_authors: Set[str] = set()
    purge_invalid_author_cache_keys(author_verify_cache)
    page_kho: Dict[str, Dict[str, Any]] = {}
    seen_batch_signatures: Set[frozenset] = set()
    batch_no = 0
    total_posts_scanned = 0
    total_posts_matched = 0
    total_authors_seen = 0
    total_pages_excluded_filter = 0
    pending_verify_count = 0
    stop_reason = "COMPLETED"
    safety_hit_tags: List[str] = []
    error_message: Optional[str] = None
    start_time = time.time()
    last_qualified_at = start_time
    paused_total = 0.0  # giây tạm dừng — không tính vào MAX_DURATION_SEC
    stagnant_scroll_streak = 0
    use_container_scroll = False

    # Giới hạn lượt cuộn cho MỖI feed (mỗi tài khoản / nguồn feed) — đổi acc / nguồn thì đếm lại
    MAX_SCROLL_BATCHES = 200
    feed_batch_base = 0  # batch_no (trừ lượt lướt bài cũ) lúc bắt đầu feed hiện tại
    NO_NEW_LIMIT = 5
    # Feed đứng: cuộn lên/xuống lại tối đa chừng này lần, rồi đổi nguồn feed / đổi tài khoản
    MAX_FEED_NUDGES = 2
    # Vừa đổi nguồn feed: bài đầu có thể trùng bài đã quét — chừng này giây lướt qua không tính là feed đứng
    SOURCE_SWITCH_CATCHUP_SEC = 45.0
    HEARTBEAT_SEC = 45.0  # im lặng quá lâu → ghi 1 dòng "vẫn đang lướt" để người dùng biết phiên chưa treo
    # Vừa bấm Tiếp tục: chừng này lượt cuộn đầu không tính vào NO_NEW_LIMIT
    RESUME_GRACE_BATCHES = 2
    MAX_DURATION_SEC = 900
    # Acc mới phải cuộn lại qua bài đã quét: không tính vào idle / thời lượng, tối đa chừng này mỗi lần đổi
    MAX_CATCHUP_SEC = 300.0

    driver = None
    created_new_driver = False
    rotation = AccountRotation(
        session_id,
        "HASHTAG",
        accounts,
        owner_key,
        headless=headless,
        allow_direct_fallback=allow_direct_fallback,
        log=lambda message, level="info": append_session_log(session_id, message, level),
    )
    acc_seen_posts: Set[str] = set()  # bài đã thấy trên acc hiện tại
    catchup_left = 0.0  # > 0 khi vừa đổi acc
    catchup_batches = 0

    try:
        from core.browser import human_sleep

        try:
            driver, created_new_driver, rotation.lock, rotation.acquired_lock = _acquire_page_scanner_browser(
                target_uid=target_uid,
                owner=owner,
                proxy=proxy,
                cookie_str=cookie_str,
                headless=headless,
                allow_direct_fallback=allow_direct_fallback,
                session_id=session_id,
            )
        except RuntimeError as lock_err:
            is_busy = "bị khóa" in str(lock_err).lower() or "busy" in str(lock_err).lower()
            stop_reason = "BUSY_LOCKED" if is_busy else "CHECKPOINT"
            error_message = str(lock_err)
            finalize_scan_session(session_id, "PARTIAL", stop_reason, 0, 0, 0, 0, 0, 0, error_message)
            return {"session_id": session_id, "count": 0, "pages": [], "stop_reason": stop_reason}

        rotation.driver = driver
        rotation.count = max(0, int(pages_on_acc_start or 0))
        # Acc đổi sang phải đăng nhập được mới dùng (không thì thử acc kế tiếp)
        rotation.require_login = True
        can_rotate = bool(rotate_every and rotation.can_rotate)

        # Acc đầu cũng phải đăng nhập thật: mất cookie → tự đăng nhập lại (mật khẩu + 2FA) như Module 3
        try:
            rotation.ensure_login(load_home=True)
        except AccountLoginError as login_err:
            if rotation.rotate("chưa đăng nhập được", mark_dead=True):
                driver = rotation.driver
                target_uid = rotation.uid
            else:
                driver = None
                stop_reason = "CHECKPOINT"
                error_message = f"{login_err} — kiểm tra mật khẩu / 2FA ở Quản lý tài khoản"

        tags_label = ", ".join(f"#{t}" for t in clean_tags)
        append_session_log(
            session_id,
            (
                f"Bắt đầu quét {tags_label}"
                f"{f' (mục tiêu {target_pages} Page)' if target_pages else ''}"
                f"{f' · tối thiểu {min_followers:,} người theo dõi' if min_followers else ''}"
                f" · tài khoản {target_uid}."
                f"{f' · bỏ qua {len(known_page_keys):,} Page đã có trong danh sách' if skip_existing else ''}"
            ),
            "info",
        )

        def _switch_feed(tag: str, why: str) -> Optional[bool]:
            """
            Feed hashtag không ra Page mới (feed cạn / quá idle): đổi chỗ lấy bài thay vì dừng hay mở lại feed cũ.
            1) Còn tài khoản rảnh chưa dùng cho hashtag này → ĐỔI TÀI KHOẢN (FB trả kết quả khác cho mỗi acc)
            2) Hết acc → đổi nguồn feed trên acc hiện tại (Bài viết mới nhất → trang hashtag)
            True = đã đổi, quét tiếp · False = hết cách → nơi gọi dừng · None = mất Chrome (đã đặt stop_reason).
            """
            nonlocal driver, target_uid, nav_channel, source_idx, source_switches, stall_rotations
            nonlocal catchup_left, no_new_streak, feed_nudges, stagnant_scroll_streak, use_container_scroll
            nonlocal paused_total, stop_reason, error_message, feed_batch_base
            switch_started = time.time()
            switched = False
            while not switched:
                if (
                    rotation.can_rotate
                    and stall_rotations < len(rotation.accounts) - 1
                    and rotation._free_candidates()
                ):
                    stall_rotations += 1
                    old_uid = rotation.uid
                    append_session_log(
                        session_id,
                        f"#{tag} trên tài khoản {old_uid} {why} — đổi sang tài khoản khác"
                        f" (mỗi tài khoản Facebook trả kết quả khác)…",
                        "info",
                    )
                    rotated = rotation.rotate(f"#{tag} {why}")
                    driver = rotation.driver
                    target_uid = rotation.uid
                    if driver is None:
                        stop_reason = "CHECKPOINT"
                        error_message = "Không mở lại được tài khoản nào sau khi đổi tài khoản"
                        return None
                    if not rotated:
                        # Acc khác bận / không mở được → thôi đổi acc cho hashtag này, thử đổi nguồn
                        stall_rotations = len(rotation.accounts)
                        continue
                    nav_channel = navigate_hashtag_via_search_box(driver, tag, session_id, reset_home=True)
                    append_session_log(
                        session_id,
                        f"Tiếp tục quét #{tag} bằng tài khoản {target_uid} (đã tìm được {len(page_kho)} Page mới).",
                        "info",
                    )
                    source_idx = 0  # acc mới: các nguồn feed được thử lại khi feed của acc này cạn
                    catchup_left = MAX_CATCHUP_SEC
                    switched = True
                elif source_idx < len(HASHTAG_ALT_SOURCES):
                    source = HASHTAG_ALT_SOURCES[source_idx]
                    source_idx += 1
                    append_session_log(
                        session_id,
                        f"#{tag} {why} — chuyển sang nguồn \"{HASHTAG_SOURCE_LABELS[source]}\" để lấy bài mới…",
                        "info",
                    )
                    try:
                        nav_channel = open_hashtag_feed_source(driver, tag, source, session_id)
                    except Exception as exc:
                        logger.debug(f"[Scanner] #{session_id} Không mở được nguồn {source}: {exc}")
                        continue
                    source_switches += 1
                    catchup_left = SOURCE_SWITCH_CATCHUP_SEC
                    switched = True
                else:
                    break
            if switched:
                feed_batch_base = batch_no - catchup_batches
                acc_seen_posts.clear()
                seen_batch_signatures.clear()
                no_new_streak = 0
                feed_nudges = 0
                stagnant_scroll_streak = 0
                use_container_scroll = False
            # Thời gian đổi acc / đổi nguồn không tính là chạy quá lâu
            paused_total += time.time() - switch_started
            return switched

        # 4. Quét từng hashtag (không acc nào đăng nhập được → bỏ qua)
        for current_tag in (clean_tags if driver is not None else []):
            if stop_event.is_set():
                stop_reason = "USER_STOPPED"
                break

            elapsed = int(time.time() - start_time - paused_total)
            if elapsed >= MAX_DURATION_SEC:
                stop_reason = "TIMEOUT"
                break

            if time.time() - last_qualified_at >= idle_timeout_s:
                stop_reason = "NO_NEW_RESULTS"
                append_session_log(
                    session_id,
                    f"Quá {idle_timeout_s:.0f} giây không tìm thêm được Page mới phù hợp — dừng phiên.",
                    "warn",
                )
                break

            logger.info(f"[{target_uid}] Bắt đầu quét hashtag #{current_tag} qua ô Search")
            nav_channel = navigate_hashtag_via_search_box(
                driver,
                current_tag,
                session_id,
                reset_home=True,
            )
            logger.debug(f"[Scanner] #{session_id} #{current_tag} nav_channel={nav_channel}")
            append_session_log(
                session_id,
                f"Đang tìm Page từ bài viết chứa #{current_tag}…",
                "info",
            )

            tag_posts_count = 0
            no_new_streak = 0
            stagnant_scroll_streak = 0
            use_container_scroll = False
            batch_started: Optional[float] = None
            batch_is_catchup = False
            batch_paused_s = 0.0  # giây tạm dừng giữa batch (đã cộng vào paused_total)
            batch_stalled = False  # batch không có bài mới nào (feed đứng)
            feed_nudges = 0
            total_nudges = 0
            source_idx = 0  # nguồn feed thay thế kế tiếp (HASHTAG_ALT_SOURCES) trên acc hiện tại
            source_switches = 0
            stall_rotations = 0  # số lần đổi acc vì feed cạn (hashtag này)
            resume_pending = False
            resume_grace = 0
            hb_posts = 0  # bài mới đã lướt từ lần báo gần nhất

            while True:
                if batch_is_catchup and batch_started is not None:
                    spent = max(0.0, time.time() - batch_started - batch_paused_s)
                    catchup_left -= spent
                    catchup_batches += 1
                    paused_total += spent
                    last_qualified_at += spent
                elif batch_stalled and batch_started is not None:
                    # Lượt feed đứng (không có bài mới để xét): không tính vào idle "không ra Page mới".
                    # Feed đứng đã có luật dừng riêng (NO_NEW_LIMIT → cuộn lại → mở lại trang), có giới hạn.
                    last_qualified_at += max(0.0, time.time() - batch_started - batch_paused_s)
                batch_is_catchup = False
                batch_stalled = False
                batch_paused_s = 0.0
                stopped_in_pause, paused_s = _wait_if_paused_timed(session_id, stop_event)
                if paused_s:
                    # Thời gian tạm dừng không tính là idle / chạy quá lâu
                    paused_total += paused_s
                    last_qualified_at += paused_s
                    resume_pending = True
                if stopped_in_pause:
                    stop_reason = "USER_STOPPED"
                    break
                if resume_pending and not stop_event.is_set():
                    # Vừa tiếp tục: feed có thể đã "ngủ" → đánh thức lazy-load, không tính vài lượt đầu là hết bài
                    resume_pending = False
                    resume_grace = RESUME_GRACE_BATCHES
                    no_new_streak = 0
                    seen_batch_signatures.clear()
                    _nudge_feed(driver, use_container_scroll, stop_event)
                batch_started = time.time()
                batch_no += 1
                if stop_event.is_set():
                    stop_reason = "USER_STOPPED"
                    break

                # Im lặng lâu (toàn tác giả đã xét / Page đã có) → báo đang chạy, tránh tưởng phiên bị treo
                if time.time() - _LAST_LOG_AT.get(session_id, time.time()) >= HEARTBEAT_SEC:
                    src_label = (
                        "feed tìm kiếm"
                        if source_idx == 0
                        else HASHTAG_SOURCE_LABELS[HASHTAG_ALT_SOURCES[source_idx - 1]]
                    )
                    left = max(0, int(idle_timeout_s - (time.time() - last_qualified_at)))
                    append_session_log(
                        session_id,
                        (
                            f"Vẫn đang lướt #{current_tag} (\"{src_label}\", tài khoản {target_uid}):"
                            f" thêm {hb_posts} bài nhưng tác giả đều đã xét (Page đã có / trang cá nhân)"
                            f" — chưa có Page mới"
                            + (f", còn ~{left} giây trước khi đổi tài khoản / nguồn feed." if left else ".")
                        ),
                        "info",
                    )
                    hb_posts = 0

                # Idle: chỉ tính theo Page mới đạt lọc đã lưu → đổi tài khoản / nguồn feed trước, hết cách mới dừng
                if time.time() - last_qualified_at >= idle_timeout_s:
                    switched = _switch_feed(current_tag, f"quá {idle_timeout_s:.0f} giây không ra Page mới")
                    if switched is None:
                        break
                    if switched and not stop_event.is_set():
                        last_qualified_at = time.time()
                        continue
                    stop_reason = "USER_STOPPED" if stop_event.is_set() else "NO_NEW_RESULTS"
                    append_session_log(
                        session_id,
                        (
                            f"Quá {idle_timeout_s:.0f} giây không tìm thêm được Page mới phù hợp"
                            f" (đã đổi tài khoản {min(stall_rotations, len(rotation.accounts) - 1)} lần,"
                            f" đổi nguồn feed {source_switches} lần) — dừng phiên."
                        ),
                        "warn",
                    )
                    break

                elapsed = int(time.time() - start_time - paused_total)
                if elapsed >= MAX_DURATION_SEC:
                    stop_reason = "TIMEOUT"
                    break

                if target_pages is not None and len(page_kho) >= target_pages:
                    stop_reason = "TARGET_REACHED"
                    break

                # Giới hạn an toàn chống chạy vô hạn (không phải điểm dừng thông thường)
                if tag_posts_count >= max_posts:
                    safety_hit_tags.append(current_tag)
                    append_session_log(
                        session_id,
                        (
                            f"Đã duyệt tới giới hạn an toàn {max_posts} bài cho #{current_tag}"
                            f" (tìm được {len(page_kho)} Page)."
                        ),
                        "warn",
                    )
                    break

                curr_url = driver.current_url.lower()
                if "/checkpoint" in curr_url or not rotation.session_ok():
                    # Mất cookie (màn "Tiếp tục với …" / trang login): đăng nhập lại như Module 3 rồi mở lại hashtag;
                    # đăng nhập lại không được / checkpoint → đổi acc khác, hết acc thì dừng
                    relogin_started = time.time()
                    recovered = "/checkpoint" not in curr_url and rotation.ensure_session()
                    if not recovered and rotation.can_rotate and rotation.rotate(
                        "mất đăng nhập / checkpoint", mark_dead=True
                    ):
                        recovered = True
                    if not recovered or rotation.driver is None:
                        stop_reason = "CHECKPOINT"
                        error_message = (
                            "Tài khoản mất đăng nhập và đăng nhập lại không thành công"
                            " (checkpoint / sai mật khẩu / 2FA) — kiểm tra ở Quản lý tài khoản"
                        )
                        append_session_log(session_id, error_message, "error")
                        break
                    driver = rotation.driver
                    target_uid = rotation.uid
                    nav_channel = navigate_hashtag_via_search_box(
                        driver,
                        current_tag,
                        session_id,
                        reset_home=True,
                    )
                    append_session_log(
                        session_id,
                        f"Quét tiếp #{current_tag} bằng tài khoản {target_uid} (lướt qua bài đã quét).",
                        "info",
                    )
                    # Feed mới mở lại từ đầu → lướt nhanh qua bài cũ như khi đổi acc
                    acc_seen_posts.clear()
                    seen_batch_signatures.clear()
                    catchup_left = MAX_CATCHUP_SEC
                    no_new_streak = 0
                    stagnant_scroll_streak = 0
                    use_container_scroll = False
                    relogin_spent = time.time() - relogin_started
                    paused_total += relogin_spent
                    last_qualified_at += relogin_spent
                    batch_started = time.time()

                posts = extract_hashtag_posts_from_driver(driver, current_tag)
                # Feed search/hashtag đã lọc theo query — text DOM thường cắt "Xem thêm"
                # nên thiếu #tag dù FB đã match. Cho phép verify khi đang đúng kênh search.
                if nav_channel in ("search_box", "search_posts", "hashtag_url"):
                    for _p in posts:
                        if not _p.get("exact_match") and _p.get("author_url"):
                            _p["exact_match"] = True
                            _p["match_reason"] = "search_feed_context"

                new_posts = [p for p in posts if p.get("post_url") and p["post_url"] not in posts_kho]
                new_posts_count = len(new_posts)
                hb_posts += new_posts_count
                batch_stalled = new_posts_count == 0

                post_keys = [p["post_url"] for p in posts if p.get("post_url")]
                signature = frozenset(post_keys)
                # CYCLE chỉ khi lặp chữ ký VÀ đã hết bài mới liên tiếp đủ NO_NEW_LIMIT
                # (trước đây dừng ngay batch 2 → không kịp mở tab verify)
                seen_before = bool(signature and signature in seen_batch_signatures)
                if signature:
                    seen_batch_signatures.add(signature)

                # Vừa đổi acc: bài cũ của phiên nhưng mới với acc này = feed vẫn đang chạy, chưa phải hết bài
                fresh_on_acc = any(k not in acc_seen_posts for k in post_keys)
                acc_seen_posts.update(post_keys)
                catching_up = catchup_left > 0 and fresh_on_acc

                if new_posts_count == 0 and catching_up:
                    no_new_streak = 0
                elif new_posts_count == 0 and resume_grace > 0:
                    # Lượt cuộn ngay sau khi tiếp tục — chưa tính là hết bài
                    resume_grace -= 1
                elif new_posts_count == 0:
                    no_new_streak += 1
                    if no_new_streak >= NO_NEW_LIMIT and feed_nudges < MAX_FEED_NUDGES:
                        # Feed đứng ≠ hết bài: cuộn lên rồi xuống lại để FB tải tiếp, cho thêm vài lượt
                        feed_nudges += 1
                        total_nudges += 1
                        append_session_log(
                            session_id,
                            (
                                f"Feed #{current_tag} chưa tải thêm bài — đang cuộn lại để tải tiếp"
                                f" (lần {feed_nudges}/{MAX_FEED_NUDGES})…"
                            ),
                            "info",
                        )
                        _nudge_feed(driver, use_container_scroll, stop_event)
                        no_new_streak = NO_NEW_LIMIT - 2
                        if stop_event.is_set():
                            stop_reason = "USER_STOPPED"
                            break
                        continue
                    if no_new_streak >= NO_NEW_LIMIT:
                        # Feed đã cạn: KHÔNG mở lại feed cũ (FB trả lại đúng bài cũ) → đổi tài khoản / đổi nguồn feed
                        switched = _switch_feed(current_tag, "đã cạn bài")
                        if switched is None:
                            break
                        if switched:
                            if stop_event.is_set():
                                stop_reason = "USER_STOPPED"
                                break
                            continue
                    if no_new_streak >= NO_NEW_LIMIT:
                        stop_reason = "CYCLE_DETECTED" if seen_before else "NO_NEW_RESULTS"
                        logger.debug(
                            f"[Scanner] #{session_id} #{current_tag}: {stop_reason} sau {NO_NEW_LIMIT} batch (extract={len(posts)})"
                        )
                        retry_parts = [
                            f"cuộn lại {total_nudges} lần" if total_nudges else "",
                            f"đổi nguồn feed {source_switches} lần" if source_switches else "",
                            f"đổi tài khoản {stall_rotations} lần" if 0 < stall_rotations < len(rotation.accounts) else "",
                        ]
                        retry_note = ", ".join(p for p in retry_parts if p)
                        retry_note = f" (đã {retry_note})" if retry_note else ""
                        if stop_reason == "CYCLE_DETECTED":
                            stop_msg = (
                                f"Facebook lặp lại các bài viết #{current_tag} đã quét (trùng kết quả)"
                                f" sau {NO_NEW_LIMIT} lần cuộn{retry_note} — kết thúc tìm kiếm."
                            )
                        else:
                            stop_msg = (
                                f"Không còn bài viết mới cho #{current_tag}"
                                f" sau {NO_NEW_LIMIT} lần cuộn{retry_note} — kết thúc tìm kiếm."
                            )
                        append_session_log(session_id, stop_msg, "info")
                        break
                else:
                    no_new_streak = 0
                    feed_nudges = 0

                batch_verified_pages: List[Dict[str, Any]] = []
                batch_skip_nomatch = 0

                logger.debug(
                    f"[Scanner] #{session_id} #{current_tag} batch#{batch_no}: extract={len(posts)}"
                    f" · mới={new_posts_count}"
                    f" · match={sum(1 for x in new_posts if x.get('exact_match'))}"
                )

                # Dedupe verify trong cùng batch (kể cả soft-fail)
                batch_verify_attempted: Set[str] = set()
                batch_known_skips = 0
                rotate_due = False

                for p in new_posts:
                    # Điểm an toàn giữa 2 tác giả (tab kiểm tra đã đóng, page đã xác minh còn trong batch):
                    # bấm Tạm dừng là treo ngay tại đây, không phải chờ hết cả batch
                    if batch_verified_pages and is_pause_requested(session_id):
                        # Lưu page đã xác minh của batch trước khi treo (checkpoint) — upsert, cuối batch lưu lại vô hại
                        save_batch_pages(
                            session_id,
                            owner_key,
                            batch_no,
                            list({pg["page_key"]: pg for pg in batch_verified_pages}.values()),
                            target_uid,
                            "HASHTAG",
                        )
                    stopped_in_pause, paused_s = _wait_if_paused_timed(session_id, stop_event)
                    if paused_s:
                        paused_total += paused_s
                        last_qualified_at += paused_s
                        batch_paused_s += paused_s
                        resume_pending = True
                    if stopped_in_pause or stop_event.is_set():
                        stop_reason = "USER_STOPPED"
                        break
                    try:
                        if not driver or not getattr(driver, "session_id", None):
                            stop_reason = "USER_STOPPED" if stop_event.is_set() else "DRIVER_CLOSED"
                            break
                    except Exception:
                        stop_reason = "USER_STOPPED" if stop_event.is_set() else "DRIVER_CLOSED"
                        break

                    # Idle giữa các tác giả trong batch — không chờ hết batch; đầu vòng sau sẽ đổi acc / nguồn feed
                    if time.time() - last_qualified_at >= idle_timeout_s:
                        break

                    if target_pages is not None and len(page_kho) >= target_pages:
                        stop_reason = "TARGET_REACHED"
                        break

                    posts_kho.add(p["post_url"])
                    total_posts_scanned += 1
                    tag_posts_count += 1

                    if not p.get("exact_match"):
                        batch_skip_nomatch += 1
                        continue
                    total_posts_matched += 1

                    # Chỉ loại ngay khi Join/Group; còn lại đưa tab xác minh
                    action_kind, _action_reason = classify_header_action(p.get("header_action") or "")
                    if action_kind == "GROUP":
                        continue

                    total_authors_seen += 1
                    author_url = p.get("author_url") or ""
                    author_name = p.get("author_name") or ""
                    cleaned_author = clean_page_url(author_url) or author_url

                    # Chặn trước khi mở tab: media / l.php / ngoài FB / tên là URL
                    if author_name_looks_like_url(author_name):
                        logger.debug(
                            f"[Scanner] #{session_id} skipped_non_author urlish_name: {author_name} raw={author_url!r}"
                        )
                        continue
                    ok_author, _aq, skip_reason = is_valid_author_candidate_url(author_url)
                    if not ok_author:
                        logger.debug(
                            f"[Scanner] #{session_id} skipped_non_author {skip_reason}: {author_name} raw={author_url!r}"
                        )
                        continue

                    cand_key = normalize_page_candidate_key(author_name, cleaned_author)

                    if cand_key in candidates:
                        cand = candidates[cand_key]
                        cand["hashtag_post_count"] = int(cand.get("hashtag_post_count") or 0) + 1
                        cand.setdefault("matched_hashtags", set()).add(current_tag)
                        ev = cand.setdefault("evidence_posts", [])
                        if p["post_url"] and p["post_url"] not in ev and len(ev) < 3:
                            ev.append(p["post_url"])
                        if cand.get("verified_page_key") and cand["verified_page_key"] in page_kho:
                            entry = page_kho[cand["verified_page_key"]]
                            entry["matched_hashtags"].add(current_tag)
                            entry["hashtag_post_count"] = cand["hashtag_post_count"]
                            if p["post_url"] and p["post_url"] not in entry["evidence_posts"] and len(entry["evidence_posts"]) < 3:
                                entry["evidence_posts"].append(p["post_url"])
                            score, status, reasons = calculate_page_relevance_score(
                                hashtag_post_count=entry["hashtag_post_count"],
                                matched_hashtags=list(entry["matched_hashtags"]),
                                page_name=entry["page_name"],
                                category=entry.get("category") or "",
                                context_keywords=context_kws,
                                min_posts=min_posts,
                                latest_post_at=entry.get("latest_post_at") or "",
                            )
                            entry["relevance_score"] = score
                            entry["relevance_status"] = status
                            entry["relevance_reasons"] = reasons
                            batch_verified_pages.append(entry)
                        continue

                    if cleaned_author in rejected_author_urls:
                        continue

                    # Page đã có trong Danh sách page → bỏ ngay, không mở tab, không tính vào mục tiêu
                    if known_page_keys and _author_keys(author_url, cleaned_author) & known_page_keys:
                        rejected_author_urls.add(cleaned_author)
                        if cleaned_author not in skipped_existing_authors:
                            skipped_existing_authors.add(cleaned_author)
                            skipped_existing += 1
                            batch_known_skips += 1
                            append_session_log(
                                session_id,
                                f"Bỏ qua \"{author_name or cleaned_author}\": đã có trong danh sách page.",
                                "info",
                            )
                        continue

                    # Dedupe trong batch: đã thử (kể cả soft-fail) → không verify lại
                    if cleaned_author in batch_verify_attempted:
                        logger.debug(f"[Scanner] #{session_id} Verify skipped (batch attempted): {author_name}")
                        continue

                    # Cache hit — chỉ PAGE / PROFILE cứng (không cache soft-fail)
                    cached = _cache_lookup(author_verify_cache, author_url) or _cache_lookup(
                        author_verify_cache, cleaned_author
                    )
                    if cached is None:
                        # Đã kiểm tra ở phiên trước (bộ nhớ giữa các phiên / kho Page) → không mở tab lại
                        cached = _verify_cache.load(author_url, owner_key) or _verify_cache.load(
                            cleaned_author, owner_key
                        )
                        if cached is not None:
                            persisted_hits += 1
                            _cache_store(author_verify_cache, author_url, cached)
                    if cached is not None:
                        logger.debug(
                            f"[Scanner] #{session_id} Verify cache hit: {author_name} key={author_verify_cache_key(author_url) or cleaned_author!r}"
                        )
                        verified = dict(cached)
                        verified["_cache_hit"] = True
                        batch_verify_attempted.add(cleaned_author)
                    else:
                        candidates[cand_key] = {
                            "candidate_key": cand_key,
                            "author_name": author_name,
                            "author_url": cleaned_author,
                            "matched_hashtags": {current_tag},
                            "hashtag_post_count": 1,
                            "evidence_posts": [p["post_url"]] if p.get("post_url") else [],
                            "header_action": p.get("header_action"),
                            "verified_page_key": None,
                            "verify_status": "PENDING",
                        }

                        logger.debug(
                            f"[Scanner] #{session_id} Verify mở tab: {author_name} · raw={author_url!r} · cleaned={cleaned_author!r}"
                        )

                        batch_verify_attempted.add(cleaned_author)
                        # Chỉ retry khi tab_switch_failed — không retry no_author_h1/UNKNOWN
                        verified = verify_and_extract_page_in_new_tab(
                            driver,
                            cleaned_author,
                            author_name=author_name,
                            author_cache=author_verify_cache,
                            deadline_sec=VERIFY_AUTHOR_DEADLINE_SEC,
                            stop_event=stop_event,
                            min_followers=min_followers,
                        )
                        if (
                            verified
                            and verified.get("_soft_fail")
                            and verified.get("reason") == "tab_switch_failed"
                            and not stop_event.is_set()
                        ):
                            logger.debug(f"[Scanner] #{session_id} Retry verify (tab_switch_failed): {author_name}")
                            verified = verify_and_extract_page_in_new_tab(
                                driver,
                                cleaned_author,
                                author_name=author_name,
                                author_cache=author_verify_cache,
                                deadline_sec=VERIFY_AUTHOR_DEADLINE_SEC,
                                stop_event=stop_event,
                                min_followers=min_followers,
                            )
                        # Nhớ kết quả dứt khoát (Page / trang cá nhân) cho các phiên sau
                        if not stop_event.is_set():
                            _verify_cache.store(cleaned_author, verified)

                    if stop_event.is_set():
                        stop_reason = "USER_STOPPED"
                        break

                    if cand_key not in candidates:
                        candidates[cand_key] = {
                            "candidate_key": cand_key,
                            "author_name": author_name,
                            "author_url": cleaned_author,
                            "matched_hashtags": {current_tag},
                            "hashtag_post_count": 1,
                            "evidence_posts": [p["post_url"]] if p.get("post_url") else [],
                            "header_action": p.get("header_action"),
                            "verified_page_key": None,
                            "verify_status": "PENDING",
                        }

                    if verified and verified.get("_verify_rejected"):
                        rejected_author_urls.add(cleaned_author)
                        candidates[cand_key]["verify_status"] = "REJECTED"
                        fdbg = verified.get("friend_button_debug") or {}
                        logger.debug(
                            f"[Scanner] #{session_id} PROFILE reject: {author_name}"
                            f" reason={verified.get('reason')!r} friend_zone={fdbg.get('zone')!r}"
                        )
                        append_session_log(
                            session_id,
                            f"Bỏ qua \"{author_name or cleaned_author}\": là trang cá nhân, không phải Fanpage."
                            f"{_reuse_note(verified)}",
                            "info",
                        )
                        continue

                    if not verified or verified.get("_soft_fail") or not verified.get("page_key"):
                        candidates[cand_key]["verify_status"] = "PENDING"
                        soft = verified or {}
                        soft_reason = str(soft.get("reason") or "empty")
                        logger.debug(
                            f"[Scanner] #{session_id} Soft-fail {soft_reason}: {author_name}"
                            f" detail={soft.get('detail') or soft.get('classify_reason')!r}"
                            f" header_valid={soft.get('header_valid')!r} current_url={soft.get('current_url')!r}"
                        )
                        reason_vi = {
                            "tab_closed_by_user_or_error": "tab kiểm tra bị đóng giữa chừng",
                            "tab_switch_failed": "không mở được tab mới để kiểm tra",
                            "timeout": "tải trang quá chậm (hết thời gian chờ)",
                            "load": "không đọc được đủ thông tin đầu trang",
                            "wrong_url": "liên kết không phải trang Fanpage",
                        }.get(soft_reason, "không tải được nội dung trang")
                        append_session_log(
                            session_id,
                            f"Không đọc được \"{author_name or cleaned_author}\": {reason_vi}.",
                            "warn",
                        )
                        candidates.pop(cand_key, None)
                        # Tab verify đóng: chỉ dừng phiên nếu tab feed cũng mất
                        if soft.get("reason") == "tab_closed_by_user_or_error":
                            feed_gone = bool(soft.get("_feed_gone"))
                            if not feed_gone:
                                try:
                                    feed_gone = not _feed_tab_still_alive(
                                        driver, driver.current_window_handle
                                    )
                                except Exception:
                                    feed_gone = True
                            if feed_gone:
                                stop_reason = "USER_STOPPED"
                                error_message = "Trình duyệt đã bị đóng trong lúc quét"
                                append_session_log(
                                    session_id,
                                    "Cửa sổ trình duyệt đã đóng — dừng phiên quét.",
                                    "warn",
                                )
                                break
                            logger.debug(f"[Scanner] #{session_id} Tab verify đóng — tiếp tục tác giả tiếp theo")
                        continue

                    reason = verified.get("classify_reason") or ""
                    logger.debug(
                        f"[Scanner] #{session_id} Classified PAGE: {verified.get('page_name') or author_name}"
                        f" reason={reason!r} key={verified.get('page_key')}"
                    )

                    fl_count = verified.get("follower_count")
                    if fl_count is None or int(fl_count) <= min_followers:
                        total_pages_excluded_filter += 1
                        candidates[cand_key]["verify_status"] = "EXCLUDED_FOLLOWERS"
                        fl_desc = f"{int(fl_count):,} người theo dõi" if fl_count is not None else "chưa rõ lượt theo dõi"
                        append_session_log(
                            session_id,
                            f"Bỏ qua \"{verified.get('page_name') or author_name}\": {fl_desc} (dưới mức tối thiểu {min_followers:,})."
                            f"{_reuse_note(verified)}",
                            "info",
                        )
                        # Đã xác minh nhưng không đạt lọc — không mở lại cùng URL trong phiên
                        rejected_author_urls.add(cleaned_author)
                        continue

                    page_key = verified["page_key"]
                    if known_page_keys and page_key in known_page_keys and page_key not in page_kho:
                        # Link tác giả khác dạng khoá đã lưu (vd /ten-page ↔ id) — chỉ biết sau khi mở tab
                        rejected_author_urls.add(cleaned_author)
                        known_page_keys.update(_author_keys(author_url, cleaned_author))
                        candidates.pop(cand_key, None)
                        if cleaned_author not in skipped_existing_authors:
                            skipped_existing_authors.add(cleaned_author)
                            skipped_existing += 1
                            append_session_log(
                                session_id,
                                f"Bỏ qua \"{verified.get('page_name') or author_name}\": đã có trong danh sách page.",
                                "info",
                            )
                        continue
                    candidates[cand_key]["verified_page_key"] = page_key
                    candidates[cand_key]["verify_status"] = "VERIFIED"

                    is_new_qualified = page_key not in page_kho
                    if is_new_qualified:
                        page_kho[page_key] = {
                            **verified,
                            "matched_hashtags": set(candidates[cand_key]["matched_hashtags"]),
                            "hashtag_post_count": candidates[cand_key]["hashtag_post_count"],
                            "evidence_posts": list(candidates[cand_key]["evidence_posts"]),
                            "latest_post_at": "Gần đây",
                        }
                        last_qualified_at = time.time()
                    else:
                        entry = page_kho[page_key]
                        entry["matched_hashtags"].update(candidates[cand_key]["matched_hashtags"])
                        entry["hashtag_post_count"] = max(
                            int(entry.get("hashtag_post_count") or 0),
                            candidates[cand_key]["hashtag_post_count"],
                        )
                        for evu in candidates[cand_key]["evidence_posts"]:
                            if evu not in entry["evidence_posts"] and len(entry["evidence_posts"]) < 3:
                                entry["evidence_posts"].append(evu)
                        if verified.get("follower_count") is not None:
                            entry["follower_count"] = verified["follower_count"]
                            entry["follower_text"] = verified.get("follower_text")
                        if verified.get("category"):
                            entry["category"] = verified["category"]
                        if verified.get("avatar_url"):
                            entry["avatar_url"] = verified["avatar_url"]
                        for fld in ("phone", "email", "website", "address", "description"):
                            if verified.get(fld):
                                entry[fld] = verified[fld]
                        if verified.get("detail_status") == "SCANNED":
                            entry["detail_status"] = "SCANNED"
                            entry["detail_scanned_at"] = verified.get("detail_scanned_at")

                    entry = page_kho[page_key]
                    score, status, reasons = calculate_page_relevance_score(
                        hashtag_post_count=entry["hashtag_post_count"],
                        matched_hashtags=list(entry["matched_hashtags"]),
                        page_name=entry["page_name"],
                        category=entry.get("category") or "",
                        context_keywords=context_kws,
                        min_posts=min_posts,
                        latest_post_at=entry.get("latest_post_at") or "",
                    )
                    entry["relevance_score"] = score
                    entry["relevance_status"] = status
                    entry["relevance_reasons"] = reasons
                    batch_verified_pages.append(entry)
                    fl_ok = entry.get("follower_text") or (
                        f"{int(entry['follower_count']):,} người theo dõi" if entry.get("follower_count") else "chưa rõ lượt theo dõi"
                    )
                    append_session_log(
                        session_id,
                        f"Đã lưu Page \"{entry.get('page_name')}\" · {fl_ok}.{_reuse_note(verified)}",
                        "success",
                    )
                    if is_new_qualified:
                        rotation.count += 1
                        if can_rotate and rotation.count >= rotate_every:
                            rotate_due = True
                            break

                # Lưu trước khi xét dừng: đủ mục tiêu / bấm dừng giữa batch không được mất page đã xác minh
                if batch_verified_pages:
                    uniq = {pg["page_key"]: pg for pg in batch_verified_pages}
                    save_batch_pages(
                        session_id,
                        owner_key,
                        batch_no,
                        list(uniq.values()),
                        target_uid,
                        "HASHTAG",
                    )

                batch_is_catchup = catching_up and not batch_verify_attempted
                # Batch chỉ gặp Page đã có (không mở tab nào): lướt qua nhanh, không tính vào idle "không có Page mới"
                if batch_known_skips and not batch_verify_attempted and not batch_is_catchup:
                    batch_stalled = True

                if stop_reason in ("TARGET_REACHED", "USER_STOPPED", "DRIVER_CLOSED") or stop_event.is_set():
                    if stop_event.is_set() or stop_reason == "DRIVER_CLOSED":
                        stop_reason = "USER_STOPPED"
                    break

                pending_verify_count = sum(
                    1 for c in candidates.values() if c.get("verify_status") == "PENDING"
                )
                rel_count = sum(1 for pg in page_kho.values() if pg.get("relevance_status") == "RELEVANT")
                rev_count = sum(1 for pg in page_kho.values() if pg.get("relevance_status") == "REVIEW")
                exc_count = total_pages_excluded_filter + sum(
                    1 for pg in page_kho.values() if pg.get("relevance_status") == "EXCLUDED"
                )

                try:
                    db.execute(
                        """
                        UPDATE page_scan_sessions
                        SET total_seen = %s, total_unique = %s, total_duplicates = 0,
                            total_sponsored = 0, batches_count = %s, duration_seconds = %s,
                            total_posts_scanned = %s, total_posts_matched = %s,
                            total_authors_seen = %s, total_pages_relevant = %s,
                            total_pages_review = %s, total_pages_excluded = %s,
                            total_skipped_existing = %s
                        WHERE id = %s
                        """,
                        (
                            total_posts_scanned,
                            len(page_kho),
                            batch_no,
                            int(time.time() - start_time),
                            total_posts_scanned,
                            total_posts_matched,
                            total_authors_seen,
                            rel_count,
                            rev_count,
                            exc_count,
                            skipped_existing,
                            session_id,
                        ),
                    )
                except Exception:
                    pass

                if target_pages is not None and len(page_kho) >= target_pages:
                    stop_reason = "TARGET_REACHED"
                    break

                if batch_no - catchup_batches - feed_batch_base >= MAX_SCROLL_BATCHES:
                    # Feed này đã cuộn rất sâu → thử tài khoản / nguồn khác trước khi dừng
                    switched = _switch_feed(current_tag, f"đã cuộn {MAX_SCROLL_BATCHES} lượt")
                    if switched is None:
                        break
                    if switched and not stop_event.is_set():
                        continue
                    stop_reason = "MAX_SCROLLS"
                    append_session_log(
                        session_id,
                        f"Đã cuộn tối đa {MAX_SCROLL_BATCHES} lượt trên mọi tài khoản / nguồn feed của #{current_tag} — dừng.",
                        "warn",
                    )
                    break

                # Đủ page trên acc hiện tại mà phiên còn thiếu mục tiêu → đổi acc, quét tiếp hashtag này
                if rotate_due and not stop_event.is_set():
                    switch_started = time.time()
                    old_driver = driver
                    rotation.rotate(f"đủ {rotation.count} page / tài khoản")
                    rotation.count = 0
                    driver = rotation.driver
                    target_uid = rotation.uid
                    if stop_event.is_set():
                        stop_reason = "USER_STOPPED"
                        break
                    if driver is None:
                        stop_reason = "CHECKPOINT"
                        error_message = "Không mở được tài khoản nào sau khi đổi tài khoản"
                        break
                    if driver is not old_driver:
                        nav_channel = navigate_hashtag_via_search_box(
                            driver,
                            current_tag,
                            session_id,
                            reset_home=True,
                        )
                        logger.debug(f"[Scanner] #{session_id} #{current_tag} nav_channel={nav_channel}")
                        append_session_log(
                            session_id,
                            f"Tiếp tục quét #{current_tag} bằng tài khoản {target_uid} (đã tìm được {len(page_kho)} Page).",
                            "info",
                        )
                        acc_seen_posts.clear()
                        seen_batch_signatures.clear()
                        catchup_left = MAX_CATCHUP_SEC
                        no_new_streak = 0
                        stagnant_scroll_streak = 0
                        use_container_scroll = False
                    # Thời gian đổi acc không tính là idle / chạy quá lâu
                    switch_spent = time.time() - switch_started
                    paused_total += switch_spent
                    last_qualified_at += switch_spent
                    batch_is_catchup = False
                    continue

                keys_before, scroll_h_before = _feed_post_keys_and_height(driver, current_tag)
                try:
                    scroll_y_before = int(
                        driver.execute_script("return window.scrollY || 0;") or 0
                    )
                except Exception:
                    scroll_y_before = 0
                _scroll_results_step(driver, use_container=use_container_scroll)
                try:
                    human_sleep(1.5, 3.5, config=getattr(driver, "browser_config", None))
                except Exception:
                    time.sleep(2.0)
                _wait_feed_settle_after_scroll(driver, current_tag, keys_before, scroll_h_before)

                try:
                    scroll_y_after = int(
                        driver.execute_script("return window.scrollY || 0;") or 0
                    )
                    scroll_h_after = int(
                        driver.execute_script(
                            "return document.documentElement.scrollHeight || document.body.scrollHeight || 0;"
                        )
                        or 0
                    )
                except Exception:
                    scroll_y_after, scroll_h_after = scroll_y_before, scroll_h_before

                if scroll_y_after == scroll_y_before and scroll_h_after == scroll_h_before:
                    stagnant_scroll_streak += 1
                else:
                    stagnant_scroll_streak = 0
                if stagnant_scroll_streak >= 2 and not use_container_scroll:
                    use_container_scroll = True
                    logger.debug(f"[Scanner] #{session_id} Hashtag scroll đứng yên — chuyển cuộn container")

            if stop_reason in [
                "USER_STOPPED",
                "CHECKPOINT",
                "TIMEOUT",
                "CYCLE_DETECTED",
                "MAX_SCROLLS",
                "TARGET_REACHED",
                "NO_NEW_RESULTS",
            ]:
                break

        # Chạm giới hạn an toàn mà chưa có lý do dừng nào khác → stop_reason riêng,
        # không ghi COMPLETED khi chưa đạt target
        if safety_hit_tags and stop_reason == "COMPLETED":
            stop_reason = "SAFETY_LIMIT"

        pending_verify_count = sum(
            1 for c in candidates.values() if c.get("verify_status") == "PENDING"
        )
        if pending_verify_count:
            logger.debug(f"[Scanner] #{session_id} {pending_verify_count} ứng viên còn PENDING_VERIFY")

    except (Exception, ScanStopped) as exc:
        if stop_event.is_set() or _is_tab_closed_exc(exc):
            logger.warning(
                f"[Scanner] Cửa sổ đóng / dừng giữa phiên hashtag #{session_id}: {exc}"
            )
            stop_reason = "USER_STOPPED"
            error_message = "Cửa sổ trình duyệt đã đóng trong lúc quét"
            try:
                append_session_log(
                    session_id,
                    "Cửa sổ trình duyệt đã đóng — dừng phiên quét.",
                    "warn",
                )
            except Exception:
                pass
        else:
            logger.error(f"[Scanner] Lỗi thực thi phiên hashtag #{session_id}: {exc}", exc_info=True)
            stop_reason = "ERROR"
            error_message = str(exc)
    finally:
        with _ACTIVE_SESSIONS_LOCK:
            _ACTIVE_STOP_EVENTS.pop(session_id, None)
            _ACTIVE_PAUSE_EVENTS.pop(session_id, None)

        duration = int(time.time() - start_time)
        final_status = resolve_hashtag_final_status(stop_reason, len(page_kho), target_pages)

        # Trạng thái xoay acc thật để phiên kế tiếp trong đợt đếm tiếp đúng (UI đọc settings.rotation)
        try:
            row = db.fetch_one("SELECT settings FROM page_scan_sessions WHERE id = %s", (session_id,)) or {}
            saved_settings = json.loads(row.get("settings") or "{}")
            saved_settings["rotation"] = {"account_uid": rotation.uid, "pages_on_acc": rotation.count}
            db.execute(
                "UPDATE page_scan_sessions SET settings = %s WHERE id = %s",
                (_dumps_json(saved_settings), session_id),
            )
        except Exception as exc:
            logger.warning(f"[Scanner] Không lưu được trạng thái xoay acc phiên #{session_id}: {exc}")

        try:
            db.execute(
                "UPDATE page_scan_sessions SET total_skipped_existing = %s WHERE id = %s",
                (skipped_existing, session_id),
            )
        except Exception as exc:
            logger.warning(f"[Scanner] Không lưu được số Page đã có phiên #{session_id}: {exc}")
        if skipped_existing:
            append_session_log(
                session_id,
                f"Đã bỏ qua {skipped_existing} Page đã có trong danh sách page (không tính vào mục tiêu).",
                "info",
            )
            new_found = len(page_kho)
            if (
                (target_pages is None or new_found < target_pages)
                and skipped_existing >= 10
                and skipped_existing >= 3 * max(1, new_found)
            ):
                tags_txt = ", ".join(f"#{t}" for t in clean_tags)
                append_session_log(
                    session_id,
                    (
                        f"{tags_txt} gần như đã quét hết: trong {skipped_existing + new_found} Page gặp được"
                        f" thì {skipped_existing} Page đã có sẵn, chỉ {new_found} Page mới."
                        f" Nên thử hashtag khác / liên quan, hoặc thêm tài khoản để có feed khác."
                    ),
                    "warn",
                )
        if persisted_hits:
            append_session_log(
                session_id,
                f"Dùng lại kết quả kiểm tra của {persisted_hits} tác giả từ các phiên trước (không phải mở lại trang).",
                "info",
            )
        # Nhả trước khi ghi DB kết thúc; không có khóa thì không đóng Chrome của phiên khác
        rotation.release(stop_reason, keep_browser=keep_browser)

        finalize_scan_session(
            session_id=session_id,
            status=final_status,
            stop_reason=stop_reason,
            total_seen=total_posts_scanned,
            total_unique=len(page_kho),
            total_duplicates=0,
            total_sponsored=0,
            batches_count=batch_no,
            duration_seconds=duration,
            error_message=error_message,
        )

    # Trả về bản sao an toàn JSON: matched_hashtags đang là set trong page_kho,
    # chuyển thành list đã sắp xếp để nơi gọi (API/test) serialize không lỗi.
    result_pages: List[Dict[str, Any]] = []
    for _pg in page_kho.values():
        _pg = dict(_pg)
        if isinstance(_pg.get("matched_hashtags"), (set, frozenset)):
            _pg["matched_hashtags"] = sorted(_pg["matched_hashtags"])
        result_pages.append(_pg)

    return {
        "session_id": session_id,
        "count": len(page_kho),
        "pages": result_pages,
        "stop_reason": stop_reason,
        "status": final_status,
        "error_message": error_message,
    }


def start_hashtag_search_background(
    hashtags: List[str],
    context_keywords: Optional[List[str]] = None,
    min_posts: int = 2,
    max_posts_per_hashtag: int = 100,
    account_uid: Optional[str] = None,
    owner_key: str = "system",
    headless: bool = False,
    allow_direct_fallback: bool = True,
    campaign_id: Optional[str] = None,
    keep_browser: bool = False,
    min_followers: int = 1000,
    target_pages: Optional[int] = None,
    idle_timeout_s: float = 90.0,
    account_uids: Optional[List[str]] = None,
    rotate_every: int = 0,
    pages_on_acc_start: int = 0,
    skip_existing: bool = True,
) -> int:
    """
    Khởi động phiên tìm kiếm Fanpage theo Hashtag trong background daemon thread.
    Trả về ngay session_id để client theo dõi tiến độ realtime.
    Chữ ký mở rộng (tuỳ chọn): min_followers, target_pages, idle_timeout_s.
    """
    clean_tags = parse_hashtags_input(hashtags)
    if not clean_tags:
        raise ValueError("Vui lòng nhập ít nhất một hashtag hợp lệ")

    max_posts = _hashtag_safety_cap(max_posts_per_hashtag)
    min_posts = max(1, min(min_posts, 10))
    min_followers = max(0, int(min_followers or 0))
    idle_timeout_s = max(5.0, float(idle_timeout_s or 90.0))
    if target_pages is not None:
        target_pages = max(1, int(target_pages))

    account = get_scraping_account(account_uid, owner_key=owner_key)
    if not account:
        raise RuntimeError("Không tìm thấy tài khoản Facebook nào hợp lệ trong Module 02 để quét")

    target_uid = str(account.get("uid") or "").strip()
    tag_keyword = ", ".join(f"#{t}" for t in clean_tags)
    session_max_results = target_pages if target_pages is not None else max_posts * len(clean_tags)

    # 1. Tạo bản ghi phiên RUNNING trong DB
    session_id = create_scan_session(
        owner_key=owner_key,
        keyword=tag_keyword,
        account_uid=target_uid,
        source_type="HASHTAG",
        max_results=session_max_results,
        settings={
            "hashtags": clean_tags,
            "context_keywords": context_keywords or [],
            "min_posts": min_posts,
            "max_posts_per_hashtag": max_posts,
            "min_followers": min_followers,
            "target_pages": target_pages,
            "idle_timeout_s": idle_timeout_s,
            "headless": headless,
            "allow_direct_fallback": allow_direct_fallback,
            "keep_browser": keep_browser,
            "account_uids": account_uids or [target_uid],
            "rotate_every": rotate_every,
            "skip_existing": bool(skip_existing),
        },
        campaign_id=campaign_id,
    )

    # 2. Đăng ký stop/pause event ngay
    with _ACTIVE_SESSIONS_LOCK:
        _ACTIVE_STOP_EVENTS[session_id] = threading.Event()
        _ACTIVE_PAUSE_EVENTS[session_id] = threading.Event()

    # 2b. Khóa 1 job / 1 acc (chung với FOLLOW / POST_SCAN)
    from .browser_session import (
        AccountBusyError,
        get_active_job_for_account,
        release_account_job,
        try_acquire_account_job,
    )

    busy = get_active_job_for_account(target_uid)
    if busy:
        # Phiên vừa tạo → fail nhanh, không để RUNNING orphan
        try:
            finalize_scan_session(
                session_id,
                "FAILED",
                "ERROR",
                0,
                0,
                0,
                0,
                0,
                0,
                f"BUSY: acc đang chạy phiên #{busy.get('session_id')} ({busy.get('job_type')})",
            )
        except Exception:
            pass
        with _ACTIVE_SESSIONS_LOCK:
            _ACTIVE_STOP_EVENTS.pop(session_id, None)
            _ACTIVE_PAUSE_EVENTS.pop(session_id, None)
        raise AccountBusyError(
            target_uid, int(busy["session_id"]), str(busy.get("job_type") or "")
        )
    try:
        try_acquire_account_job(target_uid, session_id, "HASHTAG")
    except AccountBusyError as busy_err:
        try:
            finalize_scan_session(
                session_id,
                "FAILED",
                "ERROR",
                0,
                0,
                0,
                0,
                0,
                0,
                f"BUSY race — acc vừa bị chiếm bởi phiên #{busy_err.active_session_id} ({busy_err.job_type})",
            )
        except Exception:
            pass
        with _ACTIVE_SESSIONS_LOCK:
            _ACTIVE_STOP_EVENTS.pop(session_id, None)
            _ACTIVE_PAUSE_EVENTS.pop(session_id, None)
        raise

    # 3. Kích hoạt worker trong daemon thread
    def _hashtag_runner(**kwargs):
        try:
            run_hashtag_search_flow(**kwargs)
        finally:
            release_account_job(target_uid, session_id)

    worker_thread = threading.Thread(
        target=_hashtag_runner,
        kwargs={
            "hashtags": clean_tags,
            "context_keywords": context_keywords,
            "min_posts": min_posts,
            "max_posts_per_hashtag": max_posts,
            "account_uid": target_uid,
            "owner_key": owner_key,
            "headless": headless,
            "allow_direct_fallback": allow_direct_fallback,
            "campaign_id": campaign_id,
            "session_id": session_id,
            "keep_browser": keep_browser,
            "min_followers": min_followers,
            "target_pages": target_pages,
            "idle_timeout_s": idle_timeout_s,
            "account_uids": account_uids,
            "rotate_every": rotate_every,
            "pages_on_acc_start": pages_on_acc_start,
            "skip_existing": bool(skip_existing),
        },
        daemon=True,
        name=f"page_hashtag_worker_{session_id}",
    )
    worker_thread.start()

    return session_id
