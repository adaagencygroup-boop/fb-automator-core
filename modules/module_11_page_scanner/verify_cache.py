"""
Nhớ kết quả kiểm tra tác giả (Page / trang cá nhân) GIỮA CÁC PHIÊN quét hashtag.

Trước đây bộ nhớ chỉ sống trong 1 phiên → quét lại cùng hashtag / hashtag cùng chủ đề phải mở tab kiểm tra
lại toàn bộ Page cũ (~10–30s mỗi Page). Giờ:
- Page đã kiểm tra trong PAGE_TTL_DAYS ngày (kể cả Page dưới mức follower) → dùng lại, không mở tab;
  ngưỡng follower của phiên hiện tại vẫn được xét lại trên số follower đã lưu.
- Trang cá nhân đã bị loại trong PROFILE_TTL_DAYS ngày → bỏ qua luôn.
- Page đã có trong kho scanned_pages (quét trước khi có bảng này) và cập nhật trong PAGE_TTL_DAYS ngày → dùng raw_data.
Thông tin Page là dữ liệu công khai của Facebook → bảng dùng chung mọi người dùng (không theo owner).
Mọi lỗi DB đều bỏ qua (coi như chưa có trong bộ nhớ) — không làm hỏng phiên quét.
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import datetime
from typing import Any, Dict, List, Optional

from core.database.connection import db

from .page_source import author_verify_cache_key, clean_page_url, extract_page_identifier

logger = logging.getLogger(__name__)

# TẠM TẮT (đang test): False = không đọc / không ghi bộ nhớ giữa các phiên → mọi tác giả đều mở tab kiểm tra như cũ
ENABLED = False

PAGE_TTL_DAYS = 7
PROFILE_TTL_DAYS = 30

# Trường chỉ dùng để debug / thuộc về phiên cũ — không lưu, không đưa sang phiên mới
_DROP_FIELDS = (
    "header_text", "header_buttons", "friend_button_debug", "readyState", "spinner",
    "_cache_hit", "_persist_hit", "_persist_age_days",
    "matched_hashtags", "hashtag_post_count", "evidence_posts", "latest_post_at",
    "relevance_score", "relevance_status", "relevance_reasons",
)

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS page_scanner_verify_cache (
    cache_key VARCHAR(255) PRIMARY KEY,
    kind VARCHAR(20) NOT NULL,
    result TEXT NOT NULL,
    checked_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

_table_ready = False
_table_lock = threading.Lock()


def _ensure_table() -> bool:
    global _table_ready
    if _table_ready:
        return True
    with _table_lock:
        if not _table_ready:
            from config.constants import RUN_SCHEMA_MIGRATIONS
            if not RUN_SCHEMA_MIGRATIONS:
                # Bản desktop không có quyền tạo bảng; server đã tạo sẵn lúc deploy.
                _table_ready = True
                return _table_ready
            try:
                db.execute(CREATE_TABLE_SQL)
                _table_ready = True
            except Exception as exc:
                logger.debug(f"[verify_cache] tạo bảng: {exc}")
    return _table_ready


def _keys_for(author_url: str, result: Optional[Dict[str, Any]] = None) -> List[str]:
    keys: List[str] = []
    cleaned = clean_page_url(author_url) or author_url or ""
    for k in (
        author_verify_cache_key(author_url),
        extract_page_identifier(cleaned)[0] if cleaned else None,
        (result or {}).get("page_key"),
    ):
        k = str(k or "").strip()
        if k and "l.php" not in k.lower() and len(k) <= 255 and k not in keys:
            keys.append(k)
    return keys


def _kind_of(result: Optional[Dict[str, Any]]) -> Optional[str]:
    if not result or result.get("_soft_fail"):
        return None
    if result.get("_verify_rejected"):
        return "PROFILE"
    if result.get("page_key"):
        return "PAGE"
    return None


def _clean(result: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: v for k, v in result.items() if k not in _DROP_FIELDS}
    for k, v in list(out.items()):
        if isinstance(v, (set, frozenset)):
            out[k] = sorted(v)
    return out


def _mark_hit(result: Dict[str, Any], checked_at: Any) -> Dict[str, Any]:
    out = _clean(result)
    out["_cache_hit"] = True
    out["_persist_hit"] = True
    try:
        if isinstance(checked_at, datetime):
            out["_persist_age_days"] = max(0, (datetime.now() - checked_at).days)
    except Exception:
        pass
    return out


def load(author_url: str, owner_key: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Kết quả kiểm tra còn hạn của tác giả này (đã đánh dấu _persist_hit) hoặc None."""
    if not ENABLED:
        return None
    keys = _keys_for(author_url)
    if not keys:
        return None
    if _ensure_table():
        try:
            row = db.fetch_one(
                """
                SELECT kind, result, checked_at FROM page_scanner_verify_cache
                WHERE cache_key = ANY(%s)
                  AND checked_at > NOW() - (
                      CASE WHEN kind = 'PROFILE' THEN %s ELSE %s END * INTERVAL '1 day'
                  )
                ORDER BY checked_at DESC
                LIMIT 1
                """,
                (keys, PROFILE_TTL_DAYS, PAGE_TTL_DAYS),
            )
            if row and row.get("result"):
                data = json.loads(row["result"])
                if isinstance(data, dict) and _kind_of(data):
                    return _mark_hit(data, row.get("checked_at"))
        except Exception as exc:
            logger.debug(f"[verify_cache] load {author_url!r}: {exc}")

    # Page đã nằm trong kho từ các phiên trước (trước khi có bảng cache)
    if owner_key:
        try:
            row = db.fetch_one(
                """
                SELECT raw_data, updated_at FROM scanned_pages
                WHERE owner_key = %s AND page_key = ANY(%s) AND raw_data IS NOT NULL
                  AND updated_at > NOW() - (%s * INTERVAL '1 day')
                ORDER BY updated_at DESC
                LIMIT 1
                """,
                (owner_key, keys, PAGE_TTL_DAYS),
            )
            raw = (row or {}).get("raw_data")
            data = json.loads(raw) if isinstance(raw, str) else raw
            if isinstance(data, dict) and data.get("page_key") and data.get("follower_count") is not None:
                return _mark_hit(data, row.get("updated_at"))
        except Exception as exc:
            logger.debug(f"[verify_cache] load kho {author_url!r}: {exc}")
    return None


def store(author_url: str, result: Optional[Dict[str, Any]]) -> None:
    """Lưu kết quả kiểm tra dứt khoát (PAGE / PROFILE) mới đọc từ Facebook. Kết quả lấy từ bộ nhớ thì không ghi lại."""
    if not ENABLED:
        return
    kind = _kind_of(result)
    if not kind or not result or result.get("_persist_hit") or not _ensure_table():
        return
    keys = _keys_for(author_url, result)
    if not keys:
        return
    try:
        payload = json.dumps(_clean(result), ensure_ascii=False, default=str)
        for key in keys:
            db.execute(
                """
                INSERT INTO page_scanner_verify_cache (cache_key, kind, result, checked_at)
                VALUES (%s, %s, %s, NOW())
                ON CONFLICT (cache_key) DO UPDATE
                SET kind = EXCLUDED.kind, result = EXCLUDED.result, checked_at = NOW()
                """,
                (key, kind, payload),
            )
    except Exception as exc:
        logger.debug(f"[verify_cache] store {author_url!r}: {exc}")
