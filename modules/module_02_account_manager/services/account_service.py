import logging
logger = logging.getLogger(__name__)
"""Account CRUD, import and profile deletion orchestration."""
from datetime import timezone
from fastapi import HTTPException
from ..database.repository import AccountRepository as Repo
from ..database.models import Account
from ..database.fanpage_repository import FanpageRepository as Pages
from ..context import owner_context
from ..security.encryption import decrypt_data
from ..utils.paths import profile_path
from ..utils.profile_storage import delete_profiles_by_uid
from .events import broadcast

_FIELDS = ("cookie", "token", "email", "mail_recovery", "token_hotmail", "client_id", "proxy", "profile_name")

def serialize(account, detail=False):
    result = {"id": account.id, "owner_username": account.user_id, "user_id": account.user_id, "uid": account.uid}
    result["avatar_url"] = account.avatar_url or None
    result["category_id"] = account.category_id
    for name in _FIELDS:
        result[name] = getattr(account, name) or ""
    for name in ("password", "two_fa", "pass_mail"):
        try:
            value = decrypt_data(getattr(account, name))
        except ValueError:
            value = ""
        result["twofa_secret" if name == "two_fa" and not detail else name] = value
    result["login_status"] = {"LOGGED_IN": "logged_in", "ERROR": "failed"}.get(account.login_status, "not_logged_in")
    result["status"] = account.status.lower() if account.status_checked_at and account.status in ("LIVE", "DIE") else None
    result["last_login_at"] = account.last_login_at.replace(tzinfo=timezone.utc).isoformat() if account.last_login_at else None
    result["first_login_at"] = account.first_login_at.replace(tzinfo=timezone.utc).isoformat() if account.first_login_at else None
    return result

def require_account(db, uid):
    account = Repo.get_by_uid(db, uid)
    if account is None:
        raise HTTPException(404, "Account not found")
    return account

def save_account(db, item):
    data = item.model_dump(exclude_unset=True, exclude={"owner_username", "user_id"})
    data["profile_path"] = str(profile_path(item.uid))
    return Repo.upsert(db, data)

def save_single_account(db, item):
    from sqlalchemy.exc import IntegrityError
    from ..automation.browser_manager import get_profile_lock, _active_drivers, _active_drivers_lock
    from ..context import owner_context
    from ..utils.paths import account_key
    from .browser_service import _open_browser_pending, _open_browser_pending_lock
    from .login_service import _login_pending, _login_pending_lock
    from core.browser import safe_close_driver, force_kill_driver, unregister_active_driver, close_driver_for_uid
    from core.browser.driver import _release_profile_chrome, _cleanup_profile_lockfiles
    import time

    original = item.original_uid
    if original is None:
        if item.create_only and Repo.get_by_uid(db, item.uid) is not None:
            raise HTTPException(409, "UID already exists")
        return save_account(db, item)
    locks, moved = [], False
    try:
        with _open_browser_pending_lock, _login_pending_lock:
            for uid in sorted(set((original, item.uid))):
                lock = get_profile_lock(uid)
                if account_key(uid) in _open_browser_pending or account_key(uid) in _login_pending or not lock.acquire(blocking=False):
                    raise HTTPException(409, "Profile is busy or queued")
                locks.append(lock)
        account = require_account(db, original)
        if original != item.uid:
            if Repo.get_by_uid(db, item.uid) is not None:
                raise HTTPException(409, "UID already exists")

            # Tự động dọn dẹp driver cũ (kể cả khi Chrome đã đóng thủ công hoặc còn mở)
            with _active_drivers_lock:
                drivers = [d for d, info in _active_drivers.items() if info.get("owner") == owner_context.get() and info.get("uid") in (original, item.uid)]
            for driver in drivers:
                try:
                    safe_close_driver(driver)
                except Exception:
                    try:
                        force_kill_driver(driver)
                    except Exception:
                        pass
                try:
                    unregister_active_driver(driver)
                except Exception:
                    pass

            try:
                close_driver_for_uid(original, owner=owner_context.get())
            except Exception:
                pass

            old_path, new_path = profile_path(original), profile_path(item.uid)
            if new_path.exists():
                raise HTTPException(409, "Destination profile already exists")
            if old_path.exists():
                # Retry rename để tránh lỗi file locking (PermissionError WinError 32) trên Windows
                last_err = None
                for _ in range(4):
                    try:
                        old_path.rename(new_path)
                        moved = True
                        break
                    except OSError as err:
                        last_err = err
                        time.sleep(0.2)
                else:
                    if last_err:
                        raise last_err

        data = item.model_dump(exclude_unset=True, exclude={"owner_username", "original_uid"})
        from ..database.category_repository import CategoryRepository
        CategoryRepository.validate_assignment(db, data)
        data["profile_path"] = str(profile_path(item.uid))
        Repo.apply_fields(account, data)
        account.uid = item.uid
        if original != item.uid:
            account.avatar_url = None
        db.commit()
        return account
    except Exception as exc:
        db.rollback()
        if moved:
            try:
                new_path.rename(old_path)
            except Exception as restore_error:
                raise HTTPException(500, "Save failed and restoring the original profile failed") from restore_error
        if isinstance(exc, IntegrityError):
            raise HTTPException(409, "UID already exists") from exc
        if isinstance(exc, ValueError):
            raise HTTPException(422, str(exc)) from exc
        raise
    finally:
        for lock in reversed(locks):
            lock.release()

def import_accounts(db, items, skip_existing=False):
    added_count, updated_count, errors, uids = 0, 0, [], []
    skipped_count = 0
    for item in items:
        try:
            exists = Repo.get_by_uid(db, item.uid) is not None
            if exists and skip_existing:
                skipped_count += 1
                continue
            save_account(db, item)
            if exists:
                updated_count += 1
            else:
                added_count += 1
            uids.append(item.uid)
        except Exception:
            db.rollback()
            errors.append({"uid": item.uid, "error": "Không thể lưu tài khoản"})
    imported = added_count + updated_count
    broadcast("info", f"Đã import {imported} tài khoản (Thêm mới: {added_count}, Cập nhật: {updated_count})")
    return {
        "imported": imported,
        "skipped_count": skipped_count,
        "added_count": added_count,
        "updated_count": updated_count,
        "errors": errors,
    }, list(dict.fromkeys(uids))

def delete_preview(db, uids):
    owned_uids = {
        uid for (uid,) in Repo.query(db).with_entities(Account.uid).filter(Account.uid.in_(uids)).all()
    }
    if any(uid not in owned_uids for uid in uids):
        raise HTTPException(404, "Account not found")
    counts = Pages.counts(db, uids, owner_context.get())
    return {"page_counts": {uid: counts.get(uid, 0) for uid in uids}, "pages_total": sum(counts.values())}


def _cleanup_module6_chat_data(db, acc_uid: str, acc_token: str, acc_name: str, owner_user_id: str) -> int:
    """Khi xóa 1 tài khoản ở Module 2, tự động dọn sạch v_accounts, v_pages, hội thoại, tin nhắn và thông báo của tài khoản đó ở Module 6."""
    from sqlalchemy import text
    try:
        conds = ["facebook_user_id = :acc_uid"]
        params = {"acc_uid": str(acc_uid)}
        if owner_user_id:
            params["owner_uid"] = str(owner_user_id)
            if acc_token:
                conds.append("(CAST(system_user_id AS VARCHAR) = :owner_uid AND user_access_token = :acc_token)")
                params["acc_token"] = acc_token
            if acc_name:
                conds.append("(CAST(system_user_id AS VARCHAR) = :owner_uid AND name = :acc_name)")
                params["acc_name"] = acc_name

        va_rows = db.execute(
            text(f"SELECT DISTINCT facebook_user_id FROM v_accounts WHERE {' OR '.join(conds)}"),
            params,
        ).fetchall()
        fb_uids = [str(r[0]) for r in va_rows if r[0]]
        if str(acc_uid) not in fb_uids:
            fb_uids.append(str(acc_uid))

        page_rows = db.execute(
            text("SELECT DISTINCT page_id FROM v_pages WHERE facebook_user_id = ANY(:fb_uids)"),
            {"fb_uids": fb_uids},
        ).fetchall()
        chat_page_ids = [str(r[0]) for r in page_rows if r[0]]

        if chat_page_ids:
            db.execute(text("DELETE FROM v_messages WHERE page_id = ANY(:pids)"), {"pids": chat_page_ids})
            db.execute(text("DELETE FROM v_notifications WHERE page_id = ANY(:pids)"), {"pids": chat_page_ids})
            db.execute(text("DELETE FROM v_conversations WHERE page_id = ANY(:pids)"), {"pids": chat_page_ids})
            db.execute(text("DELETE FROM v_pages WHERE page_id = ANY(:pids)"), {"pids": chat_page_ids})

        if va_rows:
            matched_va_uids = [str(r[0]) for r in va_rows if r[0]]
            db.execute(text("DELETE FROM v_accounts WHERE facebook_user_id = ANY(:uids)"), {"uids": matched_va_uids})

        try:
            from modules.module_06_omnichannel_chat.routers.pages import _last_synced_accounts, _last_synced_pages
            _last_synced_accounts.pop(str(acc_uid), None)
            for pid in chat_page_ids:
                _last_synced_pages.pop(pid, None)
        except Exception:
            pass

        return len(chat_page_ids)
    except Exception as exc:
        print(f"[Module 2 -> Module 6 Cleanup Warning] uid={acc_uid}: {exc}")
        return 0


def delete_account(db, uid, delete_pages=False):
    from ..automation.browser_manager import get_profile_lock, _active_drivers, _active_drivers_lock
    from core.browser import safe_close_driver, force_kill_driver, unregister_active_driver, close_driver_for_uid

    lock = get_profile_lock(uid)
    if not lock.acquire(blocking=False):
        raise HTTPException(409, "Không thể xóa: Tài khoản đang trong tiến trình chạy")
    try:
        with _active_drivers_lock:
            drivers = [d for d, info in _active_drivers.items() if info.get("uid") == uid and info.get("owner") == owner_context.get()]
        for driver in drivers:
            try:
                safe_close_driver(driver)
            except Exception:
                try:
                    force_kill_driver(driver)
                except Exception:
                    pass
            try:
                unregister_active_driver(driver)
            except Exception:
                pass
        try:
            close_driver_for_uid(uid)
        except Exception:
            pass

        acc_row = Repo.get_by_uid(db, uid)
        exists = acc_row is not None
        acc_token = (acc_row.token or "").strip() if acc_row else ""
        acc_name = (acc_row.profile_name or "").strip() if acc_row else ""
        acc_owner_uid = str(acc_row.user_id) if (acc_row and getattr(acc_row, "user_id", None) is not None) else str(owner_context.get() or "")

        page_ids = Pages.related_ids(db, uid, owner_context.get())
        try:
            removed = delete_profiles_by_uid(uid)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc
        affected_pages = Pages.remove_links(db, page_ids, owner_context.get(), delete_pages)
        deleted = Repo.delete(db, uid, commit=False) if exists else False
        if not deleted and not removed:
            raise HTTPException(404, "Account not found")
        chat_pages_deleted = _cleanup_module6_chat_data(db, uid, acc_token, acc_name, acc_owner_uid)
        db.commit()
        broadcast("info", f"Đã xóa tài khoản {uid}", uid=uid)
        return {
            "deleted": deleted, "profiles_deleted": removed,
            "pages_deleted": affected_pages if delete_pages else 0,
            "pages_unlinked": 0 if delete_pages else affected_pages,
            "chat_pages_deleted": chat_pages_deleted,
        }
    except Exception:
        db.rollback()
        raise
    finally:
        lock.release()

def bulk_delete(db, uids, delete_pages=False):
    result = {"deleted": 0, "profiles_deleted": 0, "pages_deleted": 0, "pages_unlinked": 0, "deleted_uids": [], "errors": []}
    for uid in uids:
        try:
            deleted = delete_account(db, uid, delete_pages=delete_pages)
            result["deleted"] += int(deleted["deleted"])
            result["profiles_deleted"] += len(deleted["profiles_deleted"])
            result["pages_deleted"] += deleted["pages_deleted"]
            result["pages_unlinked"] += deleted["pages_unlinked"]
            result["deleted_uids"].append(uid)
        except Exception as exc:
            db.rollback()
            result["errors"].append({"uid": uid, "error": exc.detail if isinstance(exc, HTTPException) else "Không thể xóa tài khoản"})
    return result
