import os
import time
import math
import requests
from fastapi import APIRouter, Depends, HTTPException, status, Request, Query
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session
from sqlalchemy import text
from typing import List, Optional, Dict, Union
from modules.module_06_omnichannel_chat.database import get_db, SessionLocal
from modules.module_06_omnichannel_chat.config import settings
from modules.module_06_omnichannel_chat.schemas import PageOut, TokenInput, AccountSyncInput, SyncByTokenResponse, PaginatedPagesOut
from modules.module_06_omnichannel_chat.repositories import PageRepository, AccountRepository
from modules.module_06_omnichannel_chat.services import FacebookSyncService, FacebookAuthError, FacebookAPIError
from modules.module_06_omnichannel_chat.services.sync_service import sync_executor
from modules.module_06_omnichannel_chat.models import Page, Account, SystemUser
from modules.module_06_omnichannel_chat.auth import get_current_user_optional

router = APIRouter(prefix="/api/facebook", tags=["Pages"])

_last_synced_pages: Dict[str, float] = {}
_last_synced_accounts: Dict[str, float] = {}

def resolve_current_user_id(request: Request, current_user: Optional[SystemUser] = None) -> Optional[str]:
    """Xác định user_id đang đăng nhập từ nhiều nguồn (Header, Cookie, Token, SessionUser)."""
    # 1. Header do Next.js gửi qua axios interceptor
    user_id = request.headers.get("x-auth-user-id") or request.headers.get("x-user-id")
    if user_id and user_id.strip():
        return user_id.strip()

    # 2. Token phiên đăng nhập của module_auth (Authorization Header hoặc Cookie)
    auth_header = request.headers.get("Authorization")
    user_client = request.headers.get("x-auth-client") == "user"
    cookie_token = request.cookies.get("fb_user_access") or (None if user_client else request.cookies.get("fb_access"))
    if (auth_header and auth_header.strip()) or cookie_token:
        try:
            from modules.module_auth.service import bearer_user
            auth_user = bearer_user(auth_header, require_session=False, request=request)
            if auth_user and auth_user.get("id") is not None:
                return str(auth_user["id"])
        except Exception:
            pass

    # 3. SystemUser từ get_current_user_optional (nếu có)
    if current_user and hasattr(current_user, "id") and not hasattr(current_user, "dependency") and current_user.id:
        return str(current_user.id)

    # 4. Query params user_id (nếu có)
    q_user = request.query_params.get("user_id")
    if q_user and q_user.strip():
        return q_user.strip()

    return None

@router.get("/status")
def get_chat_status(
    request: Request,
    db: Session = Depends(get_db),
    current_user: Optional[SystemUser] = Depends(get_current_user_optional)
):
    """Kiểm tra xem Module 2 của user đã import tài khoản Facebook chưa và có Page chưa."""
    logged_in_uid = resolve_current_user_id(request, current_user)
    accounts_count = 0
    pages_count = 0
    if logged_in_uid:
        accounts_count = db.execute(
            text("SELECT count(*) FROM accounts WHERE CAST(user_id AS VARCHAR) = :uid"),
            {"uid": str(logged_in_uid)}
        ).scalar() or 0
        pages_count = db.execute(
            text("""
                SELECT count(DISTINCT p.page_id)
                FROM (
                    SELECT page_id, facebook_user_id FROM v_pages
                    UNION
                    SELECT page_id, account_uid as facebook_user_id FROM pages WHERE page_id IS NOT NULL
                ) p
                LEFT JOIN v_accounts va ON p.facebook_user_id = va.facebook_user_id
                LEFT JOIN accounts a ON (
                    p.facebook_user_id = a.uid 
                    OR va.user_access_token = a.token
                    OR va.facebook_user_id = a.uid
                    OR (va.name IS NOT NULL AND va.name != '' AND va.name = a.profile_name)
                )
                WHERE (CAST(a.user_id AS VARCHAR) = :user_id OR CAST(va.system_user_id AS VARCHAR) = :user_id)
            """),
            {"user_id": str(logged_in_uid)}
        ).scalar() or 0
    else:
        accounts_count = db.execute(text("SELECT count(*) FROM accounts")).scalar() or 0
        pages_count = db.execute(text("SELECT count(*) FROM v_pages")).scalar() or 0

    return {
        "has_accounts": accounts_count > 0,
        "accounts_count": accounts_count,
        "has_pages": pages_count > 0,
        "pages_count": pages_count,
    }

@router.get("/config")
def get_config():
    return {
        "facebook_app_id": settings.FACEBOOK_APP_ID or "",
        "facebook_api_version": settings.FACEBOOK_API_VERSION
    }

@router.get("/pages", response_model=Union[PaginatedPagesOut, List[PageOut]])
def get_local_pages(
    request: Request,
    facebook_user_id: Optional[str] = None,
    user_id: Optional[str] = None,
    page: Optional[int] = Query(None, ge=1, description="Số trang (1-indexed)"),
    page_size: Optional[int] = Query(None, ge=1, le=100, description="Số lượng mục trên 1 trang"),
    limit: Optional[int] = Query(None, ge=1, le=100, description="Số lượng mục cần lấy"),
    offset: Optional[int] = Query(None, ge=0, description="Vị trí bắt đầu"),
    search: Optional[str] = Query(None, description="Tìm kiếm theo tên hoặc ID Page"),
    db: Session = Depends(get_db),
    current_user: Optional[SystemUser] = Depends(get_current_user_optional)
):
    """
    Lấy danh sách Fanpage trực tiếp từ bảng 'v_pages' (Module 6) liên kết với bảng 'accounts' (Module 2),
    lọc theo user_id đang đăng nhập, không phụ thuộc bảng pages của Module 5.
    """
    logged_in_uid = (user_id or "").strip() or resolve_current_user_id(request, current_user)

    # 1. Truy vấn danh sách Page từ v_pages kết hợp accounts (Module 2)
    # Không tự động đồng bộ lại từ Module 2 ở đây; người dùng chủ động bấm "Cấp Token & Lấy Page" để nạp theo tài khoản.
    params = {}
    where_clauses = []

    if logged_in_uid:
        where_clauses.append("(CAST(a.user_id AS VARCHAR) = :user_id OR CAST(va.system_user_id AS VARCHAR) = :user_id)")
        params["user_id"] = str(logged_in_uid)

    if facebook_user_id:
        where_clauses.append("p.facebook_user_id = :fb_uid")
        params["fb_uid"] = str(facebook_user_id)

    where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""
    sql = text(f"""
        SELECT p.id, p.page_id, p.page_name, p.page_access_token, p.avatar_url, p.status, p.facebook_user_id,
               COALESCE(notif.cnt, 0) as notif_count,
               COALESCE(MAX(NULLIF(a.profile_name, '')), MAX(NULLIF(va.name, '')), '') as account_name,
               COALESCE(MAX(NULLIF(a.uid, '')), '') as account_uid
        FROM v_pages p
        LEFT JOIN (
            SELECT page_id, COUNT(*) as cnt
            FROM v_notifications
            GROUP BY page_id
        ) notif ON p.page_id = notif.page_id
        LEFT JOIN v_accounts va ON p.facebook_user_id = va.facebook_user_id
        LEFT JOIN accounts a ON (
            p.facebook_user_id = a.uid 
            OR va.user_access_token = a.token
            OR va.facebook_user_id = a.uid
            OR (va.name IS NOT NULL AND va.name != '' AND va.name = a.profile_name)
        )
        {where_sql}
        GROUP BY p.id, p.page_id, p.page_name, p.page_access_token, p.avatar_url, p.status, p.facebook_user_id, notif.cnt
        ORDER BY notif_count DESC, p.id DESC
    """)

    rows = db.execute(sql, params).mappings().all()

    # 3. Kích hoạt chạy ngầm sync_historical_data cho các trang đầu (tối đa 3 trang để tránh nghẽn thread pool)
    try:
        now = time.time()
        for r in rows[:3]:
            p_id = str(r["page_id"])
            p_acc_uid = str(r.get("facebook_user_id") or "")
            if now - _last_synced_pages.get(p_id, 0) > 300:
                _last_synced_pages[p_id] = now
                def _bg_sync_page(page_id, acc_uid):
                    try:
                        with SessionLocal() as bg_db:
                            FacebookSyncService(bg_db).sync_historical_data(page_id, acc_uid)
                    except Exception as err:
                        print(f"[Warning] Sync page {page_id} error: {err}")
                sync_executor.submit(_bg_sync_page, p_id, p_acc_uid)
    except Exception as sync_trigger_err:
        print(f"[Warning] Trigger sync_historical_data note: {sync_trigger_err}")

    # 4. Trả về định dạng PageOut & Phân trang
    p_page = page if isinstance(page, int) else None
    p_size = page_size if isinstance(page_size, int) else None
    p_limit = limit if isinstance(limit, int) else None
    p_offset = offset if isinstance(offset, int) else None
    s_query = search.strip().lower() if isinstance(search, str) else ""

    results = []
    for r in rows:
        p_name = r["page_name"] or ""
        p_id = str(r["page_id"])
        if s_query and (s_query not in p_name.lower() and s_query not in p_id.lower()):
            continue
        avatar = r.get("avatar_url") or f"https://graph.facebook.com/v19.0/{r['page_id']}/picture?type=large"
        results.append(PageOut(
            id=r["id"],
            page_id=p_id,
            page_name=p_name,
            avatar_url=avatar,
            status=(r.get("status") or "active").lower(),
            facebook_user_id=str(r.get("facebook_user_id") or ""),
            account_name=r.get("account_name") or None,
            account_uid=r.get("account_uid") or None,
        ))

    total = len(results)
    if p_page is not None or p_limit is not None or p_offset is not None or p_size is not None:
        effective_page_size = p_size or p_limit or 20
        effective_page = p_page or ((p_offset // effective_page_size) + 1 if p_offset is not None else 1)
        effective_offset = p_offset if p_offset is not None else (effective_page - 1) * effective_page_size
        sliced = results[effective_offset : effective_offset + effective_page_size]
        total_pages = math.ceil(total / effective_page_size) if effective_page_size else 1
        return PaginatedPagesOut(
            items=sliced,
            pages=sliced,
            total=total,
            page=effective_page,
            page_size=effective_page_size,
            total_pages=total_pages
        )

    return results


@router.get("/pages/{page_id}/avatar")
def get_page_avatar(page_id: str, db: Session = Depends(get_db)):
    """Lấy ảnh đại diện mới nhất của Fanpage từ Graph API, cập nhật DB và redirect."""
    page_repo = PageRepository(db)
    page = page_repo.get_by_page_id(page_id)
    graph_ver = os.getenv("FACEBOOK_GRAPH_API_VERSION", "v19.0")
    fallback_url = f"https://graph.facebook.com/{page_id}/picture?type=normal"

    params = {"type": "normal", "redirect": "false"}
    if page and page.page_access_token:
        params["access_token"] = page.page_access_token

    fresh_url = None
    try:
        resp = requests.get(
            f"https://graph.facebook.com/{graph_ver}/{page_id}/picture",
            params=params,
            timeout=10,
        )
        if resp.status_code == 200:
            data = resp.json()
            fresh_url = (data.get("data") or {}).get("url")
    except Exception as exc:
        print(f"[Page Avatar] Refresh failed for page {page_id}: {exc}")

    if fresh_url and page:
        try:
            page.avatar_url = fresh_url
            db.commit()
        except Exception as db_exc:
            db.rollback()
            print(f"[Page Avatar] DB update failed for page {page_id}: {db_exc}")

    return RedirectResponse(
        url=fresh_url or fallback_url,
        status_code=302,
        headers={"Cache-Control": "no-store"},
    )


@router.post("/sync-by-token", response_model=SyncByTokenResponse)
def sync_by_user_token(
    request: Request,
    payload: TokenInput,
    db: Session = Depends(get_db),
    current_user: Optional[SystemUser] = Depends(get_current_user_optional)
):
    """Sync Facebook Pages using long-lived User Token."""
    sync_service = FacebookSyncService(db)
    logged_in_uid = resolve_current_user_id(request, current_user)
    system_user_id = int(logged_in_uid) if (logged_in_uid and str(logged_in_uid).isdigit()) else (current_user.id if current_user else 1)
    try:
        facebook_user_id, pages_count, pages = sync_service.sync_by_token(payload.access_token, system_user_id=system_user_id)
        page_outs = [PageOut.model_validate(p) for p in pages]
        return SyncByTokenResponse(
            success=True,
            message=f"Đã đồng bộ {pages_count} trang Facebook thành công!",
            facebook_user_id=facebook_user_id,
            synced_count=pages_count,
            pages_count=pages_count,
            pages=page_outs
        )
    except FacebookAuthError as e:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(e))
    except FacebookAPIError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Lỗi hệ thống: {str(e)}")


@router.post("/sync-by-account", response_model=SyncByTokenResponse)
def sync_by_module2_account(
    request: Request,
    payload: AccountSyncInput,
    db: Session = Depends(get_db),
    current_user: Optional[SystemUser] = Depends(get_current_user_optional)
):
    """Lấy và đồng bộ toàn bộ Fanpage của một tài khoản cụ thể từ Module 2 (bảng accounts) vào Module 6."""
    acc_uid = (payload.account_uid or "").strip()
    if not acc_uid:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Thiếu UID tài khoản Facebook.")

    logged_in_uid = resolve_current_user_id(request, current_user)
    params = {"acc_uid": acc_uid}
    owner_filter = ""
    if logged_in_uid:
        owner_filter = "AND CAST(user_id AS VARCHAR) = :user_id"
        params["user_id"] = str(logged_in_uid)

    row = db.execute(
        text(f"SELECT uid, profile_name, token FROM accounts WHERE uid = :acc_uid {owner_filter} LIMIT 1"),
        params,
    ).mappings().first()

    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Không tìm thấy tài khoản này trong Module 2.")

    acc_token = (row.get("token") or "").strip()
    if not acc_token:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Tài khoản này chưa có Access Token. Vui lòng bấm 'Cấp Token' trước."
        )

    system_user_id = int(logged_in_uid) if (logged_in_uid and str(logged_in_uid).isdigit()) else (current_user.id if current_user else 1)
    sync_service = FacebookSyncService(db)
    try:
        facebook_user_id, pages_count, pages = sync_service.sync_by_token(acc_token, system_user_id=system_user_id)
        _last_synced_accounts[acc_uid] = time.time()
        page_outs = [
            PageOut(
                id=p.id,
                page_id=str(p.page_id),
                page_name=p.page_name,
                avatar_url=p.avatar_url,
                status=(p.status or "active").lower(),
                facebook_user_id=str(p.facebook_user_id or ""),
                account_name=row.get("profile_name") or None,
                account_uid=acc_uid,
            )
            for p in pages
        ]
        acc_label = row.get("profile_name") or acc_uid
        return SyncByTokenResponse(
            success=True,
            message=f"Đã lấy thành công {pages_count} Fanpage từ tài khoản {acc_label}!",
            facebook_user_id=facebook_user_id,
            synced_count=pages_count,
            pages_count=pages_count,
            pages=page_outs,
        )
    except FacebookAuthError as e:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(e))
    except FacebookAPIError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Lỗi đồng bộ Fanpage: {str(e)}")
