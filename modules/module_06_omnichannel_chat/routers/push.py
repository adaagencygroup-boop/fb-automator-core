import os
from typing import Optional
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy import text
from modules.module_06_omnichannel_chat.database import get_db
from modules.module_06_omnichannel_chat.schemas import PushSubscriptionInput
from modules.module_06_omnichannel_chat.models import PushSubscription, Account, SystemUser
from modules.module_06_omnichannel_chat.auth import get_current_user_optional
from modules.module_06_omnichannel_chat.routers.pages import resolve_current_user_id

router = APIRouter(prefix="/api/facebook", tags=["Push Notifications"])

DEFAULT_VAPID_PUBLIC_KEY = "BEHXEQGdhH7SMl25DNDErkMiF1bnPlFgP_lKzidzBUocPiYrxP9shPE_DZlyH7p9U79egdKwVuu8hdnPzXNl3aE"


class PushUnsubscribeInput(BaseModel):
    endpoint: str


@router.get("/push/vapid-key")
def get_vapid_public_key():
    """Trả về VAPID Public Key để trình duyệt đăng ký Web Push Subscription."""
    public_key = (os.environ.get("VAPID_PUBLIC_KEY") or DEFAULT_VAPID_PUBLIC_KEY).strip()
    return {"public_key": public_key}


@router.post("/push/subscribe")
def subscribe_push(
    request: Request,
    payload: PushSubscriptionInput,
    db: Session = Depends(get_db),
    current_user: Optional[SystemUser] = Depends(get_current_user_optional),
):
    """Lưu Push Subscription từ Frontend gắn với user đang đăng nhập."""
    logged_in_uid = resolve_current_user_id(request, current_user)
    system_user_id = int(logged_in_uid) if (logged_in_uid and str(logged_in_uid).isdigit()) else None

    if not system_user_id and payload.facebook_user_id:
        acc = db.query(Account).filter(Account.facebook_user_id == payload.facebook_user_id).first()
        if acc:
            system_user_id = acc.system_user_id

    if not system_user_id:
        first_user = db.query(SystemUser).first()
        if first_user:
            system_user_id = first_user.id

    if system_user_id:
        db.execute(
            text("""
                INSERT INTO system_users (id, email, hashed_password, full_name, role, status)
                VALUES (:uid, :email, 'managed_by_module_auth', :name, 'customer', 'active')
                ON CONFLICT (id) DO NOTHING
            """),
            {
                "uid": system_user_id,
                "email": f"user_{system_user_id}@facebook-automator.local",
                "name": f"User {system_user_id}",
            },
        )

    existing_sub = db.query(PushSubscription).filter(
        PushSubscription.endpoint == payload.endpoint
    ).first()

    if existing_sub:
        if payload.facebook_user_id:
            existing_sub.facebook_user_id = payload.facebook_user_id
        if payload.p256dh:
            existing_sub.p256dh = payload.p256dh
        if payload.auth:
            existing_sub.auth = payload.auth
        if system_user_id:
            existing_sub.system_user_id = system_user_id
        db.commit()
    else:
        new_sub = PushSubscription(
            system_user_id=system_user_id,
            facebook_user_id=payload.facebook_user_id,
            endpoint=payload.endpoint,
            p256dh=payload.p256dh or "",
            auth=payload.auth or "",
        )
        db.add(new_sub)
        db.commit()
    return {"success": True, "message": "Đã đăng ký thông báo đẩy thành công"}


@router.post("/push/unsubscribe")
def unsubscribe_push(
    payload: PushUnsubscribeInput,
    db: Session = Depends(get_db),
):
    """Hủy đăng ký Push Subscription theo endpoint."""
    if payload.endpoint:
        db.query(PushSubscription).filter(
            PushSubscription.endpoint == payload.endpoint
        ).delete(synchronize_session=False)
        db.commit()
    return {"success": True, "message": "Đã hủy thông báo đẩy"}
