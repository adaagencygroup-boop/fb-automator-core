"""
=============================================================================
MODULE 11: FACEBOOK PAGE SCANNER - FASTAPI HTTP API ROUTER
=============================================================================
Cung cấp các API tìm kiếm Fanpage, phân tích danh sách link, upload file,
quản lý lịch sử phiên quét và xem kết quả Fanpage đã thu thập.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Union

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from core.database.connection import db
from modules.module_02_account_manager.api.router import scoped_owner
from modules.module_02_account_manager.context import owner_context
from ..page_source import (
    decode_page_upload,
    get_sample_template,
    normalize_post_key,
    parse_page_file_content,
)
from ..browser_session import (
    AccountBusyError,
    close_browsers_for_stopped_sessions,
    mark_stale_running_sessions,
    stop_owner_page_scanner_jobs,
)
from ..followers_scan import start_follower_scan_background
from ..page_detail_scan import start_page_detail_background
from ..posts_scan import start_post_scan_background
from ..scanner import (
    append_session_log,
    create_scan_session,
    finalize_scan_session,
    get_local_active_session_ids,
    is_pause_settled,
    request_stop_session,
    request_pause_session,
    request_resume_session,
    run_page_search_flow,
    save_batch_pages,
    start_page_search_background,
    start_hashtag_search_background,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/page-scanner",
    tags=["Module 11: Page scanner"],
    dependencies=[Depends(scoped_owner)],
)


def _attach_source_keywords(owner: str, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Gắn danh sách từ khóa/hashtag đã tìm cho từng page (sidebar/tag cột)."""
    if not rows:
        return rows
    keys = [r.get("page_key") for r in rows if r.get("page_key")]
    if not keys:
        return rows
    link_rows = db.fetch_all(
        """
        SELECT ssp.page_key, s.keyword, s.source_type
        FROM page_scan_session_pages ssp
        JOIN page_scan_sessions s ON s.id = ssp.session_id
        WHERE s.owner_key = %s
          AND ssp.page_key = ANY(%s)
          AND COALESCE(s.job_type, 'DISCOVERY') = 'DISCOVERY'
          AND s.source_type IN ('SEARCH', 'HASHTAG')
          AND s.keyword IS NOT NULL
          AND TRIM(s.keyword) <> ''
        ORDER BY s.created_at DESC NULLS LAST
        """,
        (owner, keys),
    )
    by_key: Dict[str, List[str]] = {}
    for lr in link_rows or []:
        pk = lr.get("page_key")
        kw = (lr.get("keyword") or "").strip()
        if not pk or not kw:
            continue
        bucket = by_key.setdefault(pk, [])
        if kw not in bucket:
            bucket.append(kw)
    for r in rows:
        r["source_keywords"] = by_key.get(r.get("page_key") or "", [])
    return rows


def _get_owner() -> str:
    """Lấy định danh owner từ token phiên đăng nhập."""
    current = owner_context.get()
    return current if current and str(current).strip() else "system"


def _sweep_orphan_sessions(owner: str) -> List[int]:
    """
    Phiên RUNNING/PAUSED của owner không còn engine nào chạy (vd app vừa tắt/mở lại)
    → FAILED, để UI không treo ở trạng thái "đang chạy". Bỏ qua phiên đang chạy ở tiến trình này.
    """
    try:
        return mark_stale_running_sessions(
            owner_key=owner,
            exclude_session_ids=get_local_active_session_ids(),
        )
    except Exception as exc:
        logger.debug(f"[Module 11 API] sweep orphan sessions: {exc}")
        return []


ACTIVE_JOB_TYPES = ("DISCOVERY", "DETAIL", "FOLLOW", "POST_SCAN")


def _is_orphan_candidate(session_id: int, status: Optional[str]) -> bool:
    return status in ("RUNNING", "PAUSED") and int(session_id) not in get_local_active_session_ids()


# ==================== SCHEMAS ====================


class SearchPageInput(BaseModel):
    keyword: str = Field(..., min_length=1, max_length=255, description="Từ khóa hoặc hashtag tìm kiếm")
    account_uid: Optional[str] = Field(None, description="UID tài khoản Facebook cào (tuỳ chọn)")
    max_results: int = Field(100, ge=1, le=500, description="Số lượng Fanpage mục tiêu")
    include_sponsored: bool = Field(False, description="Có lấy thẻ Được tài trợ / Sponsored hay không")
    headless: bool = Field(False, description="Chạy Chrome ẩn hay hiện (POC mặc định False để quan sát)")
    allow_direct_fallback: bool = Field(True, description="Tự động chuyển sang IP trực tiếp nếu proxy lỗi")
    campaign_id: Optional[str] = Field(None, description="Mã đợt chạy gom nhiều phiên con")
    settings: Optional[Dict[str, Any]] = Field(None, description="Cấu hình đợt (keywords, hashtags, search_mode, …)")
    keep_browser: bool = Field(
        False,
        description="Giữ Chrome page_scanner khi phiên kết thúc bình thường (job kế cùng acc)",
    )


class SearchHashtagInput(BaseModel):
    hashtags: Union[List[str], str] = Field(..., description="Một hoặc nhiều hashtag (mảng hoặc chuỗi phân cách)")
    context_keywords: Optional[List[str]] = Field(default=[], description="Từ khóa ngữ cảnh bổ trợ chấm điểm liên quan")
    min_posts: int = Field(2, ge=1, le=10, description="Điều kiện cứng: tối thiểu số bài viết / Page")
    max_posts_per_hashtag: int = Field(100, ge=10, le=300, description="Số bài viết tối đa mỗi hashtag (giới hạn an toàn)")
    account_uid: Optional[str] = Field(None, description="UID tài khoản Facebook cào (tuỳ chọn)")
    account_uids: Optional[List[str]] = Field(None, description="Danh sách UID tài khoản Facebook cào (tuỳ chọn)")
    headless: bool = Field(False, description="Chạy Chrome ẩn hay hiện")
    allow_direct_fallback: bool = Field(True, description="Tự động chuyển sang IP trực tiếp nếu proxy lỗi")
    campaign_id: Optional[str] = Field(None, description="Mã đợt chạy gom nhiều phiên con")
    keep_browser: bool = Field(
        False,
        description="Giữ Chrome page_scanner khi phiên kết thúc bình thường (job kế cùng acc)",
    )
    target_pages: Optional[int] = Field(None, ge=1, le=500, description="Số page mục tiêu đạt lọc để dừng TARGET_REACHED")
    min_followers: int = Field(1000, ge=0, description="Chỉ lưu page có follower_count > ngưỡng này")
    idle_timeout_s: float = Field(90, ge=5, le=600, description="Dừng NO_NEW_RESULTS nếu không có page mới đạt lọc")
    rotate_every: int = Field(0, ge=0, le=5000, description="Đổi acc sau N Page đạt lọc / tài khoản (0 = không)")
    pages_on_acc_start: int = Field(0, ge=0, description="Số Page acc đầu đã quét ở các phiên trước trong đợt")
    skip_existing: bool = Field(
        True, description="Bỏ qua Page đã có trong Danh sách page (không mở tab, không tính vào mục tiêu)"
    )


class ParseInput(BaseModel):
    content: str = Field(..., min_length=1, description="Chuỗi danh sách link/UID mỗi dòng 1 Page")
    filter_existing: bool = Field(False, description="Kiểm tra đối chiếu trùng với kho đã lưu")
    save_to_db: bool = Field(False, description="Lưu ngay các Page hợp lệ vào kho database")


class FollowerSessionInput(BaseModel):
    page_keys: List[str] = Field(..., min_length=1, description="Danh sách page_key cần quét followers")
    account_uid: Optional[str] = Field(None, description="UID acc cào")
    account_uids: Optional[List[str]] = Field(None, description="Nhiều acc theo thứ tự xoay vòng")
    rotate_every: int = Field(0, ge=0, le=5000, description="Đổi acc sau N Page / tài khoản (0 = không)")
    rotate_on_checkpoint: bool = Field(False, description="Gặp checkpoint → đổi acc và quét lại Page")
    keep_browser: bool = Field(False, description="Giữ Chrome sau phiên (Selenium sau)")
    target_followers: int = Field(500, ge=1, le=50000, description="Tổng followers mục tiêu")
    max_per_page: int = Field(200, ge=1, le=5000, description="Tối đa followers / Page")
    idle_timeout_s: float = Field(90, ge=5, le=600)
    skip_existing: bool = Field(True, description="Bỏ qua follower đã có trong kho")
    source_list_id: Optional[str] = Field(None, description="ID danh sách Page đã lưu (FE)")
    page_delay_s: float = Field(2.0, ge=0, le=180, description="Delay giữa các Page (khi không có min/max)")
    page_delay_min_s: Optional[float] = Field(None, ge=0, le=180, description="Giãn cách giữa 2 Page — từ (giây)")
    page_delay_max_s: Optional[float] = Field(None, ge=0, le=180, description="Giãn cách giữa 2 Page — đến (giây)")
    scroll_delay_s: float = Field(1.5, ge=0.2, le=30, description="Delay giữa các lần scroll dialog")
    headless: bool = Field(False)
    allow_direct_fallback: bool = Field(True)


class DetailPageRef(BaseModel):
    page_key: str = Field(..., min_length=1, max_length=255)
    page_url: Optional[str] = Field(None, max_length=2000)


class DetailSessionInput(BaseModel):
    pages: List[DetailPageRef] = Field(..., min_length=1, max_length=5000, description="Page đã chuẩn hoá từ /source/parse|upload")
    source_type: str = Field("PARSE", description="PARSE (nhập link) | UPLOAD (tải tệp)")
    source_label: Optional[str] = Field(None, max_length=200, description="Nhãn phiên, vd tên file")
    account_uids: Optional[List[str]] = Field(None, description="Nhiều acc theo thứ tự xoay vòng")
    rotate_every: int = Field(0, ge=0, le=5000, description="Đổi acc sau N Page / tài khoản (0 = không)")
    rotate_on_checkpoint: bool = Field(True, description="Gặp checkpoint → đổi acc và quét lại Page")
    target_pages: Optional[int] = Field(None, ge=1, le=5000, description="Dừng khi đã lưu đủ N page")
    min_followers: int = Field(0, ge=0, description="Bỏ qua page có followers nhỏ hơn ngưỡng (0 = không lọc)")
    page_delay_min_s: Optional[float] = Field(None, ge=0, le=180)
    page_delay_max_s: Optional[float] = Field(None, ge=0, le=180)
    keep_browser: bool = Field(False)
    headless: bool = Field(False)
    allow_direct_fallback: bool = Field(True)


class FollowerItem(BaseModel):
    page_key: str
    follower_key: str
    follower_name: Optional[str] = None
    profile_url: Optional[str] = None
    avatar_url: Optional[str] = None
    gender: Optional[str] = None
    location: Optional[str] = None


class FollowerImportInput(BaseModel):
    items: List[FollowerItem] = Field(..., min_length=1)
    session_id: Optional[int] = None


class PostSessionInput(BaseModel):
    page_keys: List[str] = Field(..., min_length=1)
    account_uid: Optional[str] = None
    account_uids: Optional[List[str]] = Field(None, description="Nhiều acc theo thứ tự xoay vòng")
    rotate_every: int = Field(0, ge=0, le=50000, description="Đổi acc sau N bài / nick (0 = không)")
    rotate_on_checkpoint: bool = Field(False, description="Gặp checkpoint → đổi acc và quét lại Page")
    keep_browser: bool = Field(False)
    max_posts_per_page: int = Field(50, ge=1, le=500)
    date_from: Optional[str] = Field(None, description="YYYY-MM-DD")
    date_to: Optional[str] = Field(None, description="YYYY-MM-DD")
    post_types: Optional[List[str]] = Field(default_factory=lambda: ["all"])
    idle_timeout_s: float = Field(90, ge=5, le=600)
    skip_existing: bool = Field(True)
    skip_pinned_posts: bool = Field(False)
    page_delay_s: float = Field(2.0, ge=0, le=180)
    page_delay_min_s: Optional[float] = Field(None, ge=0, le=180, description="Giãn cách giữa 2 Page — từ (giây)")
    page_delay_max_s: Optional[float] = Field(None, ge=0, le=180, description="Giãn cách giữa 2 Page — đến (giây)")
    scroll_delay_s: float = Field(1.5, ge=0.2, le=30)
    source_list_id: Optional[str] = None
    headless: bool = Field(False)
    allow_direct_fallback: bool = Field(True)


class PostItem(BaseModel):
    page_key: str
    post_key: str
    post_url: str
    content: Optional[str] = None
    post_type: Optional[str] = None
    published_at: Optional[str] = None
    published_text: Optional[str] = None
    reaction_count: int = 0
    comment_count: int = 0
    share_count: int = 0
    is_pinned: bool = False


class PostImportInput(BaseModel):
    items: List[PostItem] = Field(..., min_length=1)
    session_id: Optional[int] = None


# ==================== ENDPOINTS ====================


@router.post("/source/hashtag-search")
async def search_pages_by_hashtag(item: SearchHashtagInput):
    """
    POST /api/page-scanner/source/hashtag-search
    Khởi động phiên tìm kiếm Fanpage theo Hashtag trong background task (Section 10).
    Thu hoạch bài viết chứa hashtag -> Rút tác giả Page -> Chấm điểm liên quan (Relevance Score).
    Trả về ngay session_id để client theo dõi tiến độ realtime và có thể dừng bất cứ lúc nào.
    """
    target_account = item.account_uid or (item.account_uids[0] if getattr(item, "account_uids", None) else None)
    if not target_account:
        raise HTTPException(status_code=422, detail="Chưa chọn tài khoản")

    owner = _get_owner()
    try:
        session_id = await asyncio.to_thread(
            start_hashtag_search_background,
            hashtags=item.hashtags if isinstance(item.hashtags, list) else [item.hashtags],
            context_keywords=item.context_keywords,
            min_posts=item.min_posts,
            max_posts_per_hashtag=item.max_posts_per_hashtag,
            account_uid=target_account,
            owner_key=owner,
            headless=item.headless,
            allow_direct_fallback=item.allow_direct_fallback,
            campaign_id=item.campaign_id,
            keep_browser=item.keep_browser,
            min_followers=item.min_followers,
            target_pages=item.target_pages,
            idle_timeout_s=item.idle_timeout_s,
            account_uids=item.account_uids,
            rotate_every=item.rotate_every,
            pages_on_acc_start=item.pages_on_acc_start,
            skip_existing=item.skip_existing,
        )
        return {
            "session_id": session_id,
            "campaign_id": item.campaign_id,
            "status": "RUNNING",
            "message": f"Phiên quét hashtag #{session_id} đã được khởi động thành công",
        }
    except AccountBusyError as busy:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "BUSY",
                "message": str(busy),
                "active_session_id": busy.active_session_id,
                "job_type": busy.job_type,
                "account_uid": busy.account_uid,
            },
        )
    except ValueError as val_err:
        raise HTTPException(status_code=422, detail=str(val_err))
    except Exception as exc:
        logger.error(f"[Module 11 API] Lỗi hashtag search: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Không thể khởi động phiên quét hashtag: {exc}")


@router.post("/source/search")
async def search_pages(item: SearchPageInput):
    """
    POST /api/page-scanner/source/search
    Khởi động phiên tìm kiếm Fanpage trong background task không chặn HTTP request.
    Nếu từ khóa bắt đầu bằng # hoặc chứa hashtag, tự động chuyển hướng sang hashtag search.
    """
    if not item.account_uid:
        raise HTTPException(status_code=422, detail="Chưa chọn tài khoản")

    owner = _get_owner()
    try:
        kw = item.keyword.strip()
        if kw.startswith("#") or " " in kw and "#" in kw:
            session_id = await asyncio.to_thread(
                start_hashtag_search_background,
                hashtags=[kw],
                context_keywords=[],
                min_posts=2,
                max_posts_per_hashtag=item.max_results,
                account_uid=item.account_uid,
                owner_key=owner,
                headless=item.headless,
                allow_direct_fallback=item.allow_direct_fallback,
                campaign_id=item.campaign_id,
                keep_browser=item.keep_browser,
            )
        else:
            session_id = await asyncio.to_thread(
                start_page_search_background,
                keyword=item.keyword,
                account_uid=item.account_uid,
                max_results=item.max_results,
                include_sponsored=item.include_sponsored,
                owner_key=owner,
                headless=item.headless,
                allow_direct_fallback=item.allow_direct_fallback,
                campaign_id=item.campaign_id,
                settings=item.settings,
                keep_browser=item.keep_browser,
            )
        return {
            "session_id": session_id,
            "campaign_id": item.campaign_id,
            "status": "RUNNING",
            "message": f"Phiên quét #{session_id} đã được khởi động thành công",
        }
    except AccountBusyError as busy:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "BUSY",
                "message": str(busy),
                "active_session_id": busy.active_session_id,
                "job_type": busy.job_type,
                "account_uid": busy.account_uid,
            },
        )
    except ValueError as val_err:
        raise HTTPException(status_code=422, detail=str(val_err))
    except Exception as exc:
        logger.error(f"[Module 11 API] Lỗi search: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Không thể khởi động phiên quét: {exc}")


@router.post("/source/parse")
async def parse_pages_text(item: ParseInput):
    """
    POST /api/page-scanner/source/parse
    Dán danh sách link hoặc UID Fanpage (mỗi dòng 1 link) -> chuẩn hóa / khử trùng / thống kê.
    Tùy chọn lưu ngay vào kho CSDL.
    """
    owner = _get_owner()
    try:
        parsed = await asyncio.to_thread(
            parse_page_file_content,
            item.content,
            item.filter_existing,
            owner,
        )

        # Nếu user yêu cầu lưu vào database
        if item.save_to_db and parsed.get("pages"):
            session_id = await asyncio.to_thread(
                create_scan_session,
                owner_key=owner,
                keyword="Nhập link trực tiếp",
                account_uid=None,
                source_type="PARSE",
                max_results=len(parsed["pages"]),
            )
            new_global, existing = await asyncio.to_thread(
                save_batch_pages,
                session_id=session_id,
                owner_key=owner,
                batch_index=1,
                pages=parsed["pages"],
                account_uid=None,
                source_type="PARSE",
            )
            await asyncio.to_thread(
                finalize_scan_session,
                session_id=session_id,
                status="COMPLETED",
                stop_reason="TARGET_REACHED",
                total_seen=parsed["total_lines"],
                total_unique=parsed["valid_count"],
                total_duplicates=parsed["dedup_count"],
                total_sponsored=0,
                batches_count=1,
                duration_seconds=0,
            )
            parsed["session_id"] = session_id
            parsed["saved_new"] = new_global
            parsed["saved_existing"] = existing

        return parsed
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Lỗi đọc dữ liệu Page: {exc}")


@router.post("/details/sessions")
async def create_detail_scan_session(item: DetailSessionInput):
    """
    POST /api/page-scanner/details/sessions
    Quét thông tin chi tiết (SĐT / Email / Website / Địa chỉ / followers) cho danh sách Page
    từ Nhập link / Tải tệp. Chạy Selenium nền; poll GET /sessions/{id}, kết quả GET /pages?session_id=.
    """
    account_uids = [str(u).strip() for u in (item.account_uids or []) if str(u).strip()]
    if not account_uids:
        raise HTTPException(status_code=422, detail="Chưa chọn tài khoản")

    owner = _get_owner()
    try:
        session_id, total = await asyncio.to_thread(
            start_page_detail_background,
            pages=[p.model_dump() for p in item.pages],
            owner_key=owner,
            account_uids=item.account_uids,
            source_type=item.source_type,
            source_label=item.source_label,
            target_pages=item.target_pages,
            min_followers=item.min_followers,
            rotate_every=item.rotate_every,
            rotate_on_checkpoint=item.rotate_on_checkpoint,
            page_delay_min_s=item.page_delay_min_s,
            page_delay_max_s=item.page_delay_max_s,
            keep_browser=item.keep_browser,
            headless=item.headless,
            allow_direct_fallback=item.allow_direct_fallback,
        )
    except AccountBusyError as busy:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "BUSY",
                "message": str(busy),
                "active_session_id": busy.active_session_id,
                "job_type": busy.job_type,
                "account_uid": busy.account_uid,
            },
        )
    except ValueError as val_err:
        raise HTTPException(status_code=422, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Lỗi tạo phiên quét thông tin page: {exc}")
    return {
        "session_id": session_id,
        "job_type": "DETAIL",
        "status": "RUNNING",
        "total_pages": total,
        "message": f"Phiên quét thông tin #{session_id} đã khởi động ({total} page)",
    }


@router.post("/source/upload")
async def upload_pages_file(
    file: UploadFile = File(...),
    filter_existing: bool = Query(False),
    save_to_db: bool = Query(False),
):
    """
    POST /api/page-scanner/source/upload
    Upload tệp .txt hoặc .csv chứa danh sách Fanpage.
    Tự động nhận diện cột page_url, link, url, fanpage nếu là CSV.
    """
    owner = _get_owner()
    try:
        content_bytes = await file.read()
        # .txt / .csv (utf-8, bỏ BOM) hoặc .xlsx (sheet đầu tiên) → văn bản
        content = await asyncio.to_thread(decode_page_upload, file.filename, content_bytes)
        parsed = await asyncio.to_thread(
            parse_page_file_content,
            content,
            filter_existing,
            owner,
        )

        if save_to_db and parsed.get("pages"):
            session_id = await asyncio.to_thread(
                create_scan_session,
                owner_key=owner,
                keyword=f"Upload file: {file.filename or 'file'}",
                account_uid=None,
                source_type="UPLOAD",
                max_results=len(parsed["pages"]),
            )
            new_global, existing = await asyncio.to_thread(
                save_batch_pages,
                session_id=session_id,
                owner_key=owner,
                batch_index=1,
                pages=parsed["pages"],
                account_uid=None,
                source_type="UPLOAD",
            )
            await asyncio.to_thread(
                finalize_scan_session,
                session_id=session_id,
                status="COMPLETED",
                stop_reason="TARGET_REACHED",
                total_seen=parsed["total_lines"],
                total_unique=parsed["valid_count"],
                total_duplicates=parsed["dedup_count"],
                total_sponsored=0,
                batches_count=1,
                duration_seconds=0,
            )
            parsed["session_id"] = session_id
            parsed["saved_new"] = new_global
            parsed["saved_existing"] = existing

        return parsed
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Lỗi upload tệp Fanpage: {exc}")


@router.get("/source/template")
async def download_pages_template():
    """
    GET /api/page-scanner/source/template
    Tải file mẫu danh sách Fanpage Facebook (.txt).
    """
    return PlainTextResponse(
        get_sample_template(),
        headers={"Content-Disposition": 'attachment; filename="mau_danh_sach_fanpage_fb.txt"'},
    )


def _to_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _attach_session_targets(owner: str, rows: List[Dict[str, Any]]) -> None:
    """Thêm target_pages_count + target_name/target_page_key (page đầu tiên) từ settings.page_keys, bỏ settings."""
    for r in rows:
        try:
            settings = json.loads(r.pop("settings", None) or "{}")
        except (TypeError, ValueError):
            settings = {}
        raw = settings.get("page_keys") if isinstance(settings, dict) else None
        keys = [str(k) for k in raw if k] if isinstance(raw, list) else []
        r["target_pages_count"] = len(keys)
        r["target_page_key"] = keys[0] if keys else None
        r["target_name"] = None
    first_keys = sorted({r["target_page_key"] for r in rows if r["target_page_key"]})
    if not first_keys:
        return
    pages = db.fetch_all(
        "SELECT page_key, page_name FROM scanned_pages WHERE owner_key = %s AND page_key = ANY(%s)",
        (owner, first_keys),
    )
    names = {p["page_key"]: p["page_name"] for p in pages}
    for r in rows:
        r["target_name"] = names.get(r["target_page_key"])


@router.get("/sessions")
async def list_scan_sessions(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=500),
    status: Optional[str] = Query(None),
    keyword: Optional[str] = Query(None, description="Từ khóa, mã phiên, UID tài khoản hoặc tên page"),
    job_type: Optional[str] = Query(None, description="DISCOVERY,DETAIL | FOLLOW | POST_SCAN (phân tách bằng dấu phẩy)"),
    date_from: Optional[datetime] = Query(None, description="Bắt đầu từ (ISO, không có múi giờ = UTC)"),
    date_to: Optional[datetime] = Query(None, description="Trước thời điểm này (không bao gồm)"),
):
    """
    GET /api/page-scanner/sessions
    Lấy danh sách lịch sử các phiên quét của user đăng nhập.
    """
    owner = _get_owner()
    _sweep_orphan_sessions(owner)
    offset = (page - 1) * page_size
    params: List[Any] = [owner]
    conditions = ["owner_key = %s"]

    if status:
        conditions.append("status = %s")
        params.append(status.upper())

    if keyword:
        kw = keyword.strip()
        like = f"%{kw}%"
        conditions.append(
            """(
                keyword ILIKE %s OR account_uid ILIKE %s OR id::text = %s
                OR EXISTS (
                    SELECT 1 FROM scanned_pages sp
                    WHERE sp.owner_key = page_scan_sessions.owner_key
                      AND (sp.page_name ILIKE %s OR sp.page_key ILIKE %s)
                      AND position('"' || sp.page_key || '"' in page_scan_sessions.settings) > 0
                )
            )"""
        )
        params.extend([like, like, kw.lstrip("#"), like, like])

    job_types = [j.strip().upper() for j in (job_type or "").split(",") if j.strip()]
    if job_types:
        conditions.append("COALESCE(job_type, 'DISCOVERY') = ANY(%s)")
        params.append(job_types)

    # Cột lưu TIMESTAMP theo múi giờ của DB → ép qua timestamptz để so đúng thời điểm
    if date_from:
        conditions.append("COALESCE(started_at, created_at)::timestamptz >= %s::timestamptz")
        params.append(_to_utc(date_from))
    if date_to:
        conditions.append("COALESCE(started_at, created_at)::timestamptz < %s::timestamptz")
        params.append(_to_utc(date_to))

    where_clause = " AND ".join(conditions)

    count_row = db.fetch_one(
        f"SELECT COUNT(*) AS total FROM page_scan_sessions WHERE {where_clause}",
        tuple(params),
    )
    total = int(count_row["total"]) if count_row else 0

    params.extend([page_size, offset])
    query = f"""
    SELECT id, owner_key, COALESCE(job_type, 'DISCOVERY') AS job_type,
           keyword, account_uid, source_type, status,
           stop_reason, max_results, total_seen, total_unique, total_duplicates,
           total_sponsored, batches_count, duration_seconds, error_message, settings,
           COALESCE(total_skipped_existing, 0) AS total_skipped_existing,
           COALESCE(started_at, created_at)::timestamptz AS started_at,
           finished_at::timestamptz AS finished_at,
           created_at::timestamptz AS created_at
    FROM page_scan_sessions
    WHERE {where_clause}
    ORDER BY id DESC
    LIMIT %s OFFSET %s
    """
    rows = db.fetch_all(query, tuple(params))
    _attach_session_targets(owner, rows)

    return {
        "items": rows,
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/sessions/{session_id}")
async def get_scan_session_detail(session_id: int):
    """
    GET /api/page-scanner/sessions/{session_id}
    Xem chi tiết thông số và thống kê của 1 phiên quét cụ thể.
    """
    owner = _get_owner()
    detail_sql = "SELECT * FROM page_scan_sessions WHERE id = %s AND owner_key = %s"
    row = db.fetch_one(detail_sql, (session_id, owner))
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên quét yêu cầu")
    # UI poll phiên RUNNING mà engine đã tắt → chuyển FAILED để UI dừng chờ
    if _is_orphan_candidate(session_id, row.get("status")) and session_id in _sweep_orphan_sessions(owner):
        row = db.fetch_one(detail_sql, (session_id, owner)) or row

    # Đếm số page đã thu hoạch trong phiên
    pages_count_row = db.fetch_one(
        "SELECT COUNT(*) AS count FROM page_scan_session_pages WHERE session_id = %s",
        (session_id,),
    )
    pages_count = int(pages_count_row["count"]) if pages_count_row else 0
    row["pages_count"] = pages_count
    # Tạm dừng: worker đã treo hẳn tại điểm an toàn chưa → UI mới mở nút "Tiếp tục"
    row["pause_settled"] = row.get("status") == "PAUSED" and is_pause_settled(session_id)

    return row


# Phiên DISCOVERY thuộc 1 từ khóa/hashtag ("#abc" ≈ "abc", không phân biệt hoa thường) — khớp list_search_keywords
_KEYWORD_SESSION_COND = """
    s.owner_key = %s
    AND COALESCE(s.job_type, 'DISCOVERY') = 'DISCOVERY'
    AND s.source_type IN ('SEARCH', 'HASHTAG')
    AND (s.keyword = %s OR LOWER(REGEXP_REPLACE(TRIM(s.keyword), '^#+', '')) = %s)
"""


def _hashtag_token_regex(norm: str) -> str:
    """Regex biên dấu phân cách an toàn mọi locale (tránh '#học' ăn nhầm '#họctiếngđức' / '#họcơ')."""
    return r'(^|[\s",;|\[\]])#?' + re.escape(norm) + r'($|[\s",;|\[\]])'


def _build_source_keyword_cond(sp_alias: str, owner: str, raw_kw: str) -> tuple:
    """Điều kiện khớp page theo từ khóa/hashtag dùng chung cho GET /keywords, GET /pages, DELETE /keywords."""
    kw = raw_kw.strip()
    norm = kw.lstrip("#").strip().lower()
    if norm:
        tag_regex = _hashtag_token_regex(norm)
        cond = f"""(
            EXISTS (
                SELECT 1
                FROM page_scan_session_pages ssp
                JOIN page_scan_sessions s ON s.id = ssp.session_id
                WHERE ssp.page_key = {sp_alias}.page_key
                  AND {_KEYWORD_SESSION_COND}
            )
            OR LOWER(COALESCE({sp_alias}.matched_hashtags, '')) ~ %s
        )"""
        return cond, [owner, kw, norm, tag_regex]

    cond = f"""EXISTS (
        SELECT 1
        FROM page_scan_session_pages ssp
        JOIN page_scan_sessions s ON s.id = ssp.session_id
        WHERE ssp.page_key = {sp_alias}.page_key
          AND s.owner_key = %s
          AND COALESCE(s.job_type, 'DISCOVERY') = 'DISCOVERY'
          AND s.source_type IN ('SEARCH', 'HASHTAG')
          AND s.keyword = %s
    )"""
    return cond, [owner, kw]


@router.get("/keywords")
async def list_search_keywords():
    """
    GET /api/page-scanner/keywords
    Danh mục từ khóa / hashtag đã tìm (job DISCOVERY), kèm số page unique còn trong kho scanned_pages.
    Dùng cho sidebar DS page.
    """
    owner = _get_owner()
    rows = db.fetch_all(
        """
        SELECT
            s.keyword,
            COALESCE(MAX(s.source_type), 'SEARCH') AS source_type,
            COUNT(DISTINCT s.id) AS session_count,
            MAX(s.created_at) AS last_at
        FROM page_scan_sessions s
        WHERE s.owner_key = %s
          AND COALESCE(s.job_type, 'DISCOVERY') = 'DISCOVERY'
          AND s.source_type IN ('SEARCH', 'HASHTAG')
          AND s.keyword IS NOT NULL
          AND TRIM(s.keyword) <> ''
        GROUP BY s.keyword
        ORDER BY MAX(s.created_at) DESC NULLS LAST, s.keyword ASC
        """,
        (owner,),
    )
    if not rows:
        return {"items": [], "total": 0}

    kws: List[str] = []
    norms: List[str] = []
    regexes: List[str] = []
    for r in rows:
        kw = str(r.get("keyword") or "").strip()
        norm = kw.lstrip("#").strip().lower()
        kws.append(kw)
        norms.append(norm)
        regexes.append(_hashtag_token_regex(norm) if norm else "")

    count_rows = db.fetch_all(
        """
        SELECT k.kw, COUNT(DISTINCT sp.page_key) AS page_count
        FROM UNNEST(%s::text[], %s::text[], %s::text[]) AS k(kw, norm, tag_regex)
        LEFT JOIN scanned_pages sp
          ON sp.owner_key = %s
         AND (
              EXISTS (
                  SELECT 1
                  FROM page_scan_session_pages ssp
                  JOIN page_scan_sessions s ON s.id = ssp.session_id
                  WHERE ssp.page_key = sp.page_key
                    AND s.owner_key = %s
                    AND COALESCE(s.job_type, 'DISCOVERY') = 'DISCOVERY'
                    AND s.source_type IN ('SEARCH', 'HASHTAG')
                    AND (
                      s.keyword = k.kw
                      OR (k.norm <> '' AND LOWER(REGEXP_REPLACE(TRIM(s.keyword), '^#+', '')) = k.norm)
                    )
              )
              OR (k.norm <> '' AND LOWER(COALESCE(sp.matched_hashtags, '')) ~ k.tag_regex)
         )
        GROUP BY k.kw
        """,
        (kws, norms, regexes, owner, owner),
    )
    count_map = {str(cr.get("kw") or ""): int(cr.get("page_count") or 0) for cr in (count_rows or [])}

    items = []
    for r in rows:
        kw_raw = r.get("keyword")
        kw_clean = str(kw_raw or "").strip()
        items.append(
            {
                "keyword": kw_raw,
                "source_type": r.get("source_type") or "SEARCH",
                "page_count": count_map.get(kw_clean, 0),
                "session_count": int(r.get("session_count") or 0),
                "last_at": r.get("last_at"),
            }
        )
    return {"items": items, "total": len(items)}


@router.delete("/keywords")
def delete_search_keyword(keyword: str = Query(..., min_length=1)):
    """
    DELETE /api/page-scanner/keywords?keyword=#abc
    Xóa tag (từ khóa / hashtag ở sidebar DS page) cùng các page liên quan:
      - page thuộc các phiên tìm của tag + page có matched_hashtags chứa đúng tag đó;
      - gỡ các page đó khỏi danh mục đã lưu;
      - xóa các phiên DISCOVERY của tag (page_scan_session_pages xóa theo CASCADE) → tag biến khỏi sidebar.
    Phiên của tag đang chạy / tạm dừng → 409 (dừng phiên trước).
    """
    owner = _get_owner()
    kw = keyword.strip()
    norm = kw.lstrip("#").strip().lower()
    if not norm:
        raise HTTPException(status_code=422, detail="Từ khóa không hợp lệ.")
    sess_params = (owner, kw, norm)
    kw_cond, kw_params = _build_source_keyword_cond("sp", owner, kw)

    busy = db.fetch_one(
        f"SELECT id FROM page_scan_sessions s WHERE {_KEYWORD_SESSION_COND}"
        " AND s.status IN ('RUNNING', 'PAUSED') LIMIT 1",
        sess_params,
    )
    if busy:
        raise HTTPException(
            status_code=409,
            detail=f"Phiên #{busy['id']} của \"{kw}\" đang chạy / tạm dừng — dừng phiên trước khi xóa.",
        )

    try:
        with db.session() as cur:
            cur.execute(
                f"""
                SELECT DISTINCT sp.page_key
                FROM scanned_pages sp
                WHERE sp.owner_key = %s
                  AND {kw_cond}
                """,
                (owner, *kw_params),
            )
            keys = [r["page_key"] for r in (cur.fetchall() or []) if r.get("page_key")]
            deleted_pages = 0
            if keys:
                cur.execute(
                    "DELETE FROM page_list_category_pages WHERE owner_key = %s AND page_key = ANY(%s)",
                    (owner, keys),
                )
                cur.execute(
                    "DELETE FROM scanned_pages WHERE owner_key = %s AND page_key = ANY(%s) RETURNING page_key",
                    (owner, keys),
                )
                deleted_pages = len(cur.fetchall() or [])
            cur.execute(
                f"DELETE FROM page_scan_sessions s WHERE {_KEYWORD_SESSION_COND} RETURNING s.id",
                sess_params,
            )
            deleted_sessions = len(cur.fetchall() or [])
    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"[PageScanner] delete keyword {kw!r} fail: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Không xóa được tag: {exc}")
    return {"keyword": kw, "deleted_pages": deleted_pages, "deleted_sessions": deleted_sessions}


_VI_ACCENT_SRC = "àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ"
_VI_ACCENT_DST = "aaaaaaaaaaaaaaaaaeeeeeeeeeeeiiiiiooooooooooooooooouuuuuuuuuuuyyyyyd"

_REGION_REGEX_MAP = {
    "ha noi": r"(^|[^a-z0-9])(ha\s+noi|hanoi|tp\s+hn)([^a-z0-9]|$)",
    "hanoi": r"(^|[^a-z0-9])(ha\s+noi|hanoi|tp\s+hn)([^a-z0-9]|$)",
    "ho chi minh": r"(^|[^a-z0-9])(ho\s+chi\s+minh|hochiminh|sai\s+gon|saigon|(tp\s+)?hcm)([^a-z0-9]|$)",
    "tp ho chi minh": r"(^|[^a-z0-9])(ho\s+chi\s+minh|hochiminh|sai\s+gon|saigon|(tp\s+)?hcm)([^a-z0-9]|$)",
    "hcm": r"(^|[^a-z0-9])(ho\s+chi\s+minh|hochiminh|sai\s+gon|saigon|(tp\s+)?hcm)([^a-z0-9]|$)",
    "da nang": r"(^|[^a-z0-9])(da\s+nang|danang)([^a-z0-9]|$)",
    "danang": r"(^|[^a-z0-9])(da\s+nang|danang)([^a-z0-9]|$)",
    "hai phong": r"(^|[^a-z0-9])(hai\s+phong|haiphong)([^a-z0-9]|$)",
    "haiphong": r"(^|[^a-z0-9])(hai\s+phong|haiphong)([^a-z0-9]|$)",
    "can tho": r"(^|[^a-z0-9])(can\s+tho|cantho)([^a-z0-9]|$)",
    "cantho": r"(^|[^a-z0-9])(can\s+tho|cantho)([^a-z0-9]|$)",
    "hue": r"(^|[^a-z0-9])hue([^a-z0-9]|$)",
    "dak lak": r"(^|[^a-z0-9])(dak\s+lak|daklak|dac\s+lac|daclac)([^a-z0-9]|$)",
    "daklak": r"(^|[^a-z0-9])(dak\s+lak|daklak|dac\s+lac|daclac)([^a-z0-9]|$)",
}


def _vi_fold_sql(expr: str) -> str:
    """Bỏ dấu tiếng Việt + viết thường bằng SQL thuần PostgreSQL (không cần extension unaccent)."""
    return (
        f"TRANSLATE(LOWER(NORMALIZE(COALESCE({expr}, ''), NFC)), "
        f"'{_VI_ACCENT_SRC}', '{_VI_ACCENT_DST}')"
    )


def _fold_vi(value: Optional[str]) -> str:
    """Chuẩn hóa chuỗi tiếng Việt về chữ thường không dấu, gom khoảng trắng."""
    import unicodedata

    raw = str(value or "").strip().lower().replace("đ", "d")
    folded = "".join(
        ch for ch in unicodedata.normalize("NFD", raw) if unicodedata.category(ch) != "Mn"
    )
    return re.sub(r"\s+", " ", folded).strip()


def _normalize_region_key(value: Optional[str]) -> str:
    folded = _fold_vi(value)
    folded = re.sub(r"[.,/\\\-]+", " ", folded)
    folded = re.sub(r"\s+", " ", folded).strip()
    folded = re.sub(r"^(tp|thanh pho|tinh)\s+", "", folded).strip()
    return folded


def _build_region_regex(region: Optional[str]) -> Optional[str]:
    """Tạo regex ranh giới từ trên địa chỉ đã fold không dấu (chỉ khớp đúng tỉnh/thành mới, không gộp tỉnh cũ)."""
    reg_key = _normalize_region_key(region)
    if not reg_key:
        return None
    mapped = _REGION_REGEX_MAP.get(reg_key)
    if mapped:
        return mapped
    parts = [re.escape(part) for part in reg_key.split() if part]
    if not parts:
        return None
    if len(parts) >= 2:
        spaced = r"\s+".join(parts)
        joined = "".join(parts)
        return rf"(^|[^a-z0-9])({spaced}|{joined})([^a-z0-9]|$)"
    return rf"(^|[^a-z0-9]){parts[0]}([^a-z0-9]|$)"


def _build_page_filter_sql(
    prefix: str,
    keyword: Optional[str],
    info_filter: Optional[str],
    region: Optional[str],
) -> tuple[List[str], List[Any]]:
    """Tạo điều kiện WHERE + params dùng chung cho GET /pages (tìm không dấu, tình trạng liên hệ, 34 tỉnh/thành)."""
    conds: List[str] = []
    params: List[Any] = []
    p = f"{prefix}." if prefix else ""

    kw = str(keyword or "").strip()
    if kw:
        kw_folded = _fold_vi(kw)
        kw_like = f"%{kw_folded}%"
        kw_digits = re.sub(r"[^0-9+]", "", kw)
        search_exprs = [
            f"{_vi_fold_sql(f'{p}page_name')} LIKE %s",
            f"{_vi_fold_sql(f'{p}page_key')} LIKE %s",
            f"{_vi_fold_sql(f'{p}page_url')} LIKE %s",
            f"{_vi_fold_sql(f'{p}phone')} LIKE %s",
            f"{_vi_fold_sql(f'{p}email')} LIKE %s",
            f"{_vi_fold_sql(f'{p}website')} LIKE %s",
            f"{_vi_fold_sql(f'{p}address')} LIKE %s",
        ]
        kw_params = [kw_like] * len(search_exprs)
        if len(kw_digits) >= 3:
            search_exprs.append(f"REGEXP_REPLACE(COALESCE({p}phone,''), '[^0-9+]', '', 'g') ILIKE %s")
            kw_params.append(f"%{kw_digits}%")
        conds.append("(" + " OR ".join(search_exprs) + ")")
        params.extend(kw_params)

    info = str(info_filter or "").strip().upper()
    if info == "HAS_PHONE":
        conds.append(f"NULLIF(TRIM(COALESCE({p}phone, '')), '') IS NOT NULL")
    elif info == "HAS_EMAIL":
        conds.append(f"NULLIF(TRIM(COALESCE({p}email, '')), '') IS NOT NULL")
    elif info == "HAS_BOTH":
        conds.append(
            f"(NULLIF(TRIM(COALESCE({p}phone, '')), '') IS NOT NULL"
            f" AND NULLIF(TRIM(COALESCE({p}email, '')), '') IS NOT NULL)"
        )
    elif info == "HAS_WEBSITE":
        conds.append(f"NULLIF(TRIM(COALESCE({p}website, '')), '') IS NOT NULL")
    elif info == "NO_CONTACT":
        conds.append(
            f"(NULLIF(TRIM(COALESCE({p}phone, '')), '') IS NULL"
            f" AND NULLIF(TRIM(COALESCE({p}email, '')), '') IS NULL)"
        )

    reg = str(region or "").strip()
    if reg and reg.upper() != "ALL":
        if reg.upper() == "NO_ADDRESS":
            conds.append(f"NULLIF(TRIM(COALESCE({p}address, '')), '') IS NULL")
        else:
            pattern = _build_region_regex(reg)
            if pattern:
                addr_norm = f"REGEXP_REPLACE({_vi_fold_sql(f'{p}address')}, '[.,/\\\\-]+', ' ', 'g')"
                conds.append(f"{addr_norm} ~* %s")
                params.append(pattern)

    return conds, params


@router.get("/pages")
async def list_scanned_pages(
    session_id: Optional[int] = Query(None, description="Lọc theo mã phiên quét"),
    source_keyword: Optional[str] = Query(
        None, description="Lọc page thuộc phiên DISCOVERY có đúng từ khóa/hashtag này"
    ),
    keyword: Optional[str] = Query(None, description="Tìm không dấu theo tên, ID, url, SĐT, email, website, địa chỉ"),
    info_filter: Optional[str] = Query(
        None, description="Lọc tình trạng thông tin: HAS_PHONE | HAS_EMAIL | HAS_BOTH | HAS_WEBSITE | NO_CONTACT"
    ),
    region: Optional[str] = Query(
        None, description="Lọc khu vực theo 34 tỉnh/thành mới hoặc NO_ADDRESS (khớp có/không dấu, tiếng Anh)"
    ),
    list_id: Optional[int] = Query(None, description="Lọc page trong danh mục đã lưu (page_list_categories.id)"),
    no_list: bool = Query(False, description="Chỉ page chưa thuộc danh mục đã lưu nào và không thuộc tag (từ khóa / hashtag)"),
    relevance_status: Optional[str] = Query(None, description="Lọc theo độ liên quan (RELEVANT, REVIEW, EXCLUDED)"),
    min_followers: Optional[int] = Query(None, ge=0, description="Lọc hiển thị: follower tối thiểu"),
    sort_by: str = Query("followers", description="followers | created | default"),
    sort_dir: str = Query("desc", description="asc | desc"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=1000),
):
    """
    GET /api/page-scanner/pages
    Truy vấn danh sách Fanpage đã cào (phân trang, lọc phiên/từ khóa/tình trạng/khu vực/follower, sắp xếp).
    """
    owner = _get_owner()
    offset = (page - 1) * page_size
    sort_dir_sql = "DESC" if str(sort_dir).lower() != "asc" else "ASC"
    sort_key = str(sort_by or "followers").lower()
    source_kw = (source_keyword or "").strip() or None

    if session_id:
        query_params: List[Any] = [owner, session_id]
        where_conds = []

        f_conds, f_params = _build_page_filter_sql("sp", keyword, info_filter, region)
        where_conds.extend(f_conds)
        query_params.extend(f_params)

        if relevance_status and relevance_status.upper() in ["RELEVANT", "REVIEW", "EXCLUDED"]:
            where_conds.append("ssp.relevance_status = %s")
            query_params.append(relevance_status.upper())

        if min_followers is not None:
            where_conds.append("COALESCE(sp.follower_count, 0) >= %s")
            query_params.append(int(min_followers))

        cond_str = f" AND {' AND '.join(where_conds)}" if where_conds else ""

        if sort_key == "created":
            order_sql = f"sp.created_at {sort_dir_sql}, ssp.id ASC"
        elif sort_key == "default":
            order_sql = "ssp.id ASC"
        else:
            order_sql = f"COALESCE(sp.follower_count, 0) {sort_dir_sql}, ssp.id ASC"

        count_query = f"""
        SELECT COUNT(*) AS total
        FROM page_scan_session_pages ssp
        JOIN scanned_pages sp ON ssp.page_key = sp.page_key AND sp.owner_key = %s
        WHERE ssp.session_id = %s{cond_str}
        """
        count_row = db.fetch_one(count_query, tuple(query_params))
        total = int(count_row["total"]) if count_row else 0

        data_query = f"""
        SELECT sp.id, sp.page_key, sp.page_name, sp.page_url, sp.avatar_url,
               sp.category, sp.follower_count, sp.follower_text, sp.is_verified,
               sp.is_sponsored, sp.phone, sp.email, sp.website, sp.address,
               ssp.batch_index, ssp.is_new_globally,
               COALESCE(ssp.relevance_score, sp.relevance_score, 0) AS relevance_score,
               COALESCE(ssp.relevance_status, sp.relevance_status, 'RELEVANT') AS relevance_status,
               COALESCE(ssp.hashtag_post_count, sp.hashtag_post_count, 0) AS hashtag_post_count,
               COALESCE(ssp.matched_hashtags, sp.matched_hashtags) AS matched_hashtags,
               ssp.evidence_posts, ssp.latest_post_at, sp.created_at
        FROM page_scan_session_pages ssp
        JOIN scanned_pages sp ON ssp.page_key = sp.page_key AND sp.owner_key = %s
        WHERE ssp.session_id = %s{cond_str}
        ORDER BY {order_sql}
        LIMIT %s OFFSET %s
        """
        rows = _attach_source_keywords(
            owner, db.fetch_all(data_query, tuple(query_params + [page_size, offset])) or []
        )
    elif source_kw:
        kw_cond, kw_params = _build_source_keyword_cond("sp", owner, source_kw)
        params: List[Any] = [owner, *kw_params]
        where_conds = ["sp.owner_key = %s", kw_cond]

        f_conds, f_params = _build_page_filter_sql("sp", keyword, info_filter, region)
        where_conds.extend(f_conds)
        params.extend(f_params)

        if relevance_status and relevance_status.upper() in ["RELEVANT", "REVIEW", "EXCLUDED"]:
            where_conds.append("sp.relevance_status = %s")
            params.append(relevance_status.upper())

        if min_followers is not None:
            where_conds.append("COALESCE(sp.follower_count, 0) >= %s")
            params.append(int(min_followers))

        cond_str = " AND ".join(where_conds)

        if sort_key == "created":
            order_sql = f"sp.created_at {sort_dir_sql}, sp.id DESC"
        elif sort_key == "default":
            order_sql = "sp.id DESC"
        else:
            order_sql = f"COALESCE(sp.follower_count, 0) {sort_dir_sql}, sp.id DESC"

        count_row = db.fetch_one(
            f"SELECT COUNT(*) AS total FROM scanned_pages sp WHERE {cond_str}",
            tuple(params),
        )
        total = int(count_row["total"]) if count_row else 0

        params.extend([page_size, offset])
        rows = _attach_source_keywords(
            owner,
            db.fetch_all(
                f"""
                SELECT sp.id, sp.page_key, sp.page_name, sp.page_url, sp.avatar_url, sp.category,
                       sp.follower_count, sp.follower_text, sp.is_verified, sp.is_sponsored,
                       sp.phone, sp.email, sp.website, sp.address,
                       sp.relevance_score, sp.relevance_status, sp.hashtag_post_count, sp.matched_hashtags,
                       sp.first_found_by_account_uid, sp.created_at, sp.updated_at
                FROM scanned_pages sp
                WHERE {cond_str}
                ORDER BY {order_sql}
                LIMIT %s OFFSET %s
                """,
                tuple(params),
            )
            or [],
        )
    else:
        params = [owner]
        where_conds = ["owner_key = %s"]

        if list_id is not None:
            where_conds.append(
                "page_key IN (SELECT page_key FROM page_list_category_pages"
                " WHERE owner_key = %s AND category_id = %s)"
            )
            params.extend([owner, int(list_id)])
        elif no_list:
            where_conds.append(
                "page_key NOT IN (SELECT page_key FROM page_list_category_pages WHERE owner_key = %s)"
            )
            # Không thuộc tag nào — cùng điều kiện với danh sách tag (list_search_keywords)
            where_conds.append(
                """NOT EXISTS (
                    SELECT 1 FROM page_scan_session_pages ssp
                    JOIN page_scan_sessions s ON s.id = ssp.session_id
                    WHERE ssp.page_key = scanned_pages.page_key
                      AND s.owner_key = %s
                      AND COALESCE(s.job_type, 'DISCOVERY') = 'DISCOVERY'
                      AND s.source_type IN ('SEARCH', 'HASHTAG')
                      AND s.keyword IS NOT NULL
                      AND TRIM(s.keyword) <> ''
                )"""
            )
            params.extend([owner, owner])

        f_conds, f_params = _build_page_filter_sql("", keyword, info_filter, region)
        where_conds.extend(f_conds)
        params.extend(f_params)

        if relevance_status and relevance_status.upper() in ["RELEVANT", "REVIEW", "EXCLUDED"]:
            where_conds.append("relevance_status = %s")
            params.append(relevance_status.upper())

        if min_followers is not None:
            where_conds.append("COALESCE(follower_count, 0) >= %s")
            params.append(int(min_followers))

        cond_str = " AND ".join(where_conds)

        if sort_key == "created":
            order_sql = f"created_at {sort_dir_sql}, id DESC"
        elif sort_key == "default":
            order_sql = "id DESC"
        else:
            order_sql = f"COALESCE(follower_count, 0) {sort_dir_sql}, id DESC"

        count_row = db.fetch_one(
            f"SELECT COUNT(*) AS total FROM scanned_pages WHERE {cond_str}",
            tuple(params),
        )
        total = int(count_row["total"]) if count_row else 0

        params.extend([page_size, offset])
        rows = _attach_source_keywords(
            owner,
            db.fetch_all(
                f"""
                SELECT id, page_key, page_name, page_url, avatar_url, category,
                       follower_count, follower_text, is_verified, is_sponsored,
                       phone, email, website, address,
                       relevance_score, relevance_status, hashtag_post_count, matched_hashtags,
                       first_found_by_account_uid, created_at, updated_at
                FROM scanned_pages
                WHERE {cond_str}
                ORDER BY {order_sql}
                LIMIT %s OFFSET %s
                """,
                tuple(params),
            )
            or [],
        )

    return {
        "items": rows,
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/campaigns/active")
async def get_active_campaign(
    job_type: str = Query(
        "DISCOVERY",
        description="DISCOVERY (Quét thông tin page) | FOLLOW (Quét followers) | POST_SCAN (Quét bài viết)",
    ),
):
    """
    GET /api/page-scanner/campaigns/active?job_type=...
    Phiên RUNNING/PAUSED mới nhất của owner CHO ĐÚNG LOẠI JOB + toàn bộ phiên cùng campaign_id.
    Mỗi trang chỉ khôi phục job của mình — trang Quét page không nhận nhầm job FOLLOW/POST_SCAN.
    """
    owner = _get_owner()
    jt = str(job_type or "DISCOVERY").strip().upper()
    if jt not in ACTIVE_JOB_TYPES:
        raise HTTPException(status_code=422, detail=f"job_type không hợp lệ: {job_type}")
    _sweep_orphan_sessions(owner)
    top = db.fetch_one(
        """
        SELECT * FROM page_scan_sessions
        WHERE owner_key = %s AND status IN ('RUNNING', 'PAUSED')
          AND COALESCE(job_type, 'DISCOVERY') = %s
        ORDER BY id DESC
        LIMIT 1
        """,
        (owner, jt),
    )
    if not top:
        return {"active": False, "campaign_id": None, "sessions": []}

    campaign_id = top.get("campaign_id")
    if campaign_id:
        sessions = db.fetch_all(
            """
            SELECT * FROM page_scan_sessions
            WHERE owner_key = %s AND campaign_id = %s
              AND COALESCE(job_type, 'DISCOVERY') = %s
            ORDER BY id ASC
            """,
            (owner, campaign_id, jt),
        )
    else:
        sessions = [top]

    return {
        "active": True,
        "job_type": jt,
        "campaign_id": campaign_id,
        "primary_session_id": top.get("id"),
        "status": top.get("status"),
        "sessions": sessions,
        "settings": top.get("settings"),
    }


@router.post("/sessions/{session_id}/pause")
async def pause_scan_session(session_id: int):
    """TẠM DỪNG — treo tại điểm an toàn; không dùng stop event."""
    owner = _get_owner()
    session = db.fetch_one(
        "SELECT id, status FROM page_scan_sessions WHERE id = %s AND owner_key = %s",
        (session_id, owner),
    )
    if not session:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên quét")
    status = session.get("status")
    if _is_orphan_candidate(session_id, status) and session_id in _sweep_orphan_sessions(owner):
        status = "FAILED"
    if status not in ("RUNNING", "PAUSED"):
        raise HTTPException(status_code=400, detail=f"Phiên không thể tạm dừng (status={status})")

    ok = request_pause_session(session_id)
    return {
        "session_id": session_id,
        "paused": True,
        "worker_signaled": ok,
        "message": f"Đã gửi tín hiệu tạm dừng phiên #{session_id}",
    }


@router.post("/sessions/{session_id}/resume")
async def resume_scan_session(session_id: int):
    """TIẾP TỤC — chạy tiếp đúng phiên đang PAUSED."""
    owner = _get_owner()
    session = db.fetch_one(
        "SELECT id, status FROM page_scan_sessions WHERE id = %s AND owner_key = %s",
        (session_id, owner),
    )
    if not session:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên quét")
    status = session.get("status")
    if _is_orphan_candidate(session_id, status) and session_id in _sweep_orphan_sessions(owner):
        status = "FAILED"
    if status not in ("PAUSED", "RUNNING"):
        raise HTTPException(status_code=400, detail=f"Phiên không thể tiếp tục (status={status})")

    ok = request_resume_session(session_id)
    return {
        "session_id": session_id,
        "resumed": True,
        "worker_signaled": ok,
        "message": f"Đã gửi tín hiệu tiếp tục phiên #{session_id}",
    }


# ==================== CHẠY TIẾP phiên đã dừng (Lịch sử) ====================

CONTINUABLE_JOBS = ("FOLLOW", "POST_SCAN", "DETAIL")
CONTINUABLE_STATUSES = ("STOPPED", "FAILED", "PARTIAL")
# Dòng log mở từng Page: "[3/10] Mở Page …" (FOLLOW) · "[3/10] Feed Page …" (POST_SCAN) · "[3/10] Đang quét …" (DETAIL)
_PAGE_MARKER = re.compile(r"^\[(\d+)/(\d+)\] (?:Mở Page|Feed Page|Đang quét) ")
# Bảng ghi dữ liệu theo phiên — dự phòng khi log đã bị cắt bớt (giữ ~500 dòng cuối)
_SESSION_DATA = {
    "FOLLOW": "SELECT DISTINCT page_key FROM scanned_page_followers WHERE owner_key = %s AND last_session_id = %s",
    "POST_SCAN": "SELECT DISTINCT page_key FROM scanned_posts WHERE owner_key = %s AND last_session_id = %s",
    "DETAIL": "SELECT DISTINCT page_key FROM page_scan_session_pages WHERE %s IS NOT NULL AND session_id = %s",
}


def _json(value: Any, fallback: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return fallback
    return value if value is not None else fallback


def _continue_start_index(owner: str, session: Dict[str, Any], page_keys: List[str]) -> int:
    """Vị trí Page đang quét dở khi phiên dừng — quét lại từ Page đó (dữ liệu đã lưu tự bỏ qua)."""
    start = -1
    for line in _json(session.get("logs"), []) or []:
        m = _PAGE_MARKER.match(str((line or {}).get("message") or ""))
        if m and int(m.group(2)) == len(page_keys):
            start = max(start, int(m.group(1)) - 1)
    try:
        rows = db.fetch_all(_SESSION_DATA[session["job_type"]], (owner, session["id"])) or []
        pos = {k: i for i, k in enumerate(page_keys)}
        for r in rows:
            start = max(start, pos.get(r["page_key"], -1))
    except Exception as exc:
        logger.warning(f"[Module 11 API] Đọc dữ liệu phiên #{session['id']} để chạy tiếp: {exc}")
    return max(start, 0)


def continue_plan(owner: str, session: Dict[str, Any]) -> Dict[str, Any]:
    """{ok, reason?, page_keys, settings} — phần còn thiếu của phiên FOLLOW / POST_SCAN / DETAIL."""
    job = session.get("job_type") or "DISCOVERY"
    if job not in CONTINUABLE_JOBS:
        return {"ok": False, "reason": "Loại phiên này không hỗ trợ chạy tiếp"}
    if session.get("status") not in CONTINUABLE_STATUSES:
        return {"ok": False, "reason": "Chỉ chạy tiếp được phiên đã dừng, lỗi hoặc dừng giữa chừng"}
    settings = _json(session.get("settings"), {}) or {}
    page_keys = [str(k).strip() for k in (settings.get("page_keys") or []) if str(k).strip()]
    if not page_keys:
        return {"ok": False, "reason": "Phiên không lưu danh sách Page để chạy tiếp"}
    done = int(session.get("total_unique") or 0)
    goal = int((settings.get("target_followers") if job == "FOLLOW" else settings.get("target_pages")) or 0)
    if job != "POST_SCAN" and goal and done >= goal:
        return {"ok": False, "reason": "Phiên đã đạt mục tiêu"}
    remaining = page_keys[_continue_start_index(owner, session, page_keys):]
    return {"ok": True, "job": job, "page_keys": remaining, "settings": settings, "goal_left": goal - done if goal else 0}


@router.post("/sessions/{session_id}/continue")
async def continue_scan_session(session_id: int):
    """
    POST /api/page-scanner/sessions/{id}/continue
    Chạy tiếp phiên đã dừng / lỗi: tạo phiên mới cùng cấu hình & tài khoản, chỉ quét các Page còn lại
    (bắt đầu từ Page đang quét dở). Hỗ trợ quét followers, quét bài viết, quét thông tin Page (link / tệp).
    """
    owner = _get_owner()
    session = db.fetch_one(
        "SELECT id, status, job_type, source_type, settings, logs, total_unique, account_uid"
        " FROM page_scan_sessions WHERE id = %s AND owner_key = %s",
        (session_id, owner),
    )
    if not session:
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên quét")
    plan = await asyncio.to_thread(continue_plan, owner, session)
    if not plan["ok"]:
        raise HTTPException(status_code=409, detail=plan["reason"])
    s, keys, job = plan["settings"], plan["page_keys"], plan["job"]
    accounts = [str(u).strip() for u in (s.get("account_uids") or []) if str(u).strip()] or [str(session.get("account_uid") or "")]
    pick = lambda *names: {n: s[n] for n in names if s.get(n) is not None}  # noqa: E731

    if job == "FOLLOW":
        res = await create_follower_scan_session(FollowerSessionInput(
            page_keys=keys, account_uids=accounts, target_followers=max(1, plan["goal_left"] or 500),
            **pick("rotate_every", "rotate_on_checkpoint", "keep_browser", "max_per_page", "idle_timeout_s", "skip_existing",
                   "source_list_id", "page_delay_s", "page_delay_min_s", "page_delay_max_s", "scroll_delay_s"),
        ))
        new_id = res["session_id"]
    elif job == "POST_SCAN":
        res = await create_post_scan_session(PostSessionInput(
            page_keys=keys, account_uids=accounts,
            **pick("max_posts_per_page", "date_from", "date_to", "post_types", "idle_timeout_s", "skip_existing",
                   "page_delay_s", "page_delay_min_s", "page_delay_max_s", "scroll_delay_s", "keep_browser",
                   "source_list_id", "rotate_every", "rotate_on_checkpoint", "skip_pinned_posts"),
        ))
        new_id = res["session_id"]
    else:
        label = str(s.get("source_label") or "Nhập link")
        res = await create_detail_scan_session(DetailSessionInput(
            pages=[{"page_key": k} for k in keys], account_uids=accounts,
            source_type=session.get("source_type") or "PARSE",
            source_label=label if label.startswith("Chạy tiếp") else f"Chạy tiếp #{session_id} · {label}"[:200],
            target_pages=plan["goal_left"] or None,
            **pick("min_followers", "rotate_every", "page_delay_min_s", "page_delay_max_s"),
        ))
        new_id = res["session_id"]

    append_session_log(new_id, f"Chạy tiếp phiên #{session_id} · còn {len(keys)} Page", "warn")
    return {"session_id": new_id, "from_session_id": session_id, "job_type": job, "remaining_pages": len(keys)}


@router.post("/stop")
async def emergency_stop_all_sessions():
    """
    POST /api/page-scanner/stop
    Dừng khẩn cấp các phiên quét Module 11 của người dùng đang đăng nhập và đóng Chrome của họ.
    """
    res = await asyncio.to_thread(stop_owner_page_scanner_jobs, _get_owner())
    return {
        "stopped": True,
        "message": "Đã dừng khẩn cấp các luồng quét Fanpage của bạn và giải phóng tài khoản.",
        "details": res,
    }


def _stop_scan_session_sync(session_id: int, owner: str) -> Dict[str, Any]:
    """Thực thi dừng phiên đồng bộ trong worker thread để không chặn FastAPI event loop."""
    session = db.fetch_one(
        "SELECT id, status, campaign_id, account_uid FROM page_scan_sessions WHERE id = %s AND owner_key = %s",
        (session_id, owner),
    )
    if not session:
        return {"not_found": True}

    stopped = request_stop_session(session_id)
    stopped_ids = {int(session_id)}
    stopped_uids = {str(session.get("account_uid") or "").strip()} - {""}
    # Dừng cả các phiên cùng campaign còn RUNNING/PAUSED
    campaign_id = session.get("campaign_id")
    if campaign_id:
        siblings = db.fetch_all(
            """
            SELECT id, account_uid FROM page_scan_sessions
            WHERE owner_key = %s AND campaign_id = %s AND status IN ('RUNNING', 'PAUSED')
            """,
            (owner, campaign_id),
        )
        for row in siblings or []:
            sid = int(row["id"])
            stopped_ids.add(sid)
            uid = str(row.get("account_uid") or "").strip()
            if uid:
                stopped_uids.add(uid)
            request_stop_session(sid)
            db.execute(
                """
                UPDATE page_scan_sessions
                SET status = 'STOPPED', stop_reason = 'USER_STOPPED', finished_at = NOW()
                WHERE id = %s AND status IN ('RUNNING', 'PAUSED')
                """,
                (sid,),
            )
    elif session.get("status") in ("RUNNING", "PAUSED"):
        db.execute(
            "UPDATE page_scan_sessions SET status = 'STOPPED', stop_reason = 'USER_STOPPED', finished_at = NOW() WHERE id = %s",
            (session_id,),
        )

    # Gom thêm các acc đã xoay vòng đang giữ khóa thuộc các phiên bị dừng
    from ..browser_session import get_uids_for_sessions, release_account_job
    stopped_uids |= get_uids_for_sessions(stopped_ids)

    # Dừng khẩn cấp → đóng Chrome page_scanner của acc thuộc các phiên bị dừng
    # (kể cả đang keep_browser giữa các job); không đụng job của acc khác.
    try:
        close_browsers_for_stopped_sessions(stopped_uids, stopped_ids)
    except Exception as exc:
        logger.warning(f"[Module 11 API] Đóng Chrome khi dừng phiên #{session_id}: {exc}")

    # Chờ worker thread liên quan thoát trước khi nhả khóa acc (tránh acc bị nhận job mới khi worker cũ đang dọn)
    try:
        import threading
        worker_prefixes = (
            "page_hashtag_worker_",
            "page_scan_worker_",
            "page_followers_worker_",
            "page_detail_worker_",
            "page_posts_worker_",
        )
        target_names = {f"{pref}{sid}" for pref in worker_prefixes for sid in stopped_ids}
        for t in list(threading.enumerate()):
            if t.name in target_names:
                t.join(timeout=1.5)
    except Exception as exc:
        logger.warning(f"[Module 11 API] Chờ worker thread kết thúc: {exc}")

    # Giải phóng khóa acc sau khi worker đã thoát (hoặc hết timeout chờ)
    for uid in stopped_uids:
        for sid in stopped_ids:
            try:
                release_account_job(uid, sid)
            except Exception:
                pass

    return {
        "session_id": session_id,
        "stopped": True,
        "active_worker_signaled": stopped,
        "message": f"Đã gửi tín hiệu dừng cho phiên #{session_id}",
    }


@router.post("/sessions/{session_id}/stop")
async def stop_scan_session(session_id: int):
    """
    POST /api/page-scanner/sessions/{session_id}/stop
    Dừng khẩn cấp một phiên quét đang diễn ra.
    """
    owner = _get_owner()
    res = await asyncio.to_thread(_stop_scan_session_sync, session_id, owner)
    if res.get("not_found"):
        raise HTTPException(status_code=404, detail="Không tìm thấy phiên quét")
    return res


# ==================== FOLLOWERS (job_type=FOLLOW) — UI + DB, chưa Selenium ====================


def _set_session_job_type(session_id: int, job_type: str) -> None:
    try:
        db.execute(
            "UPDATE page_scan_sessions SET job_type = %s WHERE id = %s",
            (job_type, session_id),
        )
    except Exception as exc:
        logger.warning(f"[PageScanner] set job_type={job_type} #{session_id}: {exc}")


@router.post("/followers/sessions")
async def create_follower_scan_session(item: FollowerSessionInput):
    """
    Tạo phiên quét followers Page + chạy Selenium background.
    Pause/resume/stop: POST /sessions/{id}/pause|resume|stop.
    409 nếu acc đang chạy job Selenium khác.
    """
    account_uid = str(item.account_uid or "").strip()
    account_uids = [str(u).strip() for u in (item.account_uids or []) if str(u).strip()]
    if not account_uid and not account_uids:
        raise HTTPException(status_code=422, detail="Chưa chọn tài khoản")

    owner = _get_owner()
    page_keys = [str(k).strip() for k in (item.page_keys or []) if str(k).strip()]
    if not page_keys:
        raise HTTPException(status_code=400, detail="Cần ít nhất 1 page_key")

    try:
        session_id = await asyncio.to_thread(
            start_follower_scan_background,
            page_keys=page_keys,
            account_uid=item.account_uid,
            owner_key=owner,
            target_followers=item.target_followers,
            max_per_page=item.max_per_page,
            idle_timeout_s=item.idle_timeout_s,
            skip_existing=item.skip_existing,
            page_delay_s=item.page_delay_s,
            page_delay_min_s=item.page_delay_min_s,
            page_delay_max_s=item.page_delay_max_s,
            scroll_delay_s=item.scroll_delay_s,
            keep_browser=item.keep_browser,
            headless=item.headless,
            allow_direct_fallback=item.allow_direct_fallback,
            source_list_id=item.source_list_id,
            account_uids=item.account_uids,
            rotate_every=item.rotate_every,
            rotate_on_checkpoint=item.rotate_on_checkpoint,
        )
        return {
            "session_id": session_id,
            "job_type": "FOLLOW",
            "status": "RUNNING",
            "page_keys": page_keys,
            "message": f"Phiên FOLLOW #{session_id} đã khởi động",
            "automation_ready": True,
        }
    except AccountBusyError as busy:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "BUSY",
                "message": str(busy),
                "active_session_id": busy.active_session_id,
                "job_type": busy.job_type,
                "account_uid": busy.account_uid,
            },
        )
    except ValueError as val_err:
        raise HTTPException(status_code=422, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Lỗi tạo phiên FOLLOW: {exc}")


@router.post("/followers/import")
async def import_page_followers(item: FollowerImportInput):
    """Upsert batch followers vào scanned_page_followers."""
    owner = _get_owner()
    inserted = 0
    updated = 0
    for row in item.items:
        page_key = (row.page_key or "").strip()
        follower_key = (row.follower_key or "").strip()
        if not page_key or not follower_key:
            continue
        profile_url = row.profile_url or ""
        if not profile_url and follower_key.isdigit():
            profile_url = f"https://www.facebook.com/profile.php?id={follower_key}"
        elif not profile_url:
            profile_url = f"https://www.facebook.com/{follower_key.lstrip('/')}"
        try:
            res = db.fetch_one(
                """
                INSERT INTO scanned_page_followers (
                    owner_key, page_key, follower_key, follower_name, profile_url,
                    avatar_url, gender, location, first_session_id, last_session_id,
                    created_at, updated_at
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW()
                )
                ON CONFLICT (owner_key, page_key, follower_key) DO UPDATE
                SET follower_name = COALESCE(EXCLUDED.follower_name, scanned_page_followers.follower_name),
                    profile_url = COALESCE(EXCLUDED.profile_url, scanned_page_followers.profile_url),
                    avatar_url = COALESCE(EXCLUDED.avatar_url, scanned_page_followers.avatar_url),
                    gender = COALESCE(EXCLUDED.gender, scanned_page_followers.gender),
                    location = COALESCE(EXCLUDED.location, scanned_page_followers.location),
                    last_session_id = COALESCE(EXCLUDED.last_session_id, scanned_page_followers.last_session_id),
                    updated_at = NOW()
                RETURNING (xmax = 0) AS is_new
                """,
                (
                    owner,
                    page_key,
                    follower_key,
                    row.follower_name,
                    profile_url,
                    row.avatar_url,
                    row.gender,
                    row.location,
                    item.session_id,
                    item.session_id,
                ),
            )
            if res and res.get("is_new"):
                inserted += 1
            else:
                updated += 1
        except Exception as exc:
            logger.warning(f"[PageScanner] import follower fail: {exc}")
            # Fallback không xmax
            try:
                db.execute(
                    """
                    INSERT INTO scanned_page_followers (
                        owner_key, page_key, follower_key, follower_name, profile_url,
                        avatar_url, gender, location, first_session_id, last_session_id,
                        created_at, updated_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())
                    ON CONFLICT (owner_key, page_key, follower_key) DO UPDATE
                    SET follower_name = COALESCE(EXCLUDED.follower_name, scanned_page_followers.follower_name),
                        last_session_id = COALESCE(EXCLUDED.last_session_id, scanned_page_followers.last_session_id),
                        updated_at = NOW()
                    """,
                    (
                        owner,
                        page_key,
                        follower_key,
                        row.follower_name,
                        profile_url,
                        row.avatar_url,
                        row.gender,
                        row.location,
                        item.session_id,
                        item.session_id,
                    ),
                )
                updated += 1
            except Exception as exc2:
                logger.warning(f"[PageScanner] import follower fallback: {exc2}")

    if item.session_id:
        append_session_log(
            item.session_id,
            f"Import followers: +{inserted} mới · {updated} cập nhật",
            "success",
        )
    return {"inserted": inserted, "updated": updated, "total": inserted + updated}


@router.get("/followers")
async def list_page_followers(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=1000),
    page_key: Optional[str] = Query(None),
    keyword: Optional[str] = Query(None),
    session_id: Optional[int] = Query(None),
    list_id: Optional[int] = Query(None),
    no_list: bool = Query(False),
):
    """Danh sách người theo dõi đã lưu (DS followers). list_id / no_list: lọc theo danh mục follower."""
    owner = _get_owner()
    offset = (page - 1) * page_size
    params: List[Any] = [owner]
    where = ["f.owner_key = %s"]
    if page_key:
        where.append("f.page_key = %s")
        params.append(page_key.strip())
    if session_id:
        where.append("f.last_session_id = %s")
        params.append(int(session_id))
    if list_id:
        where.append(
            "EXISTS (SELECT 1 FROM follower_list_category_items ci WHERE ci.follower_id = f.id AND ci.category_id = %s AND ci.owner_key = f.owner_key)"
        )
        params.append(int(list_id))
    elif no_list:
        where.append(
            "NOT EXISTS (SELECT 1 FROM follower_list_category_items ci WHERE ci.follower_id = f.id AND ci.owner_key = f.owner_key)"
        )
    if keyword:
        where.append(
            "(f.follower_name ILIKE %s OR f.profile_url ILIKE %s OR f.follower_key ILIKE %s OR COALESCE(f.location,'') ILIKE %s)"
        )
        kw = f"%{keyword.strip()}%"
        params.extend([kw, kw, kw, kw])
    cond = " AND ".join(where)
    count_row = db.fetch_one(
        f"SELECT COUNT(*) AS total FROM scanned_page_followers f WHERE {cond}",
        tuple(params),
    )
    total = int(count_row["total"]) if count_row else 0
    rows = db.fetch_all(
        f"""
        SELECT f.*, sp.page_name, sp.page_url AS source_page_url
        FROM scanned_page_followers f
        LEFT JOIN scanned_pages sp ON sp.owner_key = f.owner_key AND sp.page_key = f.page_key
        WHERE {cond}
        ORDER BY f.id DESC
        LIMIT %s OFFSET %s
        """,
        tuple(params + [page_size, offset]),
    )
    items = [dict(r) for r in rows or []]
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
    }


# ==================== POSTS (job_type=POST_SCAN) ====================


@router.post("/posts/sessions")
async def create_post_scan_session(item: PostSessionInput):
    """Tạo phiên quét bài viết Page + Selenium background. 409 nếu acc BUSY."""
    account_uid = str(item.account_uid or "").strip()
    account_uids = [str(u).strip() for u in (item.account_uids or []) if str(u).strip()]
    if not account_uid and not account_uids:
        raise HTTPException(status_code=422, detail="Chưa chọn tài khoản")

    owner = _get_owner()
    page_keys = [str(k).strip() for k in (item.page_keys or []) if str(k).strip()]
    if not page_keys:
        raise HTTPException(status_code=400, detail="Cần ít nhất 1 page_key")

    post_types = item.post_types or ["all"]
    try:
        session_id = await asyncio.to_thread(
            start_post_scan_background,
            page_keys=page_keys,
            account_uid=item.account_uid,
            owner_key=owner,
            max_posts_per_page=item.max_posts_per_page,
            date_from=item.date_from,
            date_to=item.date_to,
            post_types=post_types,
            idle_timeout_s=item.idle_timeout_s,
            skip_existing=item.skip_existing,
            page_delay_s=item.page_delay_s,
            page_delay_min_s=item.page_delay_min_s,
            page_delay_max_s=item.page_delay_max_s,
            scroll_delay_s=item.scroll_delay_s,
            keep_browser=item.keep_browser,
            headless=item.headless,
            allow_direct_fallback=item.allow_direct_fallback,
            source_list_id=item.source_list_id,
            account_uids=item.account_uids,
            rotate_every=item.rotate_every,
            rotate_on_checkpoint=item.rotate_on_checkpoint,
            skip_pinned_posts=item.skip_pinned_posts,
        )
        return {
            "session_id": session_id,
            "job_type": "POST_SCAN",
            "status": "RUNNING",
            "page_keys": page_keys,
            "message": f"Phiên POST_SCAN #{session_id} đã khởi động",
            "automation_ready": True,
        }
    except AccountBusyError as busy:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "BUSY",
                "message": str(busy),
                "active_session_id": busy.active_session_id,
                "job_type": busy.job_type,
                "account_uid": busy.account_uid,
            },
        )
    except ValueError as val_err:
        raise HTTPException(status_code=422, detail=str(val_err))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Lỗi tạo phiên POST_SCAN: {exc}")


@router.post("/posts/import")
async def import_scanned_posts(item: PostImportInput):
    """Upsert batch bài viết vào scanned_posts."""
    owner = _get_owner()
    inserted = 0
    updated = 0
    for row in item.items:
        page_key = (row.page_key or "").strip()
        post_url = (row.post_url or "").strip()
        post_key = normalize_post_key(row.post_key or post_url)
        if not page_key or not post_key or not post_url:
            continue
        try:
            res = db.fetch_one(
                """
                INSERT INTO scanned_posts (
                    owner_key, page_key, post_key, post_url, published_at, published_text,
                    content, post_type, reaction_count, comment_count, share_count,
                    is_pinned, first_session_id, last_session_id, created_at, updated_at
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW()
                )
                ON CONFLICT (owner_key, page_key, post_key) DO UPDATE
                SET post_url = EXCLUDED.post_url,
                    content = COALESCE(EXCLUDED.content, scanned_posts.content),
                    post_type = COALESCE(EXCLUDED.post_type, scanned_posts.post_type),
                    reaction_count = GREATEST(scanned_posts.reaction_count, EXCLUDED.reaction_count),
                    comment_count = GREATEST(scanned_posts.comment_count, EXCLUDED.comment_count),
                    share_count = GREATEST(scanned_posts.share_count, EXCLUDED.share_count),
                    published_at = COALESCE(EXCLUDED.published_at, scanned_posts.published_at),
                    published_text = COALESCE(EXCLUDED.published_text, scanned_posts.published_text),
                    last_session_id = COALESCE(EXCLUDED.last_session_id, scanned_posts.last_session_id),
                    updated_at = NOW()
                RETURNING (xmax = 0) AS is_new
                """,
                (
                    owner,
                    page_key,
                    post_key,
                    post_url,
                    row.published_at or None,
                    row.published_text,
                    row.content,
                    row.post_type,
                    int(row.reaction_count or 0),
                    int(row.comment_count or 0),
                    int(row.share_count or 0),
                    bool(row.is_pinned),
                    item.session_id,
                    item.session_id,
                ),
            )
            if res and res.get("is_new"):
                inserted += 1
            else:
                updated += 1
        except Exception as exc:
            logger.warning(f"[PageScanner] import post fail: {exc}")
            try:
                db.execute(
                    """
                    INSERT INTO scanned_posts (
                        owner_key, page_key, post_key, post_url, published_text,
                        content, post_type, reaction_count, comment_count, share_count,
                        is_pinned, first_session_id, last_session_id, created_at, updated_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())
                    ON CONFLICT (owner_key, page_key, post_key) DO UPDATE
                    SET content = COALESCE(EXCLUDED.content, scanned_posts.content),
                        last_session_id = COALESCE(EXCLUDED.last_session_id, scanned_posts.last_session_id),
                        updated_at = NOW()
                    """,
                    (
                        owner,
                        page_key,
                        post_key,
                        post_url,
                        row.published_text,
                        row.content,
                        row.post_type,
                        int(row.reaction_count or 0),
                        int(row.comment_count or 0),
                        int(row.share_count or 0),
                        bool(row.is_pinned),
                        item.session_id,
                        item.session_id,
                    ),
                )
                updated += 1
            except Exception as exc2:
                logger.warning(f"[PageScanner] import post fallback: {exc2}")

    if item.session_id:
        append_session_log(
            item.session_id,
            f"Import posts: +{inserted} mới · {updated} cập nhật",
            "success",
        )
    return {"inserted": inserted, "updated": updated, "total": inserted + updated}


@router.get("/posts/session-pages")
async def list_session_post_pages(session_id: int = Query(..., ge=1)):
    """Số bài viết theo từng Page của 1 phiên POST_SCAN (cột trái kết quả quét)."""
    owner = _get_owner()
    rows = db.fetch_all(
        """
        SELECT t.page_key, COUNT(*)::int AS post_count, MAX(t.updated_at) AS last_post_at,
               (SELECT sp.page_name FROM scanned_pages sp
                WHERE sp.owner_key = t.owner_key AND sp.page_key = t.page_key LIMIT 1) AS page_name
        FROM scanned_posts t
        WHERE t.owner_key = %s AND t.last_session_id = %s
        GROUP BY t.owner_key, t.page_key
        """,
        (owner, session_id),
    )
    items = rows or []
    return {"items": items, "total_posts": sum(int(r.get("post_count") or 0) for r in items)}


@router.get("/followers/session-pages")
async def list_session_follower_pages(session_id: int = Query(..., ge=1)):
    """Số UID theo từng Page của 1 phiên FOLLOW (cột trái kết quả quét)."""
    owner = _get_owner()
    rows = db.fetch_all(
        """
        SELECT t.page_key, COUNT(*)::int AS uid_count, MAX(t.updated_at) AS last_follower_at,
               (SELECT sp.page_name FROM scanned_pages sp
                WHERE sp.owner_key = t.owner_key AND sp.page_key = t.page_key LIMIT 1) AS page_name
        FROM scanned_page_followers t
        WHERE t.owner_key = %s AND t.last_session_id = %s
        GROUP BY t.owner_key, t.page_key
        """,
        (owner, session_id),
    )
    items = rows or []
    return {"items": items, "total_uids": sum(int(r.get("uid_count") or 0) for r in items)}


@router.get("/posts/pages")
async def list_pages_with_posts():
    """
    GET /api/page-scanner/posts/pages
    Sidebar DS bài viết: page có bài đã quét + số bài.
    """
    owner = _get_owner()
    rows = db.fetch_all(
        """
        SELECT
            p.page_key,
            COALESCE(sp.page_name, p.page_key) AS page_name,
            sp.page_url,
            sp.avatar_url,
            COUNT(*)::int AS post_count,
            MAX(p.updated_at) AS last_post_at
        FROM scanned_posts p
        LEFT JOIN scanned_pages sp
          ON sp.owner_key = p.owner_key AND sp.page_key = p.page_key
        WHERE p.owner_key = %s
        GROUP BY p.page_key, sp.page_name, sp.page_url, sp.avatar_url
        ORDER BY MAX(p.updated_at) DESC NULLS LAST, COUNT(*) DESC
        """,
        (owner,),
    )
    items = []
    total_posts = 0
    for r in rows or []:
        pc = int(r.get("post_count") or 0)
        total_posts += pc
        items.append(
            {
                "page_key": r.get("page_key"),
                "page_name": r.get("page_name"),
                "page_url": r.get("page_url"),
                "avatar_url": r.get("avatar_url"),
                "post_count": pc,
                "last_post_at": r.get("last_post_at"),
            }
        )
    return {"items": items, "total": len(items), "total_posts": total_posts}


@router.get("/posts")
async def list_scanned_posts(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=1000),
    page_key: Optional[str] = Query(None),
    keyword: Optional[str] = Query(None),
    session_id: Optional[int] = Query(None),
    days: Optional[int] = Query(None, ge=1, le=3650, description="Lọc bài trong N ngày gần nhất"),
    min_reactions: Optional[int] = Query(None, ge=0),
    min_comments: Optional[int] = Query(None, ge=0),
    min_shares: Optional[int] = Query(None, ge=0),
    sort_by: str = Query("newest", description="newest | likes | comments"),
):
    """Danh sách bài viết đã lưu (DS bài viết page)."""
    owner = _get_owner()
    order_sql = {
        "likes": "COALESCE(p.reaction_count, 0) DESC, p.id DESC",
        "comments": "COALESCE(p.comment_count, 0) DESC, p.id DESC",
    }.get(str(sort_by or "").lower(), "COALESCE(p.published_at, p.created_at) DESC NULLS LAST, p.id DESC")
    offset = (page - 1) * page_size
    params: List[Any] = [owner]
    where = ["p.owner_key = %s"]
    if page_key:
        where.append("p.page_key = %s")
        params.append(page_key.strip())
    if session_id:
        where.append("p.last_session_id = %s")
        params.append(int(session_id))
    if keyword:
        where.append(
            "(COALESCE(p.content,'') ILIKE %s OR p.post_url ILIKE %s OR p.page_key ILIKE %s)"
        )
        kw = f"%{keyword.strip()}%"
        params.extend([kw, kw, kw])
    if days:
        where.append(
            "(p.published_at >= NOW() - (%s || ' days')::interval"
            " OR (p.published_at IS NULL AND p.created_at >= NOW() - (%s || ' days')::interval))"
        )
        params.extend([str(int(days)), str(int(days))])
    if min_reactions is not None:
        where.append("COALESCE(p.reaction_count, 0) >= %s")
        params.append(int(min_reactions))
    if min_comments is not None:
        where.append("COALESCE(p.comment_count, 0) >= %s")
        params.append(int(min_comments))
    if min_shares is not None:
        where.append("COALESCE(p.share_count, 0) >= %s")
        params.append(int(min_shares))
    cond = " AND ".join(where)
    count_row = db.fetch_one(
        f"SELECT COUNT(*) AS total FROM scanned_posts p WHERE {cond}",
        tuple(params),
    )
    total = int(count_row["total"]) if count_row else 0
    rows = db.fetch_all(
        f"""
        SELECT p.*, sp.page_name, sp.page_url AS source_page_url, sp.avatar_url
        FROM scanned_posts p
        LEFT JOIN scanned_pages sp ON sp.owner_key = p.owner_key AND sp.page_key = p.page_key
        WHERE {cond}
        ORDER BY {order_sql}
        LIMIT %s OFFSET %s
        """,
        tuple(params + [page_size, offset]),
    )
    return {
        "items": rows or [],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.post("/source/resolve-pages")
async def resolve_page_keys_from_links(item: ParseInput):
    """Chuẩn hoá link dán → page_key (dùng picker nguồn mục 2/3)."""
    owner = _get_owner()
    parsed = parse_page_file_content(
        item.content,
        filter_existing=item.filter_existing,
        owner_key=owner if item.filter_existing else None,
    )
    return parsed


class DeletePagesInput(BaseModel):
    page_keys: List[str] = Field(default_factory=list)


class DeletePostsInput(BaseModel):
    post_ids: List[Any] = Field(default_factory=list)


class DeleteFollowersInput(BaseModel):
    follower_ids: List[int] = Field(default_factory=list)
    page_key: Optional[str] = Field(None, max_length=255)  # xoá toàn bộ followers đã quét của 1 page


@router.get("/followers/pages")
async def list_pages_with_followers():
    """Sidebar DS followers: page có followers đã quét + số UID."""
    owner = _get_owner()
    rows = db.fetch_all(
        """
        SELECT
            f.page_key,
            sp.page_key AS store_page_key,
            sp.page_name,
            sp.page_url,
            sp.avatar_url,
            sp.follower_count,
            COUNT(*)::int AS scanned_uid_count,
            MAX(f.updated_at) AS last_follower_at
        FROM scanned_page_followers f
        LEFT JOIN scanned_pages sp
          ON sp.owner_key = f.owner_key AND sp.page_key = f.page_key
        WHERE f.owner_key = %s
        GROUP BY f.page_key, sp.page_key, sp.page_name, sp.page_url, sp.avatar_url, sp.follower_count
        ORDER BY MAX(f.updated_at) DESC NULLS LAST, COUNT(*) DESC
        """,
        (owner,),
    )
    items = []
    total_uids = 0
    for r in rows or []:
        cnt = int(r.get("scanned_uid_count") or 0)
        total_uids += cnt
        page_key = str(r.get("page_key") or "")
        # Page đã bị xoá khỏi DS page (followers vẫn giữ) → không còn tên: hiện slug / ID thay cho "user:xxx"
        in_store = bool(r.get("store_page_key"))
        slug = page_key.split(":", 1)[1] if ":" in page_key else page_key
        page_url = r.get("page_url")
        if not page_url and slug:
            page_url = (
                f"https://www.facebook.com/profile.php?id={slug}" if slug.isdigit()
                else f"https://www.facebook.com/{slug}"
            )
        items.append(
            {
                "page_key": page_key,
                "page_name": r.get("page_name") or slug or page_key,
                "page_url": page_url,
                "in_store": in_store,
                "avatar_url": r.get("avatar_url"),
                "follower_count": r.get("follower_count"),
                "scanned_uid_count": cnt,
                "last_follower_at": r.get("last_follower_at"),
            }
        )
    return {"items": items, "total": len(items), "total_uids": total_uids}


def _delete_returning(sql: str, params: tuple, what: str) -> int:
    """Xóa theo lô; trả số dòng THỰC SỰ bị xóa. Lỗi DB → 500 (không báo thành công giả)."""
    try:
        rows = db.fetch_all(sql, params)
    except Exception as exc:
        logger.error(f"[PageScanner] delete {what} fail: {exc}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Không xóa được {what}: {exc}")
    return len(rows or [])


@router.delete("/pages")
async def delete_scanned_pages(item: DeletePagesInput):
    """Xóa hàng loạt page khỏi kho scanned_pages (đúng owner)."""
    owner = _get_owner()
    keys = list(dict.fromkeys(str(k).strip() for k in (item.page_keys or []) if str(k).strip()))
    if not keys:
        return {"deleted": 0, "requested": 0}
    deleted = _delete_returning(
        "DELETE FROM scanned_pages WHERE owner_key = %s AND page_key = ANY(%s) RETURNING page_key",
        (owner, keys),
        "page",
    )
    try:
        db.execute(
            "DELETE FROM page_list_category_pages WHERE owner_key = %s AND page_key = ANY(%s)",
            (owner, keys),
        )
    except Exception as exc:  # page đã xoá khỏi kho; mục danh mục mồ côi không hiện (JOIN) nên chỉ log
        logger.warning(f"[PageScanner] dọn danh mục page sau khi xoá page lỗi: {exc}")
    return {"deleted": deleted, "requested": len(keys)}


@router.delete("/posts")
async def delete_scanned_posts(item: DeletePostsInput):
    """Xóa bài viết đã quét theo id (số) hoặc post_key."""
    owner = _get_owner()
    raw = [str(x).strip() for x in (item.post_ids or []) if str(x).strip()]
    ids = sorted({int(x) for x in raw if x.isdigit()})
    keys = sorted({x for x in raw if not x.isdigit()})
    if not ids and not keys:
        return {"deleted": 0, "requested": 0}
    deleted = _delete_returning(
        """
        DELETE FROM scanned_posts
        WHERE owner_key = %s AND (id = ANY(%s) OR post_key = ANY(%s))
        RETURNING id
        """,
        (owner, ids, keys),
        "bài viết",
    )
    return {"deleted": deleted, "requested": len(raw)}


@router.delete("/followers")
async def delete_scanned_followers(item: DeleteFollowersInput):
    """Xóa followers đã quét theo id, hoặc toàn bộ followers của 1 page (page_key) — đúng owner.
    Page vẫn giữ trong kho Danh sách page; follower bị xoá tự rời khỏi các danh mục follower."""
    owner = _get_owner()
    page_key = (item.page_key or "").strip()
    if page_key:
        deleted = _delete_returning(
            "DELETE FROM scanned_page_followers WHERE owner_key = %s AND page_key = %s RETURNING id",
            (owner, page_key),
            "followers",
        )
        return {"deleted": deleted, "requested": deleted, "page_key": page_key}
    ids = sorted({int(f) for f in (item.follower_ids or [])})
    if not ids:
        return {"deleted": 0, "requested": 0}
    deleted = _delete_returning(
        "DELETE FROM scanned_page_followers WHERE owner_key = %s AND id = ANY(%s) RETURNING id",
        (owner, ids),
        "followers",
    )
    return {"deleted": deleted, "requested": len(ids)}


# ── DANH MỤC PAGE ĐÃ LƯU ("Lưu vào danh sách page chung") ──
# Viết `def` (không async): FastAPI chạy trong threadpool nên truy vấn DB không chặn event loop.

_LIST_COLOR = r"^#[0-9A-Fa-f]{6}$"


class PageListCreateInput(BaseModel):
    name: str = Field(..., max_length=255)
    color: Optional[str] = Field(None, pattern=_LIST_COLOR)


class PageListSaveInput(BaseModel):
    category_id: Optional[int] = None
    category_name: Optional[str] = Field(None, max_length=255)
    source_category_id: Optional[int] = None  # != None → chuyển thật (thêm vào đích & gỡ khỏi nguồn)
    page_keys: List[str] = Field(default_factory=list)
    deduplicate: bool = True
    color: Optional[str] = Field(None, pattern=_LIST_COLOR)  # chỉ dùng khi tạo mới theo tên
    exclusive: bool = False  # True → "chuyển hẳn": gỡ page khỏi mọi danh mục khác, chỉ còn ở danh mục đích


class PageKeysInput(BaseModel):
    page_keys: List[str] = Field(default_factory=list)


# Chỉ đếm page còn trong kho (page đã xoá khỏi scanned_pages thì không tính)
_PAGE_LIST_COUNT_SQL = """
    SELECT COUNT(*) FROM page_list_category_pages cp
    JOIN scanned_pages sp ON sp.owner_key = cp.owner_key AND sp.page_key = cp.page_key
    WHERE cp.category_id = c.id
"""


def _clean_list_name(name: Any) -> str:
    return " ".join(str(name or "").split())[:255]


def _find_or_create_page_list(cur, owner: str, name: str, color: Optional[str] = None) -> tuple:
    """(danh mục {id, name, color}, created) — tên so khớp không phân biệt hoa thường."""
    find_sql = "SELECT id, name, color FROM page_list_categories WHERE owner_key = %s AND LOWER(name) = LOWER(%s)"
    cur.execute(find_sql, (owner, name))
    row = cur.fetchone()
    if row:
        return dict(row), False
    cur.execute(
        "INSERT INTO page_list_categories (owner_key, name, color) VALUES (%s, %s, %s)"
        " ON CONFLICT DO NOTHING RETURNING id, name, color",
        (owner, name, color),
    )
    row = cur.fetchone()
    if row:
        return dict(row), True
    cur.execute(find_sql, (owner, name))  # vừa bị tạo song song
    return dict(cur.fetchone()), False


@router.get("/page-lists")
def list_page_lists():
    """Danh mục page đã lưu của owner + số page hiện có."""
    owner = _get_owner()
    rows = db.fetch_all(
        f"""
        SELECT c.id, c.name, c.color, c.created_at, c.updated_at, ({_PAGE_LIST_COUNT_SQL}) AS page_count
        FROM page_list_categories c
        WHERE c.owner_key = %s
        ORDER BY c.updated_at DESC, c.id DESC
        """,
        (owner,),
    ) or []
    for r in rows:
        r["page_count"] = int(r.get("page_count") or 0)
    return {"items": rows}


@router.post("/page-lists/memberships")
def page_list_memberships(item: PageKeysInput):
    """Các danh mục đang chứa những page này → cảnh báo trùng trước khi lưu / chuyển (giống danh mục profile)."""
    owner = _get_owner()
    keys = list(dict.fromkeys(str(k).strip() for k in (item.page_keys or []) if str(k).strip()))
    if not keys:
        return {"items": []}
    rows = db.fetch_all(
        """
        SELECT c.id, c.name, c.color, ARRAY_AGG(cp.page_key ORDER BY cp.page_key) AS page_keys
        FROM page_list_category_pages cp
        JOIN page_list_categories c ON c.id = cp.category_id AND c.owner_key = cp.owner_key
        JOIN scanned_pages sp ON sp.owner_key = cp.owner_key AND sp.page_key = cp.page_key
        WHERE cp.owner_key = %s AND cp.page_key = ANY(%s)
        GROUP BY c.id, c.name, c.color
        ORDER BY COUNT(*) DESC, c.name
        """,
        (owner, keys),
    ) or []
    return {"items": [{**dict(r), "page_keys": [str(x) for x in (r.get("page_keys") or [])]} for r in rows]}


@router.post("/page-lists")
def create_page_list(item: PageListCreateInput):
    """Tạo danh mục (trùng tên → trả danh mục cũ)."""
    owner = _get_owner()
    name = _clean_list_name(item.name)
    if not name:
        raise HTTPException(status_code=422, detail="Tên danh mục không được để trống.")
    with db.session() as cur:
        cat, created = _find_or_create_page_list(cur, owner, name, item.color)
    return {**cat, "created": created}


@router.delete("/page-lists/{list_id}")
def delete_page_list(list_id: int):
    """Xoá danh mục (các page trong kho vẫn giữ nguyên)."""
    owner = _get_owner()
    row = db.fetch_one(
        "DELETE FROM page_list_categories WHERE owner_key = %s AND id = %s RETURNING id, name",
        (owner, list_id),
    )
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy danh mục.")
    return {"deleted": True, **row}


@router.post("/page-lists/save")
def save_pages_to_list(item: PageListSaveInput):
    """
    Lưu hoặc chuyển page (theo page_key trong kho scanned_pages) vào danh mục có sẵn (category_id)
    hoặc theo tên (chưa có thì tạo). Nếu có source_category_id thì gỡ các page đó khỏi đúng
    danh mục nguồn trong cùng transaction (chuyển danh mục thật, không đụng các danh mục khác).
    """
    owner = _get_owner()
    keys = list(dict.fromkeys(str(k).strip() for k in (item.page_keys or []) if str(k).strip()))
    if not keys:
        raise HTTPException(status_code=422, detail="Chưa có page nào để lưu.")
    name = _clean_list_name(item.category_name)
    if item.category_id is None and not name:
        raise HTTPException(status_code=422, detail="Vui lòng chọn hoặc nhập tên danh mục.")

    conflict_sql = "DO NOTHING" if item.deduplicate else "DO UPDATE SET added_at = NOW()"
    source_cat = None
    source_page_count = None
    removed_from_source = 0
    with db.session() as cur:
        if item.category_id is not None:
            cur.execute(
                "SELECT id, name FROM page_list_categories WHERE owner_key = %s AND id = %s",
                (owner, item.category_id),
            )
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Không tìm thấy danh mục.")
            cat, created = dict(row), False
        else:
            cat, created = _find_or_create_page_list(cur, owner, name, item.color)

        if item.source_category_id is not None:
            cur.execute(
                "SELECT id, name FROM page_list_categories WHERE owner_key = %s AND id = %s",
                (owner, item.source_category_id),
            )
            src_row = cur.fetchone()
            if not src_row:
                raise HTTPException(status_code=404, detail="Không tìm thấy danh mục nguồn.")
            source_cat = dict(src_row)
            if source_cat["id"] == cat["id"]:
                raise HTTPException(status_code=422, detail="Danh mục đích trùng với danh mục hiện tại.")

        cur.execute(
            f"""
            WITH found AS (
                SELECT page_key FROM scanned_pages WHERE owner_key = %s AND page_key = ANY(%s)
            ), ins AS (
                INSERT INTO page_list_category_pages (category_id, owner_key, page_key)
                SELECT %s, %s, page_key FROM found
                ON CONFLICT (category_id, page_key) {conflict_sql}
                RETURNING (xmax = 0) AS inserted
            )
            SELECT (SELECT COUNT(*) FROM found) AS found,
                   (SELECT COUNT(*) FROM ins WHERE inserted) AS added
            """,
            (owner, keys, cat["id"], owner),
        )
        stats = cur.fetchone() or {}

        if source_cat is not None:
            cur.execute(
                """
                DELETE FROM page_list_category_pages cp
                USING scanned_pages sp
                WHERE cp.owner_key = %s
                  AND cp.category_id = %s
                  AND cp.page_key = ANY(%s)
                  AND sp.owner_key = cp.owner_key
                  AND sp.page_key = cp.page_key
                RETURNING cp.page_key
                """,
                (owner, source_cat["id"], keys),
            )
            removed_from_source = len(cur.fetchall() or [])
            cur.execute(
                f"UPDATE page_list_categories c SET updated_at = NOW() WHERE c.id = %s"
                f" RETURNING ({_PAGE_LIST_COUNT_SQL}) AS page_count",
                (source_cat["id"],),
            )
            src_count_row = cur.fetchone() or {}
            source_page_count = int(src_count_row.get("page_count") or 0)

        removed_others = 0
        if item.exclusive:
            cur.execute(
                "DELETE FROM page_list_category_pages WHERE owner_key = %s AND page_key = ANY(%s)"
                " AND category_id <> %s RETURNING category_id",
                (owner, keys, cat["id"]),
            )
            touched = {int(r["category_id"]) for r in (cur.fetchall() or [])}
            removed_others = len(touched)
            for cid in touched:
                cur.execute("UPDATE page_list_categories SET updated_at = NOW() WHERE id = %s", (cid,))

        cur.execute(
            f"UPDATE page_list_categories c SET updated_at = NOW() WHERE c.id = %s"
            f" RETURNING ({_PAGE_LIST_COUNT_SQL}) AS page_count",
            (cat["id"],),
        )
        count_row = cur.fetchone() or {}

    found = int(stats.get("found") or 0)
    added = int(stats.get("added") or 0)
    existing = found - added
    not_found = len(keys) - found
    if source_cat is not None:
        moved = removed_from_source if removed_from_source > 0 else added
        parts = [f"Đã chuyển {moved} page từ \"{source_cat['name']}\" sang \"{cat['name']}\""]
        if existing and moved > 0:
            parts.append(f"{existing} page đã có sẵn ở \"{cat['name']}\"")
        if not_found:
            parts.append(f"{not_found} page chưa có trong kho")
    else:
        moved = 0
        parts = [f"Đã lưu {added} page vào danh mục \"{cat['name']}\""]
        if existing:
            parts.append(f"bỏ qua {existing} page đã có" if item.deduplicate else f"cập nhật {existing} page đã có")
        if not_found:
            parts.append(f"{not_found} page chưa có trong kho")
    if item.exclusive and removed_others:
        parts.append(f"đã gỡ khỏi {removed_others} danh mục khác")
    return {
        "category": {**cat, "page_count": int(count_row.get("page_count") or 0)},
        "source_category": (
            {**source_cat, "page_count": source_page_count} if source_cat is not None else None
        ),
        "created": created,
        "added": added,
        "moved": moved,
        "skipped_existing": existing,
        "not_found": not_found,
        "message": " · ".join(parts) + ".",
    }


# ── DANH MỤC FOLLOWER ĐÃ LƯU (giống danh mục page; gắn theo id dòng scanned_page_followers) ──


class FollowerListSaveInput(BaseModel):
    category_id: Optional[int] = None
    category_name: Optional[str] = Field(None, max_length=255)
    source_category_id: Optional[int] = None  # != None → chuyển thật (thêm vào đích & gỡ khỏi nguồn)
    follower_ids: List[int] = Field(default_factory=list)
    deduplicate: bool = True
    color: Optional[str] = Field(None, pattern=_LIST_COLOR)
    exclusive: bool = False  # True → "chuyển hẳn": gỡ follower khỏi mọi danh mục khác, chỉ còn ở danh mục đích


class FollowerIdsInput(BaseModel):
    follower_ids: List[int] = Field(default_factory=list)


_FOLLOWER_LIST_COUNT_SQL = "SELECT COUNT(*) FROM follower_list_category_items ci WHERE ci.category_id = c.id"


def _find_or_create_follower_list(cur, owner: str, name: str, color: Optional[str] = None) -> tuple:
    find_sql = "SELECT id, name, color FROM follower_list_categories WHERE owner_key = %s AND LOWER(name) = LOWER(%s)"
    cur.execute(find_sql, (owner, name))
    row = cur.fetchone()
    if row:
        return dict(row), False
    cur.execute(
        "INSERT INTO follower_list_categories (owner_key, name, color) VALUES (%s, %s, %s)"
        " ON CONFLICT DO NOTHING RETURNING id, name, color",
        (owner, name, color),
    )
    row = cur.fetchone()
    if row:
        return dict(row), True
    cur.execute(find_sql, (owner, name))  # vừa bị tạo song song
    return dict(cur.fetchone()), False


def _get_follower_list(cur, owner: str, list_id: int, missing: str) -> dict:
    cur.execute("SELECT id, name, color FROM follower_list_categories WHERE owner_key = %s AND id = %s", (owner, list_id))
    row = cur.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=missing)
    return dict(row)


def _touch_follower_list(cur, list_id: int) -> int:
    cur.execute(
        f"UPDATE follower_list_categories c SET updated_at = NOW() WHERE c.id = %s"
        f" RETURNING ({_FOLLOWER_LIST_COUNT_SQL}) AS item_count",
        (list_id,),
    )
    return int((cur.fetchone() or {}).get("item_count") or 0)


@router.get("/follower-lists")
def list_follower_lists():
    """Danh mục follower của owner + số follower mỗi danh mục + số follower chưa có danh mục."""
    owner = _get_owner()
    rows = db.fetch_all(
        f"""
        SELECT c.id, c.name, c.color, c.created_at, c.updated_at, ({_FOLLOWER_LIST_COUNT_SQL}) AS item_count
        FROM follower_list_categories c
        WHERE c.owner_key = %s
        ORDER BY c.updated_at DESC, c.id DESC
        """,
        (owner,),
    ) or []
    for r in rows:
        r["item_count"] = int(r.get("item_count") or 0)
    unlisted = db.fetch_one(
        """
        SELECT COUNT(*) AS n FROM scanned_page_followers f
        WHERE f.owner_key = %s
          AND NOT EXISTS (SELECT 1 FROM follower_list_category_items ci WHERE ci.follower_id = f.id AND ci.owner_key = f.owner_key)
        """,
        (owner,),
    ) or {}
    return {"items": rows, "unlisted_count": int(unlisted.get("n") or 0)}


@router.post("/follower-lists/memberships")
def follower_list_memberships(item: FollowerIdsInput):
    """Các danh mục đang chứa những follower này → cảnh báo trùng trước khi lưu / chuyển."""
    owner = _get_owner()
    ids = sorted({int(i) for i in (item.follower_ids or [])})
    if not ids:
        return {"items": []}
    rows = db.fetch_all(
        """
        SELECT c.id, c.name, c.color, ARRAY_AGG(ci.follower_id ORDER BY ci.follower_id) AS follower_ids
        FROM follower_list_category_items ci
        JOIN follower_list_categories c ON c.id = ci.category_id AND c.owner_key = ci.owner_key
        WHERE ci.owner_key = %s AND ci.follower_id = ANY(%s)
        GROUP BY c.id, c.name, c.color
        ORDER BY COUNT(*) DESC, c.name
        """,
        (owner, ids),
    ) or []
    return {"items": [{**dict(r), "follower_ids": [int(x) for x in (r.get("follower_ids") or [])]} for r in rows]}


@router.post("/follower-lists")
def create_follower_list(item: PageListCreateInput):
    """Tạo danh mục follower (trùng tên → trả danh mục cũ)."""
    owner = _get_owner()
    name = _clean_list_name(item.name)
    if not name:
        raise HTTPException(status_code=422, detail="Tên danh mục không được để trống.")
    with db.session() as cur:
        cat, created = _find_or_create_follower_list(cur, owner, name, item.color)
    return {**cat, "created": created}


@router.delete("/follower-lists/{list_id}")
def delete_follower_list(list_id: int):
    """Xoá danh mục follower (follower trong kho vẫn giữ nguyên)."""
    owner = _get_owner()
    row = db.fetch_one(
        "DELETE FROM follower_list_categories WHERE owner_key = %s AND id = %s RETURNING id, name",
        (owner, list_id),
    )
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy danh mục.")
    return {"deleted": True, **row}


@router.post("/follower-lists/save")
def save_followers_to_list(item: FollowerListSaveInput):
    """Lưu / chuyển follower (theo id) vào danh mục; có source_category_id thì gỡ khỏi đúng danh mục nguồn."""
    owner = _get_owner()
    ids = sorted({int(i) for i in (item.follower_ids or [])})
    if not ids:
        raise HTTPException(status_code=422, detail="Chưa có follower nào để lưu.")
    name = _clean_list_name(item.category_name)
    if item.category_id is None and not name:
        raise HTTPException(status_code=422, detail="Vui lòng chọn hoặc nhập tên danh mục.")

    conflict_sql = "DO NOTHING" if item.deduplicate else "DO UPDATE SET added_at = NOW()"
    source_cat = None
    source_count = None
    removed = 0
    with db.session() as cur:
        if item.category_id is not None:
            cat, created = _get_follower_list(cur, owner, item.category_id, "Không tìm thấy danh mục."), False
        else:
            cat, created = _find_or_create_follower_list(cur, owner, name, item.color)
        if item.source_category_id is not None:
            source_cat = _get_follower_list(cur, owner, item.source_category_id, "Không tìm thấy danh mục nguồn.")
            if source_cat["id"] == cat["id"]:
                raise HTTPException(status_code=422, detail="Danh mục đích trùng với danh mục hiện tại.")

        cur.execute(
            f"""
            WITH found AS (
                SELECT id FROM scanned_page_followers WHERE owner_key = %s AND id = ANY(%s)
            ), ins AS (
                INSERT INTO follower_list_category_items (category_id, owner_key, follower_id)
                SELECT %s, %s, id FROM found
                ON CONFLICT (category_id, follower_id) {conflict_sql}
                RETURNING (xmax = 0) AS inserted
            )
            SELECT (SELECT COUNT(*) FROM found) AS found,
                   (SELECT COUNT(*) FROM ins WHERE inserted) AS added
            """,
            (owner, ids, cat["id"], owner),
        )
        stats = cur.fetchone() or {}

        if source_cat is not None:
            cur.execute(
                "DELETE FROM follower_list_category_items WHERE owner_key = %s AND category_id = %s"
                " AND follower_id = ANY(%s) RETURNING follower_id",
                (owner, source_cat["id"], ids),
            )
            removed = len(cur.fetchall() or [])
            source_count = _touch_follower_list(cur, source_cat["id"])
        removed_others = 0
        if item.exclusive:
            cur.execute(
                "DELETE FROM follower_list_category_items WHERE owner_key = %s AND follower_id = ANY(%s)"
                " AND category_id <> %s RETURNING category_id",
                (owner, ids, cat["id"]),
            )
            touched = {int(r["category_id"]) for r in (cur.fetchall() or [])}
            removed_others = len(touched)
            for cid in touched:
                _touch_follower_list(cur, cid)
        count = _touch_follower_list(cur, cat["id"])

    found = int(stats.get("found") or 0)
    added = int(stats.get("added") or 0)
    existing = found - added
    not_found = len(ids) - found
    if source_cat is not None:
        moved = removed if removed > 0 else added
        parts = [f"Đã chuyển {moved} follower từ \"{source_cat['name']}\" sang \"{cat['name']}\""]
        if existing and moved > 0:
            parts.append(f"{existing} follower đã có sẵn ở \"{cat['name']}\"")
    else:
        moved = 0
        parts = [f"Đã lưu {added} follower vào danh mục \"{cat['name']}\""]
        if existing:
            parts.append(f"bỏ qua {existing} follower đã có" if item.deduplicate else f"cập nhật {existing} follower đã có")
    if item.exclusive and removed_others:
        parts.append(f"đã gỡ khỏi {removed_others} danh mục khác")
    if not_found:
        parts.append(f"{not_found} follower không còn trong kho")
    return {
        "category": {**cat, "item_count": count},
        "source_category": ({**source_cat, "item_count": source_count} if source_cat is not None else None),
        "created": created,
        "added": added,
        "moved": moved,
        "skipped_existing": existing,
        "not_found": not_found,
        "message": " · ".join(parts) + ".",
    }


class ListUpdateInput(BaseModel):
    name: Optional[str] = Field(None, max_length=255)
    color: Optional[str] = Field(None, pattern=_LIST_COLOR)


def _update_list(table: str, list_id: int, item: ListUpdateInput) -> dict:
    """Đổi tên / màu danh mục (page hoặc follower). Trùng tên với danh mục khác → 409."""
    owner = _get_owner()
    sets, params = [], []
    if item.name is not None:
        name = _clean_list_name(item.name)
        if not name:
            raise HTTPException(status_code=422, detail="Tên danh mục không được để trống.")
        dup = db.fetch_one(
            f"SELECT id FROM {table} WHERE owner_key = %s AND LOWER(name) = LOWER(%s) AND id <> %s",
            (owner, name, list_id),
        )
        if dup:
            raise HTTPException(status_code=409, detail=f"Đã có danh mục \"{name}\".")
        sets.append("name = %s")
        params.append(name)
    if item.color is not None:
        sets.append("color = %s")
        params.append(item.color)
    if not sets:
        raise HTTPException(status_code=422, detail="Không có gì để cập nhật.")
    row = db.fetch_one(
        f"UPDATE {table} SET {', '.join(sets)}, updated_at = NOW() WHERE owner_key = %s AND id = %s"
        " RETURNING id, name, color",
        tuple(params + [owner, list_id]),
    )
    if not row:
        raise HTTPException(status_code=404, detail="Không tìm thấy danh mục.")
    return dict(row)


@router.patch("/page-lists/{list_id}")
def update_page_list(list_id: int, item: ListUpdateInput):
    """Sửa tên / màu danh mục page."""
    return _update_list("page_list_categories", list_id, item)


@router.patch("/follower-lists/{list_id}")
def update_follower_list(list_id: int, item: ListUpdateInput):
    """Sửa tên / màu danh mục follower."""
    return _update_list("follower_list_categories", list_id, item)
