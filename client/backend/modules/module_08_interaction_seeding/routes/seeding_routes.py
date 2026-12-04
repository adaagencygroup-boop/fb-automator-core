from contextlib import contextmanager
import hashlib
import logging
import random
import re
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, as_completed, wait
from datetime import UTC, datetime, timedelta, timezone
from threading import Lock
from typing import Any
from fastapi import (
  APIRouter,
  BackgroundTasks,
  Depends,
  Header,
  HTTPException,
  Query,
  Request,
)
from pydantic import BaseModel
from sqlalchemy import and_, case, func, or_, select, text
from sqlalchemy.orm import Session
from modules.module_02_account_manager.automation.browser_manager import (
  close_driver_for_uid,
  close_scoped_active_drivers,
  create_driver,
  safe_close_driver,
)
from modules.module_02_account_manager.context import owner_context
from modules.module_02_account_manager.database.connection import SessionLocal, get_db
from modules.module_02_account_manager.database.models import Account
from modules.module_02_account_manager.security.encryption import decrypt_secret
from modules.module_08_interaction_seeding.models.seeding_models import vn_now
from modules.module_02_account_manager.services import events as m2_events
from modules.module_08_interaction_seeding.automation import FacebookSeedingBot
from modules.module_08_interaction_seeding.automation.post_fetcher import running_job_id as running_post_fetch_job
from modules.module_08_interaction_seeding.seeding_plan import (
  DEFAULT_POSTS_PER_ACCOUNT,
  DISTRIBUTION_ALL,
  DISTRIBUTION_ROTATION,
  clamp_posts_per_account,
  normalize_distribution,
  pick_action_uids,
  rotation_blocks,
  rotation_owner,
  spin,
)
from modules.module_08_interaction_seeding.models import (
  SeedingCampaign,
  SeedingCampaignTarget,
  SeedingComment,
  SeedingTarget,
  SeedingTask,
)
logger = logging.getLogger(__name__)
router = APIRouter(prefix="/seeding", tags=["Seeding"])
seeding_router = router
_active_seeding_campaigns = {}
_batch_campaign_chains: dict[
  int, list[int]
] = {}
_running_batches: dict[int, list[int]] = {}
_paused_batches: set[int] = set()
_campaign_threads: dict[int, int] = {}
_batch_start_at: dict[int, datetime] = {}
_batch_rotation: dict[int, bool] = {}
DEFAULT_CHROME_THREADS = 2
MAX_CHROME_THREADS = 20
def _batch_id(campaign_id: int) -> int:
  chain = _batch_campaign_chains.get(campaign_id)
  return chain[0] if chain else campaign_id
def _is_paused(campaign_id: int) -> bool:
  return _batch_id(campaign_id) in _paused_batches
def _stop_requested(campaign_id: int) -> bool:
  return bool(_active_seeding_campaigns.get(campaign_id, {}).get("stop_requested"))
def _wait_if_paused(campaign_id: int) -> None:
  while _is_paused(campaign_id) and not _stop_requested(campaign_id):
    time.sleep(1)
def _sleep_interruptible(campaign_id: int, seconds: int) -> None:
  remaining = max(0, int(seconds))
  while remaining > 0 and not _stop_requested(campaign_id):
    if _is_paused(campaign_id):
      _wait_if_paused(campaign_id)
      continue
    time.sleep(1)
    remaining -= 1
@contextmanager
def _scoped_db():
  session = SessionLocal()
  try:
    yield session
    session.commit()
  except Exception:
    session.rollback()
    raise
  finally:
    session.close()
def broadcast(
  level: str,
  message: str,
  uid: str | None = None,
  extra: dict[str, Any] | None = None,
  owner: Any | None = None,
):
  target_owner = str(owner).strip() if owner is not None else None
  if not target_owner:
    try:
      ctx_owner = owner_context.get()
      if ctx_owner:
        target_owner = str(ctx_owner).strip()
    except Exception:
      target_owner = None
  now_utc = datetime.now(UTC)
  time_str = datetime.now(VN_TZ).strftime("%H:%M:%S")
  payload = {
    "time": time_str,
    "timestamp": time_str,
    "iso_time": now_utc.isoformat(),
    "level": level,
    "type": level,
    "message": message,
    "uid": uid,
    **(extra or {}),
  }
  try:
    with m2_events._lock:
      targets = tuple(m2_events._subscribers)
    for loop, queue, subscriber_owner in targets:
      if loop.is_closed():
        continue
      sub_owner_str = (
        str(subscriber_owner).strip() if subscriber_owner is not None else None
      )
      should_deliver = (
        target_owner is None
        or sub_owner_str is None
        or target_owner == sub_owner_str
      )
      if not should_deliver:
        continue
      def deliver(q=queue, item=payload):
        if q.full():
          try:
            q.get_nowait()
          except Exception:
            pass
        q.put_nowait(item)
      try:
        loop.call_soon_threadsafe(deliver)
      except Exception:
        pass
  except Exception as e:
    logger.debug(f"broadcast error: {e}")
def get_current_user_info(
  request: Request | None = None, authorization: str | None = None
) -> dict[str, Any] | None:
  try:
    from modules.module_auth.service import bearer_user
    return bearer_user(authorization, require_session=False, request=request)
  except Exception as e:
    logger.debug(f"get_current_user_info: Khong co user hop le ({e})")
    return None
TRACKING_PARAMS = {
  "mibextid", "ref", "rc", "rdid", "epa", "notif_t", "notif_id",
  "locale", "set", "type", "__tn__", "__cft__", "fref", "sfnsn",
  "fbclid", "utm_source", "utm_medium", "utm_campaign", "paipv", "eav",
  "comment_tracking", "feed_referrer", "acontext"
}
def clean_tracking_params(url: str) -> str:
  if not url or "?" not in url:
    return url.rstrip("/")
  base, query = url.split("?", 1)
  base = base.rstrip("/")
  parts = query.split("&")
  kept = []
  for p in parts:
    if not p:
      continue
    k = p.split("=")[0].lower()
    if k not in TRACKING_PARAMS and not k.startswith("utm_"):
      kept.append(p)
  if kept:
    return f"{base}?{'&'.join(kept)}"
  return base
def normalize_target_url(raw_url: str, target_type: str = "") -> str:
  if not raw_url:
    return ""
  val = raw_url.strip()
  if not val:
    return ""
  t_type = (target_type or "").upper()
  m_share = re.match(
    r"^(?:(?:https?://)?(?:(?:www\.|web\.|m\.)?facebook\.com|fb\.com)/)?share/(p|r|v)/([a-zA-Z0-9_\-]+)",
    val,
    re.IGNORECASE,
  )
  if m_share:
    return f"https://web.facebook.com/share/{m_share.group(1)}/{m_share.group(2)}"
  m_short_p = re.match(
    r"^(?:(?:https?://)?(?:(?:www\.|web\.|m\.)?facebook\.com|fb\.com)/)?(p|r|v)/([a-zA-Z0-9_\-]+)",
    val,
    re.IGNORECASE,
  )
  if m_short_p and not val.lower().startswith("http"):
    return f"https://web.facebook.com/share/{m_short_p.group(1)}/{m_short_p.group(2)}"
  if re.match(r"^https?://", val, re.IGNORECASE):
    if t_type == "POST":
      m_single_slug = re.match(
        r"^https?://(?:(?:www\.|web\.|m\.)?facebook\.com|fb\.com)/([a-zA-Z0-9_\-]{6,30})/?$",
        val,
        re.IGNORECASE,
      )
      if m_single_slug:
        slug = m_single_slug.group(1)
        system_slugs = {
          "watch",
          "groups",
          "pages",
          "photo",
          "events",
          "gaming",
          "marketplace",
          "reel",
          "reels",
        }
        if slug.lower() not in system_slugs and not re.fullmatch(r"\d+_\d+", slug):
          return f"https://web.facebook.com/share/p/{slug}"
    cleaned = clean_tracking_params(val)
    cleaned = re.sub(
      r"^https?://(?:(?:www\.|m\.)?facebook\.com|fb\.com)",
      "https://web.facebook.com",
      cleaned,
      flags=re.IGNORECASE,
    )
    return cleaned
  if re.match(r"^(?:(?:www\.|web\.|m\.)?facebook\.com|fb\.watch|fb\.com)", val, re.IGNORECASE):
    full_url = f"https://{val.lstrip('/')}"
    if t_type == "POST":
      m_single_slug = re.match(
        r"^https?://(?:(?:www\.|web\.|m\.)?facebook\.com|fb\.com)/([a-zA-Z0-9_\-]{6,30})/?$",
        full_url,
        re.IGNORECASE,
      )
      if m_single_slug:
        slug = m_single_slug.group(1)
        system_slugs = {
          "watch",
          "groups",
          "pages",
          "photo",
          "events",
          "gaming",
          "marketplace",
          "reel",
          "reels",
        }
        if slug.lower() not in system_slugs and not re.fullmatch(r"\d+_\d+", slug):
          return f"https://web.facebook.com/share/p/{slug}"
    cleaned = clean_tracking_params(full_url)
    cleaned = re.sub(
      r"^https?://(?:(?:www\.|m\.)?facebook\.com|fb\.com)",
      "https://web.facebook.com",
      cleaned,
      flags=re.IGNORECASE,
    )
    return cleaned
  clean = val.lstrip("/").rstrip("/")
  if t_type == "POST":
    if re.match(r"^\d+_\d+$", clean):
      return f"https://web.facebook.com/{clean}"
    return f"https://web.facebook.com/share/p/{clean}"
  if (
    re.match(r"^[a-zA-Z0-9]{8,25}$", clean)
    and any(c.isalpha() for c in clean)
    and any(c.isdigit() for c in clean)
  ):
    if t_type in ("", "POST"):
      return f"https://web.facebook.com/share/p/{clean}"
  return f"https://web.facebook.com/{clean}"
def extract_fb_id(url: str, target_type: str = "") -> str:
  if not url:
    return "unknown"
  clean = url.strip()
  m = re.search(r"/share/(?:p|r|v)/([a-zA-Z0-9_\-]+)", clean)
  if m:
    return m.group(1)
  m = re.search(r"[?&](?:story_fbid|fbid)=([A-Za-z0-9]+)", clean)
  if m:
    return m.group(1)
  m = re.search(r"[?&]id=(\d+)", clean)
  if m:
    return m.group(1)
  m = re.search(r"/posts/([a-zA-Z0-9_\-]+)", clean)
  if m:
    return m.group(1)
  m = re.search(r"/(?:reels?|videos?)/([a-zA-Z0-9_\-]+)", clean)
  if m:
    return m.group(1)
  m = re.search(r"[?&]v=(\d+)", clean)
  if m:
    return m.group(1)
  m = re.search(r"/p/[^/]+-(\d+)", clean)
  if m:
    return m.group(1)
  m = re.search(
    r"facebook\.com/(?:people/[^/]+/(\d+)|profile\.php\?id=(\d+)|([a-zA-Z0-9._\-]+))",
    clean,
  )
  if m:
    val = m.group(1) or m.group(2) or m.group(3)
    if val and val.lower() not in (
      "groups",
      "pages",
      "watch",
      "photo",
      "events",
      "share",
      "profile.php",
    ):
      return val
  clean_no_query = clean.split("?")[0].rstrip("/")
  slug = clean_no_query.split("/")[-1]
  if slug and len(slug) <= 100:
    return slug
  return hashlib.md5(clean.encode("utf-8")).hexdigest()[:32]
VN_TZ = timezone(timedelta(hours=7))
def to_vn_iso(dt: datetime | None) -> str | None:
  vn = to_vn(dt)
  return vn.isoformat() if vn else None
def to_vn(dt: datetime | None) -> datetime | None:
  if dt is None:
    return None
  if dt.tzinfo is None:
    return dt.replace(tzinfo=VN_TZ)
  return dt.astimezone(VN_TZ)
def to_vn_display(dt: datetime | None) -> str:
  vn = to_vn(dt)
  return vn.strftime("%d/%m/%Y %H:%M:%S (UTC+7)") if vn else "-"
def vn_date_bound(date_str: str, end_of_day: bool = False) -> datetime:
  d = datetime.strptime(date_str[:10], "%Y-%m-%d")
  if end_of_day:
    d += timedelta(days=1)
  return d
def _post_assignment(
  *,
  used_uids: list[str],
  post_actions: set[str],
  target_active: set[tuple[str, str]],
  comment_quota: int,
  reactions_pool: list[str],
  comment_texts: list[str],
  rotation_uid: str | None = None,
) -> dict[str, Any]:
  pool = [r for r in reactions_pool if r] or ["LIKE"]
  if rotation_uid is not None:
    owner = {rotation_uid}
    react_uids = owner if "REACT" in post_actions else set()
    comment_uids = (
      pick_action_uids(used_uids, target_active, "COMMENT", comment_quota)
      if "COMMENT" in post_actions else set()
    )
    share_uids = set(used_uids) if "SHARE" in post_actions else set()
    pending_comment = [
      u for u in used_uids
      if u in comment_uids and (u, "COMMENT") not in target_active
    ]
    return {
      "react": react_uids,
      "comment": comment_uids,
      "share": share_uids,
      "reaction_by_uid": (
        {rotation_uid: random.choice(pool)} if react_uids and (rotation_uid, "REACT") not in target_active else {}
      ),
      "comment_by_uid": (
        {u: spin(random.choice(comment_texts)) for u in pending_comment}
        if comment_texts else {}
      ),
    }
  react_uids = set(used_uids) if "REACT" in post_actions else set()
  comment_uids = (
    pick_action_uids(used_uids, target_active, "COMMENT", comment_quota) if "COMMENT" in post_actions else set()
  )
  share_uids = set(used_uids) if "SHARE" in post_actions else set()
  pending_react = [u for u in used_uids if u in react_uids and (u, "REACT") not in target_active]
  pending_comment = [u for u in used_uids if u in comment_uids and (u, "COMMENT") not in target_active]
  return {
    "react": react_uids,
    "comment": comment_uids,
    "share": share_uids,
    "reaction_by_uid": {u: random.choice(pool) for u in pending_react},
    "comment_by_uid": (
      {uid: spin(random.choice(comment_texts)) for uid in pending_comment}
      if comment_texts else {}
    ),
  }
def _spread_delays(spread_hours: float, pending_tasks: int, post_count: int, threads: int) -> tuple[int, int]:
  points = max(1, pending_tasks + max(0, post_count - 1))
  avg = spread_hours * 3600 * max(1, threads) / points
  avg = max(5.0, min(3600.0, avg))
  return max(1, int(avg * 0.75)), max(2, min(3600, round(avg * 1.25)))
def get_user_draft_comments(db: Session, user_id: int | None = None) -> list[str]:
  try:
    q = db.query(SeedingComment.content).filter(SeedingComment.campaign_id == None)
    if user_id is not None:
      q = q.filter(SeedingComment.created_by == user_id)
    else:
      q = q.filter(SeedingComment.created_by == None)
    rows = q.order_by(SeedingComment.id.asc()).all()
    return [r[0] for r in rows if r[0]]
  except Exception as e:
    logger.warning(f"Lỗi lấy seeding_comments từ DB: {e}")
    return []
class TargetInputItem(BaseModel):
  id: int | None = None
  url: str
  fb_id: str | None = None
  display_name: str | None = None
  content_preview: str | None = None
  note: str | None = None
  source: str | None = "MANUAL"
class ValidateTargetsRequest(BaseModel):
  target_type: str
  urls: list[str]
class CreateCampaignRequest(BaseModel):
  name: str | None = None
  campaign_type: str
  actions: list[str]
  reactions: list[str] | None = (
    None
  )
  comments: list[str] | None = None
  comments_per_post: int | None = None
  targets: list[TargetInputItem] = []
  use_saved_targets: bool = False
  spread_hours: float | None = None
  chrome_threads: int | None = None
  distribution_mode: str = DISTRIBUTION_ALL
  posts_per_account: int = DEFAULT_POSTS_PER_ACCOUNT
  account_count: int = 50
  threads: int = 1
  uids: list[str] | None = None
  delay_seconds_min: int = 30
  delay_seconds_max: int = 60
  owner_username: str | None = None
  created_by: int | None = None
class AddCommentsRequest(BaseModel):
  comments: list[str]
def _visible_targets_query(
  db: Session,
  target_type: str | None,
  current_user: dict | None,
  include_completed: bool = False,
):
  query = db.query(SeedingTarget)
  if target_type:
    query = query.filter(SeedingTarget.target_type == target_type.upper())
  if current_user:
    role = (
      current_user.get("role") or current_user.get("_role_claim") or "user"
    ).lower()
    is_admin = role in ("admin", "superadmin", "administrator")
    if not is_admin:
      query = query.filter(SeedingTarget.created_by == current_user["id"])
  if not include_completed:
    successful_targets = (
      select(SeedingTask.target_id)
      .filter(SeedingTask.target_id.isnot(None))
      .group_by(SeedingTask.campaign_id, SeedingTask.target_id)
      .having(
        func.count(SeedingTask.id)
        == func.sum(case((SeedingTask.status == "SUCCESS", 1), else_=0))
      )
    )
    query = query.filter(~SeedingTarget.id.in_(successful_targets))
  return query
def _serialize_targets(targets: list[SeedingTarget], offset: int = 0):
  return [
    {
      "id": target.id,
      "stt": offset + index + 1,
      "url": target.url,
      "fb_id": target.fb_id,
      "display_name": target.display_name,
      "target_type": target.target_type,
      "created_by": target.created_by,
      "created_at": to_vn_iso(target.created_at),
    }
    for index, target in enumerate(targets)
  ]
@router.get("/targets")
def list_seeding_targets(
  target_type: str | None = None,
  include_completed: bool = Query(False),
  page: int | None = Query(None, ge=1),
  page_size: int | None = Query(None, ge=1, le=500),
  request: Request = None,
  authorization: str | None = Header(None),
  db: Session = Depends(get_db),
):
  current_user = get_current_user_info(request, authorization)
  query = _visible_targets_query(db, target_type, current_user, include_completed)
  offset = 0
  if page and page_size:
    total = query.count()
    offset = (page - 1) * page_size
    targets = query.order_by(SeedingTarget.id.asc()).offset(offset).limit(page_size).all()
  else:
    targets = query.order_by(SeedingTarget.id.asc()).all()
    total = len(targets)
  return {
    "total": total,
    "targets": _serialize_targets(targets, offset),
  }
@router.post("/targets/validate")
def validate_targets(
  req: ValidateTargetsRequest,
  request: Request = None,
  authorization: str | None = Header(None),
  db: Session = Depends(get_db),
):
  current_user = get_current_user_info(request, authorization)
  user_id = current_user.get("id") if current_user else None
  camp_type = req.target_type.upper()
  submitted_target_ids = set()
  active_target_ids = {
    row[0]
    for row in _visible_targets_query(db, camp_type, current_user)
    .with_entities(SeedingTarget.id)
    .all()
  }
  targets_created_in_request: dict[tuple[str, str], SeedingTarget] = {}
  seen_urls = set()
  seen_fb_ids = set()
  for raw_url in req.urls:
    url = normalize_target_url(raw_url, camp_type)
    if not url:
      continue
    fb_id = extract_fb_id(url, camp_type)
    if url in seen_urls or (fb_id and fb_id != "unknown" and fb_id in seen_fb_ids):
      continue
    seen_urls.add(url)
    if fb_id and fb_id != "unknown":
      seen_fb_ids.add(fb_id)
    if camp_type == "PAGE":
      display_name = f"Page {fb_id}"
    elif camp_type == "PROFILE":
      display_name = f"Trang cá nhân {fb_id}"
    elif camp_type == "POST":
      display_name = f"Bài viết {fb_id}"
    else:
      display_name = f"{fb_id}"
    target_key = (camp_type, fb_id or url)
    target_obj = targets_created_in_request.get(target_key)
    if target_obj is None:
      target_obj_q = db.query(SeedingTarget).filter(
        SeedingTarget.target_type == camp_type,
        or_(SeedingTarget.fb_id == fb_id, SeedingTarget.url == url),
      )
      if user_id is not None:
        target_obj_q = target_obj_q.filter(SeedingTarget.created_by == user_id)
      else:
        target_obj_q = target_obj_q.filter(SeedingTarget.created_by.is_(None))
      target_obj = next(
        (candidate for candidate in target_obj_q.order_by(SeedingTarget.id.desc()).all()
          if candidate.id in active_target_ids),
        None,
      )
    if not target_obj:
      target_obj = SeedingTarget(
        target_type=camp_type,
        fb_id=fb_id,
        url=url,
        display_name=display_name,
        created_by=user_id,
      )
      db.add(target_obj)
      db.flush()
    else:
      target_obj.display_name = display_name
      if not target_obj.fb_id:
        target_obj.fb_id = fb_id
    active_target_ids.add(target_obj.id)
    targets_created_in_request[target_key] = target_obj
    submitted_target_ids.add(target_obj.id)
  db.commit()
  all_current = (
    _visible_targets_query(db, camp_type, current_user)
    .order_by(SeedingTarget.id.asc())
    .all()
  )
  return {
    "total": len(all_current),
    "visible_submitted_count": sum(t.id in submitted_target_ids for t in all_current),
    "targets": [
      {
        "id": t.id,
        "stt": idx + 1,
        "url": t.url,
        "fb_id": t.fb_id,
        "display_name": t.display_name,
        "created_by": t.created_by,
      }
      for idx, t in enumerate(all_current)
    ],
  }
@router.delete("/targets/by-url")
def delete_target_by_url(
  url: str = Query(...),
  target_type: str | None = Query(None),
  request: Request = None,
  authorization: str | None = Header(None),
  db: Session = Depends(get_db),
):
  current_user = get_current_user_info(request, authorization)
  query = db.query(SeedingTarget).filter(SeedingTarget.url == url.strip())
  if target_type:
    query = query.filter(SeedingTarget.target_type == target_type.upper())
  if current_user:
    role = (
      current_user.get("role") or current_user.get("_role_claim") or "user"
    ).lower()
    if role not in ("admin", "superadmin", "administrator"):
      query = query.filter(SeedingTarget.created_by == current_user["id"])
  targets = query.all()
  for t in targets:
    db.query(SeedingTask).filter(SeedingTask.target_id == t.id).update(
      {SeedingTask.target_id: None}, synchronize_session=False
    )
    db.query(SeedingCampaignTarget).filter(SeedingCampaignTarget.target_id == t.id).update(
      {SeedingCampaignTarget.target_id: None}, synchronize_session=False
    )
    db.delete(t)
  db.commit()
  return {"success": True}
@router.delete("/targets/clear")
def clear_seeding_targets(
  target_type: str | None = Query(None),
  request: Request = None,
  authorization: str | None = Header(None),
  db: Session = Depends(get_db),
):
  current_user = get_current_user_info(request, authorization)
  if not current_user:
    raise HTTPException(status_code=401, detail="Thiếu thông tin xác thực đăng nhập")
  visible_targets = _visible_targets_query(db, target_type, current_user).order_by(SeedingTarget.id.asc())
  targets_to_clear = visible_targets.with_for_update().all()
  deleted_count = len(targets_to_clear)
  for t in targets_to_clear:
    db.query(SeedingTask).filter(SeedingTask.target_id == t.id).update(
      {SeedingTask.target_id: None}, synchronize_session=False
    )
    db.query(SeedingCampaignTarget).filter(SeedingCampaignTarget.target_id == t.id).update(
      {SeedingCampaignTarget.target_id: None}, synchronize_session=False
    )
    db.delete(t)
  db.flush()
  remaining = _serialize_targets(visible_targets.all())
  db.commit()
  return {"success": True, "deleted": deleted_count, "targets": remaining}
@router.get("/comments")
def list_seeding_comments(
  request: Request = None,
  authorization: str | None = Header(None),
  db: Session = Depends(get_db),
):
  current_user = get_current_user_info(request, authorization)
  user_id = current_user.get("id") if current_user else None
  drafts = get_user_draft_comments(db, user_id)
  return {"total": len(drafts), "comments": drafts}
@router.post("/comments/add")
def add_seeding_comments(
  req: AddCommentsRequest,
  request: Request = None,
  authorization: str | None = Header(None),
  db: Session = Depends(get_db),
):
  current_user = get_current_user_info(request, authorization)
  user_id = current_user.get("id") if current_user else None
  existing_comments = get_user_draft_comments(db, user_id)
  existing_set = set(c.strip() for c in existing_comments)
  added = []
  for raw in req.comments:
    c = (raw or "").strip()
    if c and c not in existing_set:
      new_obj = SeedingComment(campaign_id=None, created_by=user_id, content=c)
      db.add(new_obj)
      existing_set.add(c)
      added.append(c)
  if added:
    db.commit()
  updated = get_user_draft_comments(db, user_id)
  return {
    "success": True,
    "added_count": len(added),
    "total": len(updated),
    "comments": updated,
  }
@router.delete("/comments/delete")
def delete_seeding_comment(
  content: str = Query(...),
  request: Request = None,
  authorization: str | None = Header(None),
  db: Session = Depends(get_db),
):
  current_user = get_current_user_info(request, authorization)
  user_id = current_user.get("id") if current_user else None
  q = db.query(SeedingComment).filter(
    SeedingComment.campaign_id == None, SeedingComment.content == content.strip()
  )
  if user_id is not None:
    q = q.filter(SeedingComment.created_by == user_id)
  else:
    q = q.filter(SeedingComment.created_by == None)
  q.delete(synchronize_session=False)
  db.commit()
  return {"success": True}
@router.delete("/comments/clear")
def clear_seeding_comments(
  request: Request = None,
  authorization: str | None = Header(None),
  db: Session = Depends(get_db),
):
  current_user = get_current_user_info(request, authorization)
  user_id = current_user.get("id") if current_user else None
  q = db.query(SeedingComment).filter(SeedingComment.campaign_id == None)
  if user_id is not None:
    q = q.filter(SeedingComment.created_by == user_id)
  else:
    q = q.filter(SeedingComment.created_by == None)
  q.delete(synchronize_session=False)
  db.commit()
  return {"success": True, "deleted": True}
def _get_action_label(act: str, camp_type: str = "POST") -> str:
  act_upper = (act or "").upper().strip()
  if act_upper in ("FOLLOW", "LIKE_PAGE"):
    return "theo dõi" if camp_type == "PAGE" else "follow"
  elif act_upper == "REACT":
    return "thả cảm xúc"
  elif act_upper == "COMMENT":
    return "bình luận"
  elif act_upper == "SHARE":
    return "chia sẻ"
  return "tương tác"
def _resolve_used_uids(db: Session, req: "CreateCampaignRequest", created_by_int: int | None, current_user: dict | None) -> list[str]:
  owner_identifiers = []
  if created_by_int is not None:
    owner_identifiers.append(str(created_by_int))
  if current_user and current_user.get("username"):
    owner_identifiers.append(str(current_user["username"]))
  if req.owner_username:
    owner_identifiers.append(str(req.owner_username))
  owner_identifiers = list(set([str(x).strip() for x in owner_identifiers if x]))
  q = db.query(Account).filter(
    Account.status == "LIVE", Account.login_status == "LOGGED_IN"
  )
  if owner_identifiers:
    q = q.filter(Account.user_id.in_(owner_identifiers))
  if req.account_count <= 0:
    raise HTTPException(status_code=400, detail="Số lượng tài khoản muốn chạy phải lớn hơn 0!")
  if req.uids and len(req.uids) > 0:
    q = q.filter(Account.uid.in_(req.uids))
    eligible_accounts = q.all()
    uid_map = {acc.uid: acc for acc in eligible_accounts}
    available_accounts = [uid_map[u] for u in req.uids if u in uid_map]
  else:
    eligible_accounts = q.all()
    available_accounts = random.sample(eligible_accounts, min(req.account_count, len(eligible_accounts)))
  if not available_accounts:
    raise HTTPException(
      status_code=400,
      detail="Không có tài khoản Facebook nào khả dụng thuộc quyền sở hữu của bạn! Yêu cầu tài khoản do bạn import phải có trạng thái 'Live' và 'Đã đăng nhập' (logged_in). Vui lòng vào trang Quản lý tài khoản (Accounts) để kiểm tra.",
    )
  account_uids = [acc.uid for acc in available_accounts]
  return account_uids if (req.uids and len(req.uids) > 0) else account_uids[: req.account_count]
@router.post("/campaigns/create")
def create_seeding_campaign(
  req: CreateCampaignRequest,
  request: Request = None,
  authorization: str | None = Header(None),
  db: Session = Depends(get_db),
):
  if not req.targets and not req.use_saved_targets:
    raise HTTPException(
      status_code=400, detail="Danh sách mục tiêu không được rỗng"
    )
  current_user = get_current_user_info(request, authorization)
  created_by_int = None
  if current_user and current_user.get("id"):
    created_by_int = current_user["id"]
  elif req.created_by is not None:
    created_by_int = req.created_by
  elif req.owner_username:
    try:
      created_by_int = int(req.owner_username)
    except ValueError:
      try:
        u_row = db.execute(
          text("SELECT id FROM users WHERE username = :u LIMIT 1"),
          {"u": req.owner_username},
        ).fetchone()
        if u_row:
          created_by_int = u_row[0]
      except Exception:
        created_by_int = None
  running = _find_running_campaign(db, created_by_int)
  if running:
    raise HTTPException(status_code=409, detail=_running_conflict_detail(running))
  fetch_job_id = running_post_fetch_job(created_by_int)
  if fetch_job_id:
    raise HTTPException(
      status_code=409,
      detail=f"Đang lấy bài viết từ page (lượt #{fetch_job_id}). Dừng lấy bài trước khi chạy seeding.",
    )
  if req.use_saved_targets:
    if created_by_int is None:
      raise HTTPException(status_code=400, detail="Không xác định được người dùng để lấy danh sách mục tiêu.")
    saved_targets = (
      _visible_targets_query(db, req.campaign_type, {"id": created_by_int, "role": "user"})
      .order_by(SeedingTarget.id.asc())
      .all()
    )
    req.targets = [
      TargetInputItem(id=t.id, url=t.url, fb_id=t.fb_id, display_name=t.display_name)
      for t in saved_targets
    ]
    if not req.targets:
      raise HTTPException(status_code=400, detail="Danh sách mục tiêu không được rỗng")
  if req.campaign_type.upper() == "POST":
    chosen_actions = {a.upper().strip() for a in (req.actions or [])}
    if "REACT" in chosen_actions and not any(
      r and r.strip() for r in (req.reactions or [])
    ):
      raise HTTPException(
        status_code=400, detail="Vui lòng chọn ít nhất 1 cảm xúc Facebook!"
      )
    if "COMMENT" in chosen_actions:
      comment_src = req.comments or get_user_draft_comments(db, created_by_int)
      if not any(c and c.strip() for c in comment_src):
        raise HTTPException(
          status_code=400, detail="Vui lòng nhập ít nhất 1 câu bình luận mẫu!"
        )
  used_uids = _resolve_used_uids(db, req, created_by_int, current_user)
  actual_account_count = len(used_uids)
  camp_type = req.campaign_type.upper()
  if camp_type == "PAGE":
    type_label = "Page"
  elif camp_type == "PROFILE":
    type_label = "Trang cá nhân"
  else:
    type_label = "Bài viết"
  created_campaigns = []
  total_tasks_all = 0
  reactions_pool = req.reactions or ["LIKE"]
  post_actions = (
    {a.upper().strip() for a in (req.actions or [])}
    if camp_type == "POST"
    else set()
  )
  rotation = camp_type == "POST" and normalize_distribution(req.distribution_mode) == DISTRIBUTION_ROTATION
  per_account = clamp_posts_per_account(req.posts_per_account)
  requested_comment_quota = (
    req.comments_per_post if req.comments_per_post is not None else actual_account_count
  )
  comment_quota = min(actual_account_count, max(1, requested_comment_quota)) if actual_account_count > 0 else 0
  comment_texts: list[str] = []
  if "COMMENT" in post_actions:
    src = req.comments or get_user_draft_comments(db, created_by_int)
    comment_texts = [t.strip() for t in src if t and t.strip()]
  pending_tasks_all = 0
  delay_min = max(0, min(req.delay_seconds_min, req.delay_seconds_max))
  delay_max = max(0, req.delay_seconds_min, req.delay_seconds_max)
  item_fb_ids = [item.fb_id or extract_fb_id(item.url, camp_type) for item in req.targets]
  existing_targets_q = db.query(SeedingTarget).filter(
    SeedingTarget.target_type == camp_type,
    or_(
      SeedingTarget.fb_id.in_(set(item_fb_ids)),
      SeedingTarget.url.in_({item.url for item in req.targets}),
    ),
  )
  if created_by_int is not None:
    existing_targets_q = existing_targets_q.filter(SeedingTarget.created_by == created_by_int)
  targets_by_fb_id: dict[str, SeedingTarget] = {}
  targets_by_url: dict[str, SeedingTarget] = {}
  targets_by_id: dict[int, SeedingTarget] = {}
  for t in existing_targets_q.order_by(SeedingTarget.id.desc()).all():
    targets_by_id[t.id] = t
    targets_by_fb_id.setdefault(t.fb_id, t)
    targets_by_url.setdefault(t.url, t)
  known_target_ids = set(targets_by_id)
  retry_actions = {"FOLLOW"} if camp_type in ("PAGE", "PROFILE") else post_actions
  live_campaign_ids = set(_active_seeding_campaigns)
  for running_chain in _running_batches.values():
    live_campaign_ids.update(running_chain)
  if known_target_ids and used_uids and retry_actions:
    interrupted_tasks = (
      db.query(SeedingTask)
      .join(SeedingCampaign, SeedingCampaign.id == SeedingTask.campaign_id)
      .filter(
        SeedingTask.target_id.in_(known_target_ids),
        SeedingTask.account_uid.in_(used_uids),
        SeedingTask.action.in_(retry_actions),
        SeedingTask.status.in_(["PENDING", "RUNNING"]),
        SeedingCampaign.status.in_(["PENDING", "RUNNING"]),
      )
    )
    if created_by_int is not None:
      interrupted_tasks = interrupted_tasks.filter(SeedingCampaign.created_by == created_by_int)
    else:
      interrupted_tasks = interrupted_tasks.filter(SeedingCampaign.created_by.is_(None))
    interrupted_at = vn_now()
    affected_campaign_ids = set()
    for old_task in interrupted_tasks.all():
      if old_task.campaign_id in live_campaign_ids:
        continue
      old_task.status = "FAILED"
      old_task.error_message = "Chiến dịch bị gián đoạn; lượt chưa hoàn tất được giải phóng để chạy lại."
      old_task.finished_at = interrupted_at
      affected_campaign_ids.add(old_task.campaign_id)
    for old_campaign_id in affected_campaign_ids:
      still_active = db.query(SeedingTask.id).filter(
        SeedingTask.campaign_id == old_campaign_id,
        SeedingTask.status.in_(["PENDING", "RUNNING"]),
      ).first()
      if not still_active:
        old_campaign = db.query(SeedingCampaign).filter(
          SeedingCampaign.id == old_campaign_id
        ).first()
        if old_campaign:
          old_campaign.status = "FAILED"
          old_campaign.finished_at = interrupted_at
    if affected_campaign_ids:
      db.flush()
  active_by_target: dict[int, set[tuple[str, str]]] = {}
  if known_target_ids:
    active_rows = (
      db.query(SeedingTask.account_uid, SeedingTask.target_id, SeedingTask.action, SeedingTask.status)
      .filter(
        SeedingTask.target_id.in_(known_target_ids),
        SeedingTask.status.in_(["PENDING", "RUNNING", "SUCCESS"]),
      )
      .all()
    )
    selected_target_ids = set()
    for idx, item in enumerate(req.targets):
      target = targets_by_id.get(item.id) if item.id is not None else (
        targets_by_fb_id.get(item_fb_ids[idx]) or targets_by_url.get(item.url)
      )
      if target:
        selected_target_ids.add(target.id)
    selected_uids = set(used_uids)
    selected_actions = set(retry_actions)
    for t_uid, t_target_id, t_action, t_status in active_rows:
      if t_target_id not in selected_target_ids or t_uid not in selected_uids or t_action not in selected_actions:
        continue
      if t_status in ("PENDING", "RUNNING"):
        raise HTTPException(
          status_code=409,
          detail="Tài khoản và mục tiêu này đang được xử lý ở một luồng khác. Hãy chờ hoặc dừng luồng đó rồi thử lại.",
        )
      active_by_target.setdefault(t_target_id, set()).add((t_uid, t_action))
  for idx, item in enumerate(req.targets):
    fb_id = item_fb_ids[idx]
    if camp_type == "PAGE":
      auto_display_name = f"Page {fb_id}"
    elif camp_type == "PROFILE":
      auto_display_name = f"Trang cá nhân {fb_id}"
    elif camp_type == "POST":
      auto_display_name = f"Bài viết {fb_id}"
    else:
      auto_display_name = f"{fb_id}"
    target = (
      targets_by_id.get(item.id)
      if item.id is not None
      else targets_by_fb_id.get(fb_id) or targets_by_url.get(item.url)
    )
    if not target:
      target = SeedingTarget(
        target_type=camp_type,
        fb_id=fb_id,
        url=item.url,
        display_name=auto_display_name,
        created_by=created_by_int,
      )
      db.add(target)
      db.flush()
      targets_by_fb_id.setdefault(fb_id, target)
      targets_by_url.setdefault(item.url, target)
    else:
      target.display_name = auto_display_name
      if not target.fb_id:
        target.fb_id = fb_id
    actions_str = (
      ",".join(req.actions) if (camp_type == "POST" and req.actions) else "FOLLOW"
    )
    camp = SeedingCampaign(
      campaign_type=camp_type,
      actions=actions_str,
      reactions=",".join(req.reactions) if req.reactions else None,
      account_count=actual_account_count,
      delay_seconds_min=delay_min,
      delay_seconds_max=delay_max,
      status="PENDING",
      total_planned=actual_account_count,
      total_success=0,
      total_failed=0,
      created_by=created_by_int,
      created_at=vn_now(),
    )
    db.add(camp)
    db.flush()
    saved_comment_by_text = {}
    camp_target = SeedingCampaignTarget(
      campaign_id=camp.id,
      target_id=target.id,
      display_name=target.display_name or auto_display_name,
      target_url=target.url,
      note=item.note,
      source=item.source or "MANUAL",
      planned_count=actual_account_count,
      success_count=0,
      failed_count=0,
    )
    db.add(camp_target)
    db.flush()
    if camp_type == "POST" and req.actions:
      desired_order = ["REACT", "COMMENT", "SHARE"]
      cleaned_actions = [x.upper().strip() for x in req.actions]
      actions_list = [a for a in desired_order if a in cleaned_actions]
      for a in cleaned_actions:
        if a not in actions_list:
          actions_list.append(a)
    else:
      actions_list = ["FOLLOW"]
    target_active = active_by_target.setdefault(target.id, set())
    owner_uid = rotation_owner(idx, used_uids, per_account) if rotation else None
    assignment = _post_assignment(
      used_uids=used_uids,
      post_actions=post_actions,
      target_active=target_active,
      comment_quota=comment_quota,
      reactions_pool=reactions_pool,
      comment_texts=comment_texts,
      rotation_uid=owner_uid,
    )
    react_uids = assignment["react"]
    comment_uids = assignment["comment"]
    share_uids = assignment["share"]
    planned_uids = set()
    uids_with_pending = set()
    task_uids = (
      used_uids
      if rotation and ("COMMENT" in actions_list or "SHARE" in actions_list)
      else ([owner_uid] if rotation else used_uids)
    )
    for uid in task_uids:
      for action_name in actions_list:
        act = action_name.upper().strip()
        if act == "REACT" and camp_type == "POST" and uid not in react_uids:
          continue
        if act == "COMMENT" and uid not in comment_uids:
          continue
        if act == "SHARE" and uid not in share_uids:
          continue
        existing_active = (uid, act) in target_active
        if existing_active:
          act_label = _get_action_label(act, camp_type)
          type_text = (
            "Page"
            if camp_type == "PAGE"
            else (
              "trang cá nhân"
              if camp_type == "PROFILE"
              else "bài viết"
            )
          )
          task = SeedingTask(
            campaign_id=camp.id,
            campaign_target_id=camp_target.id,
            target_id=target.id,
            display_name=target.display_name or auto_display_name,
            target_url=target.url,
            account_uid=uid,
            action=act,
            reaction=None,
            comment_id=None,
            status="FAILED",
            error_message=f"Tài khoản đã {act_label} {type_text} này rồi",
            started_at=vn_now(),
            finished_at=vn_now(),
          )
          db.add(task)
          planned_uids.add(uid)
          total_tasks_all += 1
          continue
        uids_with_pending.add(uid)
        pending_tasks_all += 1
        assigned_reaction = None
        if act == "REACT":
          assigned_reaction = assignment["reaction_by_uid"].get(uid) or random.choice(reactions_pool)
        assigned_comment_id = None
        if act == "COMMENT" and comment_texts:
          chosen_text = assignment["comment_by_uid"].get(uid) or spin(random.choice(comment_texts))
          chosen_comment = saved_comment_by_text.get(chosen_text)
          if chosen_comment is None:
            chosen_comment = SeedingComment(
              campaign_id=camp.id,
              created_by=created_by_int,
              content=chosen_text,
            )
            db.add(chosen_comment)
            db.flush()
            saved_comment_by_text[chosen_text] = chosen_comment
          assigned_comment_id = chosen_comment.id
        task = SeedingTask(
          campaign_id=camp.id,
          campaign_target_id=camp_target.id,
          target_id=target.id,
          display_name=target.display_name or auto_display_name,
          target_url=target.url,
          account_uid=uid,
          action=act,
          reaction=assigned_reaction,
          comment_id=assigned_comment_id,
          status="PENDING",
        )
        db.add(task)
        target_active.add((uid, act))
        planned_uids.add(uid)
        total_tasks_all += 1
    pre_failed_count = len(planned_uids - uids_with_pending)
    camp.total_planned = len(planned_uids)
    camp.total_failed = pre_failed_count
    camp_target.planned_count = len(planned_uids)
    camp_target.failed_count = pre_failed_count
    created_campaigns.append(camp)
  threads = (
    max(1, min(MAX_CHROME_THREADS, actual_account_count, int(req.chrome_threads)))
    if req.chrome_threads
    else min(DEFAULT_CHROME_THREADS, max(1, actual_account_count))
  )
  if req.spread_hours and req.spread_hours > 0:
    delay_min, delay_max = _spread_delays(req.spread_hours, pending_tasks_all, len(created_campaigns), threads)
    for c in created_campaigns:
      c.delay_seconds_min = delay_min
      c.delay_seconds_max = delay_max
  db.commit()
  first_camp = created_campaigns[0]
  camp_ids = [c.id for c in created_campaigns]
  for cid in camp_ids:
    _batch_campaign_chains[cid] = camp_ids
    _campaign_threads[cid] = threads
    if rotation:
      _batch_rotation[cid] = True
    else:
      _batch_rotation.pop(cid, None)
  if rotation:
    block_count = len(rotation_blocks([rotation_owner(i, used_uids, per_account) for i in range(len(created_campaigns))]))
    summary = (
      f"Tạo thành công {len(created_campaigns)} chiến dịch (mỗi {type_label} 1 tài khoản), chia xoay vòng "
      f"{per_account} bài / tài khoản cho {actual_account_count} tài khoản ({block_count} khối)."
    )
  else:
    summary = (
      f"Tạo thành công {len(created_campaigns)} chiến dịch cho {len(created_campaigns)} {type_label} riêng biệt. "
      f"Mỗi {type_label} gồm {actual_account_count} tài khoản."
    )
  return {
    "id": first_camp.id,
    "name": first_camp.target_summary,
    "campaign_type": camp_type,
    "status": first_camp.status,
    "total_targets": len(created_campaigns),
    "total_accounts": actual_account_count,
    "total_tasks": total_tasks_all,
    "pending_tasks": pending_tasks_all,
    "campaign_ids": camp_ids,
    "chrome_threads": threads,
    "delay_seconds_min": first_camp.delay_seconds_min,
    "delay_seconds_max": first_camp.delay_seconds_max,
    "distribution_mode": DISTRIBUTION_ROTATION if rotation else DISTRIBUTION_ALL,
    "posts_per_account": per_account if rotation else None,
    "message": summary,
  }
def _fail_remaining_campaign_tasks(
  db: Session,
  campaign_id: int,
  reason: str = "Người dùng yêu cầu dừng chiến dịch (Đã dừng thủ công)",
) -> int:
  now = vn_now()
  pending_or_running_tasks = (
    db.query(SeedingTask)
    .filter(
      SeedingTask.campaign_id == campaign_id,
      SeedingTask.status.in_(["PENDING", "RUNNING"]),
    )
    .all()
  )
  count = len(pending_or_running_tasks)
  for tk in pending_or_running_tasks:
    tk.status = "FAILED"
    tk.error_message = reason
    tk.finished_at = now
  camp = db.query(SeedingCampaign).filter(SeedingCampaign.id == campaign_id).first()
  if camp:
    if camp.status in ("PENDING", "RUNNING"):
      camp.status = "STOPPED"
    camp.finished_at = now
    camp.total_failed = max(0, (camp.total_planned or 0) - (camp.total_success or 0))
  camp_targets = (
    db.query(SeedingCampaignTarget)
    .filter(SeedingCampaignTarget.campaign_id == campaign_id)
    .all()
  )
  for ct in camp_targets:
    ct.failed_count = max(0, (ct.planned_count or 0) - (ct.success_count or 0))
  return count
def _count_account_result(db: Session, campaign_id: int, success: bool):
  camp_col = SeedingCampaign.total_success if success else SeedingCampaign.total_failed
  tar_col = SeedingCampaignTarget.success_count if success else SeedingCampaignTarget.failed_count
  db.query(SeedingCampaign).filter(SeedingCampaign.id == campaign_id).update(
    {camp_col: camp_col + 1}, synchronize_session=False
  )
  db.query(SeedingCampaignTarget).filter(SeedingCampaignTarget.campaign_id == campaign_id).update(
    {tar_col: tar_col + 1}, synchronize_session=False
  )
  db.commit()
def _safe_close_seeding_driver(driver, uid: str | None = None, owner: str | None = None):
  if not driver:
    return
  pids: list[int] = []
  try:
    service_proc = getattr(getattr(driver, "service", None), "process", None)
    pid = getattr(service_proc, "pid", None)
    if isinstance(pid, int) and pid > 0:
      pids.append(pid)
      try:
        import psutil
        for child in psutil.Process(pid).children(recursive=True):
          if isinstance(child.pid, int) and child.pid > 0:
            pids.append(child.pid)
      except Exception:
        pass
  except Exception:
    pass
  try:
    from core.browser.driver import unregister_active_driver
    unregister_active_driver(driver)
  except Exception:
    pass
  try:
    try:
      for handle in list(getattr(driver, "window_handles", []) or []):
        driver.switch_to.window(handle)
        driver.close()
    except Exception:
      pass
    driver.quit()
  except Exception as e:
    logger.debug(f"[Seeding] driver.quit() error: {e}")
  if pids:
    try:
      import psutil
      for p in pids:
        try:
          proc = psutil.Process(p)
          proc.kill()
        except (psutil.NoSuchProcess, psutil.AccessDenied, Exception):
          pass
    except Exception:
      pass
  if uid:
    try:
      from core.browser.driver import (
        close_bridge_for_uid as _c_bridge,
        get_profile_path as _g_path,
        _cleanup_profile_lockfiles as _c_lock,
      )
      _c_bridge(str(uid), owner)
      p_path = _g_path(str(uid), owner)
      _c_lock(p_path)
    except Exception:
      pass
def _close_scoped_seeding_drivers():
  try:
    from core.browser.driver import _active_drivers, _active_drivers_lock
    with _active_drivers_lock:
      to_close = [
        (d, info)
        for d, info in list(_active_drivers.items())
        if info.get("scope") == "seeding"
      ]
      for d, _info in to_close:
        _active_drivers.pop(d, None)
    for d, info in to_close:
      _safe_close_seeding_driver(
        d, uid=info.get("uid"), owner=info.get("owner")
      )
  except Exception as e:
    logger.warning(f"[Seeding] Lỗi đóng scoped drivers: {e}")
class _BatchBrowserPool:
  def __init__(self, limit: int):
    self.limit = limit
    self._lock = Lock()
    self._idle = {}
    self._active = 0
  def take(self, key):
    with self._lock:
      driver = self._idle.pop(key, None)
      if driver is None and self._idle and len(self._idle) + self._active >= self.limit:
        idle_key = next(iter(self._idle))
        owner, uid, _ = idle_key
        _safe_close_seeding_driver(self._idle.pop(idle_key), uid=uid, owner=owner)
      self._active += 1
      return driver
  def release(self, key, driver, *, keep: bool):
    owner, uid, _ = key
    with self._lock:
      if driver is not None:
        if keep:
          self._idle[key] = driver
        else:
          _safe_close_seeding_driver(driver, uid=uid, owner=owner)
      self._active -= 1
  def close(self):
    with self._lock:
      for (owner, uid, _), driver in self._idle.items():
        _safe_close_seeding_driver(driver, uid=uid, owner=owner)
      self._idle.clear()
_ACTION_PRIORITY = {
  "REACT": 1,
  "LIKE": 1,
  "COMMENT": 2,
  "SHARE": 3,
  "FOLLOW": 4,
  "LIKE_PAGE": 4,
}
def _load_task_plan(s: Session, task_ids: list[int], campaign_id: int) -> dict[str, Any]:
  task_objs = s.query(SeedingTask).filter(SeedingTask.id.in_(task_ids)).all() if task_ids else []
  task_objs.sort(key=lambda t: _ACTION_PRIORITY.get(t.action, 99))
  task_info_by_id = {
    t.id: {
      "id": t.id,
      "action": t.action,
      "reaction": t.reaction or "LIKE",
      "target_id": t.target_id,
      "comment_id": t.comment_id,
      "status": t.status,
    }
    for t in task_objs
  }
  target_ids = {t.target_id for t in task_objs}
  targets = s.query(SeedingTarget).filter(SeedingTarget.id.in_(target_ids)).all() if target_ids else []
  targets_by_id = {
    tg.id: {
      "id": tg.id,
      "url": tg.url,
      "target_type": tg.target_type or "POST",
    }
    for tg in targets
  }
  comment_ids = {t.comment_id for t in task_objs if t.comment_id}
  comments = (
    s.query(SeedingComment).filter(SeedingComment.id.in_(comment_ids)).all()
    if comment_ids
    else []
  )
  any_cmts = (
    s.query(SeedingComment)
    .filter(SeedingComment.campaign_id == campaign_id)
    .all()
  )
  return {
    "sorted_task_ids": [t.id for t in task_objs],
    "task_info_by_id": task_info_by_id,
    "targets_by_id": targets_by_id,
    "comments_by_id": {c.id: c.content for c in comments if c.content},
    "fallback_comments": [c.content for c in any_cmts if c.content],
  }
def _logged_in_bot(driver, uid: str, account_record):
  from modules.module_02_account_manager.automation.login_flow import ensure_logged_in
  result = ensure_logged_in(
    driver,
    uid=uid,
    password=decrypt_secret(account_record.password),
    two_fa=decrypt_secret(account_record.two_fa),
    cookie=account_record.cookie,
  )
  if not result.get("success"):
    reason = "Facebook yêu cầu xác minh tài khoản (checkpoint)." if result.get("checkpoint") else "Không thể đăng nhập Facebook."
    broadcast(
      "error",
      f"[{uid}] ❌ {reason} Đánh dấu thất bại các tác vụ của nick này.",
    )
    return None
  message = "Đã đăng nhập lại Facebook." if result.get("reloaded") else "Phiên đăng nhập Facebook sẵn sàng."
  broadcast("success", f"[{uid}] ✓ {message}")
  return FacebookSeedingBot(driver)
def _is_facebook_session_expired(message: str | None) -> bool:
  text = (message or "").strip().lower()
  return any(
    marker in text
    for marker in (
      "chưa đăng nhập facebook",
      "phiên đăng nhập hết hạn",
      "not logged in",
      "session expired",
    )
  )
def _execute_task(
  bot,
  uid: str,
  acc_label: str,
  info: dict[str, Any],
  target_info: dict[str, Any],
  comments_by_id: dict[int, str],
  fallback_comments: list[str],
  relogin=None,
) -> bool | None:
  tid = info["id"]
  with _scoped_db() as s:
    ut = s.query(SeedingTask).filter(SeedingTask.id == tid).first()
    if not ut or ut.status != "PENDING":
      return None
    ut.status = "RUNNING"
    ut.started_at = vn_now()
  comment_text = None
  def perform(current_bot):
    if info["action"] in ("FOLLOW", "LIKE_PAGE"):
      return current_bot.execute_follow(
        target_info["url"],
        target_type=target_info["target_type"] or "PAGE",
        account_name=acc_label,
        callback=lambda m: broadcast("info", f"[{uid}] {m}"),
      )
    if info["action"] == "REACT":
      return current_bot.execute_react(
        target_info["url"],
        reaction_type=info["reaction"] or "LIKE",
        callback=lambda m: broadcast("info", f"[{uid}] {m}"),
      )
    if info["action"] == "COMMENT":
      nonlocal comment_text
      comment_text = "Tuyệt vời!"
      if info["comment_id"] and info["comment_id"] in comments_by_id:
        comment_text = comments_by_id[info["comment_id"]]
      elif fallback_comments:
        comment_text = random.choice(fallback_comments)
      return current_bot.execute_comment(
        target_info["url"],
        content=comment_text,
        callback=lambda m: broadcast("info", f"[{uid}] {m}"),
      )
    if info["action"] == "SHARE":
      return current_bot.execute_share(
        target_info["url"], callback=lambda m: broadcast("info", f"[{uid}] {m}")
      )
    return False, "Loại thao tác không được hỗ trợ"
  success, msg = perform(bot)
  if not success and relogin and _is_facebook_session_expired(msg):
    broadcast("warning", f"[{uid}] Phiên Facebook đã hết hạn; đang đăng nhập lại bằng luồng Module 2.")
    refreshed_bot = relogin()
    if refreshed_bot is not None:
      bot = refreshed_bot
      success, msg = perform(bot)
    else:
      msg = f"{msg}; đăng nhập lại Facebook không thành công"
  if success and "từ trước" not in (msg or ""):
    kept, why = bot.verify_action_kept(
      info["action"],
      target_type=target_info["target_type"] or "POST",
      comment_text=comment_text,
      callback=lambda m: broadcast("info", f"[{uid}] {m}"),
    )
    if not kept:
      success, msg = False, why
  with _scoped_db() as s:
    ut = s.query(SeedingTask).filter(SeedingTask.id == tid).first()
    if ut:
      ut.finished_at = vn_now()
      ut.error_message = msg
      if success:
        ut.status = "SUCCESS"
        broadcast("success", f"[{uid}] ✓ {msg}")
      else:
        ut.status = "FAILED"
        broadcast("error", f"[{uid}] ❌ {msg}")
  return bool(success)
def _process_account_tasks(
  campaign_id: int,
  uid: str,
  task_ids: list[int],
  delay_min: int,
  delay_max: int,
  owner: str | None = None,
  browser_pool: _BatchBrowserPool | None = None,
):
  delay_min, delay_max = sorted((max(0, delay_min or 0), max(0, delay_max or 0)))
  token = owner_context.set(owner) if owner else None
  driver = None
  session_key = None
  keep_driver = False
  account_counted = False
  try:
    _wait_if_paused(campaign_id)
    if _active_seeding_campaigns.get(campaign_id, {}).get("stop_requested"):
      with _scoped_db() as s:
        for tid in task_ids:
          rem_t = s.query(SeedingTask).filter(SeedingTask.id == tid).first()
          if rem_t and rem_t.status in ("PENDING", "RUNNING"):
            rem_t.status = "FAILED"
            rem_t.error_message = "Người dùng yêu cầu dừng chiến dịch (Đã dừng thủ công)"
            rem_t.finished_at = vn_now()
      return
    with _scoped_db() as s:
      account_record = s.query(Account).filter(Account.uid == uid).first()
      if not account_record:
        raise RuntimeError(f"Không tìm thấy tài khoản {uid} trong DB")
      proxy = account_record.proxy
      acc_label = account_record.profile_name or uid
      plan = _load_task_plan(s, task_ids, campaign_id)
    sorted_task_ids = plan["sorted_task_ids"]
    task_info_by_id = plan["task_info_by_id"]
    targets_by_id = plan["targets_by_id"]
    bot = None
    if browser_pool is not None:
      session_key = (owner, uid, proxy)
      driver = browser_pool.take(session_key)
      if driver is not None:
        candidate = FacebookSeedingBot(driver)
        if not candidate.is_browser_alive():
          _safe_close_seeding_driver(driver, uid=uid, owner=owner)
          driver = None
        elif candidate.is_facebook_session_alive():
          bot = candidate
          broadcast("info", f"[{uid}] ✓ Tiếp tục dùng phiên Facebook của link trước.", owner=owner)
    if driver is None:
      broadcast("info", f"[{uid}] 🚀 Khởi động trình duyệt Chrome Profile...")
      driver = create_driver(uid=uid, headless=False, proxy=proxy, scope="seeding")
    if bot is None:
      bot = _logged_in_bot(driver, uid, account_record)
    if bot is None:
      failed_any = False
      with _scoped_db() as s:
        for tid in task_ids:
          t = s.query(SeedingTask).filter(SeedingTask.id == tid).first()
          if t and t.status == "PENDING":
            t.status = "FAILED"
            t.error_message = "Không thể đăng nhập Facebook"
            t.finished_at = vn_now()
            failed_any = True
        if failed_any:
          _count_account_result(s, campaign_id, success=False)
          account_counted = True
      return
    account_has_failure = False
    for idx, tid in enumerate(sorted_task_ids):
      _wait_if_paused(campaign_id)
      if _active_seeding_campaigns.get(campaign_id, {}).get("stop_requested"):
        broadcast(
          "warning",
          f"[{uid}] Dừng tác vụ do người dùng yêu cầu dừng chiến dịch.",
          owner=owner,
        )
        account_has_failure = True
        with _scoped_db() as s:
          for remaining_tid in sorted_task_ids[idx:]:
            rem_task = (
              s.query(SeedingTask)
              .filter(SeedingTask.id == remaining_tid)
              .first()
            )
            if rem_task and rem_task.status in ("PENDING", "RUNNING"):
              rem_task.status = "FAILED"
              rem_task.error_message = (
                "Người dùng yêu cầu dừng chiến dịch (Đã dừng thủ công)"
              )
              rem_task.finished_at = vn_now()
        break
      info = task_info_by_id.get(tid)
      if not info:
        continue
      target_info = targets_by_id.get(info["target_id"])
      if not target_info:
        continue
      result = _execute_task(
        bot, uid, acc_label, info, target_info, plan["comments_by_id"], plan["fallback_comments"],
        relogin=lambda: _logged_in_bot(driver, uid, account_record),
      )
      if result is None:
        continue
      if not result:
        account_has_failure = True
      if idx < len(sorted_task_ids) - 1:
        next_id = sorted_task_ids[idx + 1]
        next_info = task_info_by_id.get(next_id)
        same_post = next_info is not None and next_info["target_id"] == info["target_id"]
        delay_s = random.randint(delay_min, delay_max)
        broadcast(
          "info",
          f"[{uid}] Nghỉ an toàn {delay_s}s trước "
          + ("thao tác tiếp theo trên bài viết này..." if same_post else "tác vụ tiếp theo..."),
        )
        _sleep_interruptible(campaign_id, delay_s)
      else:
        time.sleep(1.5)
    with _scoped_db() as s:
      _count_account_result(s, campaign_id, success=not account_has_failure)
      account_counted = True
    keep_driver = not _active_seeding_campaigns.get(campaign_id, {}).get("stop_requested")
  except Exception as e:
    logger.error(f"Error in _process_account_tasks for {uid}: {e}")
    is_stopped = _active_seeding_campaigns.get(campaign_id, {}).get(
      "stop_requested", False
    )
    if is_stopped:
      broadcast(
        "warning",
        f"[{uid}] Dừng tác vụ do người dùng yêu cầu dừng chiến dịch.",
        owner=owner,
      )
    else:
      broadcast("error", f"[{uid}] Lỗi luồng: {str(e)[:80]}", owner=owner)
    try:
      err_msg = (
        "Người dùng yêu cầu dừng chiến dịch (Đã dừng thủ công)"
        if is_stopped
        else f"Lỗi luồng: {str(e)[:80]}"
      )
      with _scoped_db() as s:
        for tid in task_ids:
          rem_t = s.query(SeedingTask).filter(SeedingTask.id == tid).first()
          if rem_t and rem_t.status in ("PENDING", "RUNNING"):
            rem_t.status = "FAILED"
            rem_t.error_message = err_msg
            rem_t.finished_at = vn_now()
        if not account_counted:
          _count_account_result(s, campaign_id, success=False)
          account_counted = True
    except Exception as cleanup_error:
      logger.error(f"Không ghi được kết quả lỗi luồng của {uid}: {cleanup_error}")
  finally:
    if browser_pool is not None and session_key is not None:
      browser_pool.release(session_key, driver, keep=keep_driver)
    elif driver:
      try:
        _safe_close_seeding_driver(driver, uid=uid, owner=owner)
      except Exception:
        pass
    if token:
      try:
        owner_context.reset(token)
      except Exception:
        pass
def _finalize_campaign(campaign_id: int, stop_requested: bool) -> None:
  db_end = SessionLocal()
  try:
    if stop_requested:
      _fail_remaining_campaign_tasks(
        db_end,
        campaign_id,
        reason="Người dùng yêu cầu dừng chiến dịch (Đã dừng thủ công)",
      )
      db_end.commit()
    camp_end = (
      db_end.query(SeedingCampaign)
      .filter(SeedingCampaign.id == campaign_id)
      .first()
    )
    if camp_end:
      camp_owner = str(camp_end.created_by) if camp_end.created_by is not None else None
      if stop_requested:
        camp_end.status = "STOPPED"
      elif camp_end.total_success == 0 and camp_end.total_failed > 0:
        camp_end.status = "FAILED"
      else:
        camp_end.status = "COMPLETED"
      camp_end.finished_at = vn_now()
      db_end.commit()
      if camp_end.status == "STOPPED":
        broadcast(
          "warning",
          f"⏹ ĐÃ DỪNG CHIẾN DỊCH #{campaign_id} ({camp_end.target_summary}): Thành công {camp_end.total_success}, Thất bại {camp_end.total_failed} (Các tác vụ còn lại đã dừng thủ công).",
          owner=camp_owner,
        )
      else:
        broadcast(
          "success" if camp_end.status == "COMPLETED" else "warning",
          f"🎉 KẾT THÚC CHIẾN DỊCH #{campaign_id} ({camp_end.target_summary}): Thành công {camp_end.total_success}, Thất bại {camp_end.total_failed}.",
          owner=camp_owner,
        )
  finally:
    db_end.close()
def _run_single_campaign(campaign_id: int):
  db = SessionLocal()
  tasks_by_uid: dict[str, list[int]] = {}
  delay_min = 30
  delay_max = 60
  has_tasks = False
  camp_owner = None
  try:
    campaign = (
      db.query(SeedingCampaign).filter(SeedingCampaign.id == campaign_id).first()
    )
    if not campaign:
      return
    camp_owner = (
      str(campaign.created_by) if campaign.created_by is not None else None
    )
    if (
      _active_seeding_campaigns.get(campaign_id, {}).get("stop_requested")
      or campaign.status == "STOPPED"
    ):
      _fail_remaining_campaign_tasks(
        db,
        campaign_id,
        reason="Người dùng yêu cầu dừng chiến dịch (Đã dừng thủ công)",
      )
      db.commit()
      return
    campaign.status = "RUNNING"
    campaign.started_at = vn_now()
    db.commit()
    _active_seeding_campaigns[campaign_id] = {
      "stop_requested": False,
      "running": True,
    }
    broadcast(
      "info",
      f"🚀 BẮT ĐẦU CHẠY CHIẾN DỊCH SEEDING #{campaign_id}: {campaign.target_summary}",
      owner=camp_owner,
    )
    tasks = (
      db.query(SeedingTask)
      .filter(
        SeedingTask.campaign_id == campaign_id, SeedingTask.status == "PENDING"
      )
      .order_by(SeedingTask.id.asc())
      .all()
    )
    if not tasks:
      all_tasks_count = (
        db.query(SeedingTask)
        .filter(SeedingTask.campaign_id == campaign_id)
        .count()
      )
      if all_tasks_count == 0:
        broadcast(
          "info",
          f"Chiến dịch #{campaign_id} không có tác vụ nào cần chạy.",
          owner=camp_owner,
        )
        chain = _batch_campaign_chains.get(campaign_id, [])
        if campaign_id in chain:
          chain.remove(campaign_id)
        _batch_campaign_chains.pop(campaign_id, None)
        db.delete(campaign)
        db.commit()
        return
      else:
        is_stop = (
          _active_seeding_campaigns.get(campaign_id, {}).get("stop_requested")
          or campaign.status == "STOPPED"
        )
        if is_stop:
          campaign.status = "STOPPED"
          campaign.finished_at = vn_now()
          db.commit()
          broadcast(
            "warning",
            f"⏹ Chiến dịch #{campaign_id} ({campaign.target_summary}) đã dừng theo yêu cầu của người dùng.",
            owner=camp_owner,
          )
        else:
          campaign.status = "FAILED"
          campaign.finished_at = vn_now()
          db.commit()
          broadcast(
            "warning",
            f"⚠️ Chiến dịch #{campaign_id} ({campaign.target_summary}): Tất cả {campaign.total_planned} tài khoản đều thất bại do đã tương tác với link này từ trước.",
            owner=camp_owner,
          )
        return
    for t in tasks:
      tasks_by_uid.setdefault(t.account_uid, []).append(t.id)
    has_tasks = True
    delay_min = 30 if campaign.delay_seconds_min is None else campaign.delay_seconds_min
    delay_max = 60 if campaign.delay_seconds_max is None else campaign.delay_seconds_max
  finally:
    db.close()
  if not has_tasks or not tasks_by_uid:
    _active_seeding_campaigns.pop(campaign_id, None)
    return
  max_workers = _campaign_threads.get(campaign_id, DEFAULT_CHROME_THREADS)
  broadcast(
    "info",
    f"⚙️ Điều phối tự động với {max_workers} luồng Chrome song song trên {len(tasks_by_uid)} tài khoản.",
    owner=camp_owner,
  )
  try:
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
      futures = []
      for uid, t_ids in tasks_by_uid.items():
        if _active_seeding_campaigns.get(campaign_id, {}).get("stop_requested"):
          break
        f = executor.submit(
          _process_account_tasks,
          campaign_id=campaign_id,
          uid=uid,
          task_ids=t_ids,
          delay_min=delay_min,
          delay_max=delay_max,
          owner=camp_owner,
        )
        futures.append(f)
      for future in as_completed(futures):
        try:
          future.result()
        except Exception as ex:
          logger.error(f"Worker future exception: {ex}")
    _finalize_campaign(
      campaign_id, bool(_active_seeding_campaigns.get(campaign_id, {}).get("stop_requested"))
    )
  finally:
    _active_seeding_campaigns.pop(campaign_id, None)
def _campaign_status(campaign_id: int) -> str | None:
  db = SessionLocal()
  try:
    row = (
      db.query(SeedingCampaign.status)
      .filter(SeedingCampaign.id == campaign_id)
      .first()
    )
    return row[0] if row else None
  finally:
    db.close()
def _rest_before_next_post(chain: list[int], next_cid: int) -> bool:
  db = SessionLocal()
  try:
    camp = db.query(SeedingCampaign).filter(SeedingCampaign.id == next_cid).first()
    if not camp or camp.campaign_type != "POST":
      return True
    lo = 30 if camp.delay_seconds_min is None else camp.delay_seconds_min
    hi = 60 if camp.delay_seconds_max is None else camp.delay_seconds_max
    owner = str(camp.created_by) if camp.created_by is not None else None
  finally:
    db.close()
  lo, hi = sorted((max(0, lo), max(0, hi)))
  delay_s = random.randint(lo, hi)
  broadcast("info", f"⏳ Nghỉ an toàn {delay_s}s trước khi sang bài viết tiếp theo...", owner=owner)
  for sec in range(delay_s):
    if any(_active_seeding_campaigns.get(c, {}).get("stop_requested", False) for c in chain):
      return False
    if sec % 5 == 0 and _campaign_status(next_cid) == "STOPPED":
      return False
    while _is_paused(next_cid):
      if any(_active_seeding_campaigns.get(c, {}).get("stop_requested", False) for c in chain):
        return False
      time.sleep(1)
    time.sleep(1)
  return True
def _wait_until_start(chain: list[int], start_at: datetime, owner: str | None) -> bool:
  if vn_now() >= start_at:
    return True
  broadcast("info", f"⏰ Lô seeding đã hẹn giờ, sẽ chạy lúc {start_at.strftime('%H:%M %d/%m/%Y')}.", owner=owner)
  sec = 0
  while vn_now() < start_at:
    if any(_active_seeding_campaigns.get(c, {}).get("stop_requested", False) for c in chain):
      return False
    if sec % 5 == 0 and _campaign_status(chain[0]) == "STOPPED":
      return False
    time.sleep(1)
    sec += 1
  broadcast("info", "⏰ Tới giờ hẹn — bắt đầu chạy lô seeding.", owner=owner)
  return True
SEEDING_TYPE_LABELS = {"POST": "Bài viết", "PAGE": "Page", "PROFILE": "Trang cá nhân"}
def _find_running_campaign(db: Session, user_id: int | None, campaign_type: str | None = None):
  ids = [cid for chain in list(_running_batches.values()) for cid in chain]
  if not ids:
    return None
  q = db.query(SeedingCampaign).filter(
    SeedingCampaign.id.in_(ids), SeedingCampaign.status.in_(["RUNNING", "PENDING"])
  )
  if campaign_type:
    q = q.filter(SeedingCampaign.campaign_type == campaign_type.upper())
  if user_id is not None:
    q = q.filter(SeedingCampaign.created_by == user_id)
  return q.order_by(SeedingCampaign.id.asc()).first()
def _running_conflict_detail(camp: SeedingCampaign) -> str:
  label = SEEDING_TYPE_LABELS.get(camp.campaign_type, camp.campaign_type)
  return f"Đang chạy seeding {label} #{camp.id}. Hãy dừng lô đó trước khi bắt đầu seeding mới."
class _BatchStop:
  def __init__(self, chain: list[int]):
    self.chain = chain
    self.flag = False
  def __call__(self) -> bool:
    if not self.flag and any(
      _active_seeding_campaigns.get(c, {}).get("stop_requested", False) for c in list(self.chain)
    ):
      self.flag = True
    return self.flag
def _wait_batch_pause(stopped: _BatchStop, campaign_id: int) -> bool:
  while _is_paused(campaign_id) and not stopped():
    time.sleep(1)
  return not stopped()
def _sleep_batch(stopped: _BatchStop, campaign_id: int, seconds: int) -> bool:
  remaining = max(0, int(seconds))
  while remaining > 0:
    if stopped():
      return False
    if _is_paused(campaign_id):
      time.sleep(1)
      continue
    time.sleep(1)
    remaining -= 1
  return not stopped()
def _begin_batch_campaign(campaign_id: int, owner: str | None, label: str) -> None:
  summary = f"#{campaign_id}"
  with _scoped_db() as s:
    camp = s.query(SeedingCampaign).filter(SeedingCampaign.id == campaign_id).first()
    if camp:
      camp.status = "RUNNING"
      camp.started_at = vn_now()
      summary = camp.target_summary or summary
  entry = _active_seeding_campaigns.setdefault(campaign_id, {"stop_requested": False})
  entry["running"] = True
  broadcast("info", f"🚀 BẮT ĐẦU CHẠY CHIẾN DỊCH SEEDING #{campaign_id} ({label}): {summary}", owner=owner)
def _fail_account_tasks(campaign_id: int, uid: str, reason: str) -> int:
  with _scoped_db() as s:
    rows = (
      s.query(SeedingTask)
      .filter(
        SeedingTask.campaign_id == campaign_id,
        SeedingTask.account_uid == uid,
        SeedingTask.status.in_(["PENDING", "RUNNING"]),
      )
      .all()
    )
    for t in rows:
      t.status = "FAILED"
      t.error_message = reason
      t.finished_at = vn_now()
    return len(rows)
def _process_account_block(
  chain: list[int],
  uid: str,
  campaign_ids: list[int],
  stopped: _BatchStop,
  block_no: int,
  block_total: int,
) -> None:
  first = campaign_ids[0]
  with _scoped_db() as s:
    camp = s.query(SeedingCampaign).filter(SeedingCampaign.id == first).first()
    owner = str(camp.created_by) if camp and camp.created_by is not None else None
    lo = 30 if not camp or camp.delay_seconds_min is None else camp.delay_seconds_min
    hi = 60 if not camp or camp.delay_seconds_max is None else camp.delay_seconds_max
  delay_min, delay_max = sorted((max(0, lo or 0), max(0, hi or 0)))
  token = owner_context.set(owner) if owner else None
  driver = None
  finished: set[int] = set()
  counted: set[int] = set()
  current: int | None = None
  try:
    if not _wait_batch_pause(stopped, first):
      return
    with _scoped_db() as s:
      account_record = s.query(Account).filter(Account.uid == uid).first()
      if not account_record:
        raise RuntimeError(f"Không tìm thấy tài khoản {uid} trong DB")
      proxy = account_record.proxy
      acc_label = account_record.profile_name or uid
    broadcast(
      "info",
      f"[{uid}] 📦 Khối {block_no}/{block_total}: {len(campaign_ids)} bài viết liên tiếp trên 1 phiên Chrome.",
      owner=owner,
    )
    broadcast("info", f"[{uid}] 🚀 Khởi động trình duyệt Chrome Profile...")
    driver = create_driver(uid=uid, headless=False, proxy=proxy, scope="seeding")
    bot = _logged_in_bot(driver, uid, account_record)
    if bot is None:
      for cid in campaign_ids:
        if stopped():
          break
        _fail_account_tasks(cid, uid, "Không thể đăng nhập Facebook")
        with _scoped_db() as s:
          _count_account_result(s, cid, success=False)
        counted.add(cid)
        _finalize_campaign(cid, stop_requested=False)
        finished.add(cid)
      return
    for pos, cid in enumerate(campaign_ids):
      if stopped():
        break
      if pos > 0:
        delay_s = random.randint(delay_min, delay_max)
        broadcast("info", f"[{uid}] ⏳ Nghỉ an toàn {delay_s}s trước khi sang bài viết tiếp theo...", owner=owner)
        if not _sleep_batch(stopped, cid, delay_s):
          break
      if not _wait_batch_pause(stopped, cid) or _campaign_status(cid) == "STOPPED":
        break
      current = cid
      _begin_batch_campaign(cid, owner, f"bài {pos + 1}/{len(campaign_ids)} của [{acc_label}]")
      with _scoped_db() as s:
        task_ids = [
          tid
          for (tid,) in s.query(SeedingTask.id)
          .filter(
            SeedingTask.campaign_id == cid,
            SeedingTask.account_uid == uid,
            SeedingTask.status == "PENDING",
          )
          .all()
        ]
        plan = _load_task_plan(s, task_ids, cid)
      has_failure = False
      ids = plan["sorted_task_ids"]
      for j, tid in enumerate(ids):
        if not _wait_batch_pause(stopped, cid):
          has_failure = True
          break
        info = plan["task_info_by_id"].get(tid)
        target_info = plan["targets_by_id"].get(info["target_id"]) if info else None
        if not info or not target_info:
          continue
        result = _execute_task(
          bot, uid, acc_label, info, target_info, plan["comments_by_id"], plan["fallback_comments"],
          relogin=lambda: _logged_in_bot(driver, uid, account_record),
        )
        if result is None:
          continue
        if not result:
          has_failure = True
        if j < len(ids) - 1:
          delay_s = random.randint(delay_min, delay_max)
          broadcast("info", f"[{uid}] Nghỉ an toàn {delay_s}s trước thao tác tiếp theo trên bài viết này...")
          if not _sleep_batch(stopped, cid, delay_s):
            has_failure = True
            break
      with _scoped_db() as s:
        _count_account_result(s, cid, success=not has_failure and not stopped())
      counted.add(cid)
      _finalize_campaign(cid, stop_requested=stopped())
      finished.add(cid)
      _active_seeding_campaigns.pop(cid, None)
      current = None
    if not stopped():
      time.sleep(1.5)
  except Exception as e:
    logger.error(f"Error in _process_account_block for {uid}: {e}")
    is_stopped = stopped()
    if is_stopped:
      broadcast("warning", f"[{uid}] Dừng tác vụ do người dùng yêu cầu dừng chiến dịch.", owner=owner)
    else:
      broadcast("error", f"[{uid}] Lỗi luồng: {str(e)[:80]}", owner=owner)
    err_msg = (
      "Người dùng yêu cầu dừng chiến dịch (Đã dừng thủ công)" if is_stopped else f"Lỗi luồng: {str(e)[:80]}"
    )
    for cid in campaign_ids:
      if cid in finished:
        continue
      try:
        _fail_account_tasks(cid, uid, err_msg)
        if cid not in counted:
          with _scoped_db() as s:
            _count_account_result(s, cid, success=False)
          counted.add(cid)
        _finalize_campaign(cid, stop_requested=is_stopped)
        finished.add(cid)
      except Exception as cleanup_error:
        logger.error(f"Không ghi được kết quả lỗi luồng của {uid} (chiến dịch #{cid}): {cleanup_error}")
  finally:
    if current is not None:
      _active_seeding_campaigns.pop(current, None)
    if driver:
      try:
        _safe_close_seeding_driver(driver, uid=uid, owner=owner)
      except Exception:
        pass
    if token:
      try:
        owner_context.reset(token)
      except Exception:
        pass
def _run_rotation_batch(chain: list[int], threads: int) -> bool:
  stopped = _BatchStop(chain)
  db = SessionLocal()
  try:
    rows = (
      db.query(SeedingTask.campaign_id, SeedingTask.account_uid)
      .filter(SeedingTask.campaign_id.in_(list(chain)), SeedingTask.status == "PENDING")
      .distinct()
      .all()
    )
    owner_row = db.query(SeedingCampaign.created_by).filter(SeedingCampaign.id == chain[0]).first()
  finally:
    db.close()
  owner = str(owner_row[0]) if owner_row and owner_row[0] is not None else None
  uids_by_cid: dict[int, set[str]] = {}
  for cid, uid in rows:
    uids_by_cid.setdefault(cid, set()).add(uid)
  for cid in list(chain):
    if stopped():
      return True
    if len(uids_by_cid.get(cid, ())) != 1:
      _run_single_campaign(cid)
  runnable = [cid for cid in list(chain) if len(uids_by_cid.get(cid, ())) == 1]
  blocks = [
    (uid, [runnable[i] for i in idxs])
    for uid, idxs in rotation_blocks([next(iter(uids_by_cid[cid])) for cid in runnable])
  ]
  if not blocks:
    return stopped()
  lanes = max(1, min(MAX_CHROME_THREADS, int(threads or DEFAULT_CHROME_THREADS)))
  broadcast(
    "info",
    f"⚙️ Chia xoay vòng: {len(runnable)} bài · {len({u for u, _ in blocks})} tài khoản · {len(blocks)} khối · "
    f"{lanes} luồng Chrome song song.",
    owner=owner,
  )
  pending = list(enumerate(blocks, start=1))
  busy: set[str] = set()
  running: dict[Any, str] = {}
  with ThreadPoolExecutor(max_workers=lanes) as executor:
    while pending or running:
      if not stopped() and not _is_paused(chain[0]):
        while pending and len(running) < lanes:
          pick = next((k for k, (_, (u, _)) in enumerate(pending) if u not in busy), None)
          if pick is None:
            break
          block_no, (uid, cids) = pending.pop(pick)
          busy.add(uid)
          future = executor.submit(
            _process_account_block, chain, uid, cids, stopped, block_no, len(blocks)
          )
          running[future] = uid
      if not running:
        if stopped() or not pending:
          break
        time.sleep(1)
        continue
      done, _ = wait(list(running), timeout=1, return_when=FIRST_COMPLETED)
      for future in done:
        busy.discard(running.pop(future))
        try:
          future.result()
        except Exception as ex:
          logger.error(f"Rotation block exception: {ex}")
  return stopped()
def _run_account_groups(chain: list[int], threads: int) -> bool:
  with _scoped_db() as db:
    campaigns = {
      row.id: row
      for row in db.query(
        SeedingCampaign.id, SeedingCampaign.campaign_type, SeedingCampaign.created_by,
        SeedingCampaign.status, SeedingCampaign.delay_seconds_min, SeedingCampaign.delay_seconds_max,
      ).filter(SeedingCampaign.id.in_(chain)).all()
    }
    if not campaigns or any(row.campaign_type not in SEEDING_TYPE_LABELS for row in campaigns.values()):
      return False
    rows = db.query(SeedingTask.campaign_id, SeedingTask.account_uid, SeedingTask.id).filter(
      SeedingTask.campaign_id.in_(chain), SeedingTask.status == "PENDING"
    ).order_by(SeedingTask.id).all()
  campaign_ids = [cid for cid in chain if cid in campaigns and campaigns[cid].status != "STOPPED"]
  tasks_by_campaign: dict[int, dict[str, list[int]]] = {cid: {} for cid in campaign_ids}
  accounts: dict[str, None] = {}
  for cid, uid, tid in rows:
    if cid in tasks_by_campaign:
      tasks_by_campaign[cid].setdefault(uid, []).append(tid)
      accounts.setdefault(uid, None)
  stopped = _BatchStop(chain)
  lanes = max(1, min(MAX_CHROME_THREADS, threads))
  ordered_uids = list(accounts)
  remaining = {cid: len(tasks_by_campaign[cid]) for cid in campaign_ids}
  started: set[int] = set()
  finished: set[int] = set()
  try:
    for cid in campaign_ids:
      if not remaining[cid] and not stopped():
        _run_single_campaign(cid)
        finished.add(cid)
    for start in range(0, len(ordered_uids), lanes):
      if stopped():
        break
      group = ordered_uids[start:start + lanes]
      pool = _BatchBrowserPool(lanes)
      try:
        with ThreadPoolExecutor(max_workers=lanes) as executor:
          ran_campaign = False
          for cid in campaign_ids:
            assigned = tasks_by_campaign[cid]
            tasks = [(uid, assigned[uid]) for uid in group if uid in assigned]
            if not tasks:
              continue
            if not _wait_batch_pause(stopped, cid):
              break
            campaign = campaigns[cid]
            owner = str(campaign.created_by) if campaign.created_by is not None else None
            lo = 30 if campaign.delay_seconds_min is None else campaign.delay_seconds_min
            hi = 60 if campaign.delay_seconds_max is None else campaign.delay_seconds_max
            lo, hi = sorted((max(0, lo), max(0, hi)))
            if ran_campaign:
              delay = random.randint(lo, hi)
              broadcast("info", f"⏳ Nghỉ {delay}s trước khi nhóm chuyển sang link tiếp theo.", owner=owner)
              if not _sleep_batch(stopped, cid, delay):
                break
            if cid not in started:
              _begin_batch_campaign(cid, owner, "chạy theo nhóm tài khoản")
              started.add(cid)
            futures = [
              executor.submit(_process_account_tasks, cid, uid, tids, lo, hi, owner, pool)
              for uid, tids in tasks
            ]
            for future in as_completed(futures):
              future.result()
            ran_campaign = True
            if stopped():
              break
            remaining[cid] -= len(tasks)
            if remaining[cid] == 0:
              _finalize_campaign(cid, stop_requested=False)
              finished.add(cid)
      finally:
        pool.close()
    if stopped():
      for cid in campaign_ids:
        if cid not in finished:
          _finalize_campaign(cid, stop_requested=True)
  finally:
    for cid in chain:
      _active_seeding_campaigns.pop(cid, None)
  return True
def _execute_campaign_runner(initial_campaign_id: int):
  chain = _batch_campaign_chains.get(initial_campaign_id, [initial_campaign_id])
  batch = _batch_id(initial_campaign_id)
  _running_batches[initial_campaign_id] = chain
  try:
    chain_to_run = chain
    start_at = _batch_start_at.get(batch)
    if start_at is not None:
      db_owner = SessionLocal()
      try:
        row = db_owner.query(SeedingCampaign.created_by).filter(SeedingCampaign.id == chain[0]).first()
        owner = str(row[0]) if row and row[0] is not None else None
      finally:
        db_owner.close()
      if not _wait_until_start(chain, start_at, owner):
        chain_to_run = []
      _batch_start_at.pop(batch, None)
    if chain_to_run and _batch_rotation.get(initial_campaign_id):
      _run_rotation_batch(chain_to_run, _campaign_threads.get(initial_campaign_id, DEFAULT_CHROME_THREADS))
      chain_to_run = []
    if len(chain_to_run) > 1 and _run_account_groups(
      chain_to_run, _campaign_threads.get(initial_campaign_id, DEFAULT_CHROME_THREADS)
    ):
      return
    for idx, cid in enumerate(chain_to_run):
      if idx > 0 and not _rest_before_next_post(chain, cid):
        break
      while _is_paused(cid) and not any(
        _active_seeding_campaigns.get(c, {}).get("stop_requested", False) for c in chain
      ):
        time.sleep(1)
      stop_req = any(
        _active_seeding_campaigns.get(c, {}).get("stop_requested", False)
        for c in chain
      )
      if stop_req:
        break
      if idx > 0 and _campaign_status(cid) == "STOPPED":
        break
      _run_single_campaign(cid)
    stop_req = any(
      _active_seeding_campaigns.get(c, {}).get("stop_requested", False)
      for c in chain
    )
    if stop_req:
      db_cleanup = SessionLocal()
      try:
        for cid in chain:
          _fail_remaining_campaign_tasks(
            db_cleanup,
            cid,
            reason="Người dùng yêu cầu dừng chiến dịch (Đã dừng thủ công)",
          )
        db_cleanup.commit()
      finally:
        db_cleanup.close()
  finally:
    _running_batches.pop(initial_campaign_id, None)
    _paused_batches.discard(batch)
    _batch_start_at.pop(batch, None)
@router.post("/campaigns/{campaign_id}/start")
def start_seeding_campaign(
  campaign_id: int,
  background_tasks: BackgroundTasks,
  start_at: str | None = Query(None, description="Hẹn giờ chạy (giờ VN, YYYY-MM-DDTHH:MM); bỏ trống = chạy ngay"),
  request: Request = None,
  authorization: str | None = Header(None),
  db: Session = Depends(get_db),
):
  start_at_dt = None
  if start_at:
    try:
      start_at_dt = datetime.fromisoformat(start_at.strip()[:16])
    except ValueError:
      raise HTTPException(status_code=422, detail="Giờ hẹn không hợp lệ.")
    if start_at_dt > vn_now() + timedelta(days=30):
      raise HTTPException(status_code=422, detail="Chỉ hẹn giờ trong vòng 30 ngày.")
    if start_at_dt <= vn_now():
      start_at_dt = None
  campaign = (
    db.query(SeedingCampaign).filter(SeedingCampaign.id == campaign_id).first()
  )
  if not campaign:
    raise HTTPException(status_code=404, detail="Không tìm thấy chiến dịch")
  current_user = get_current_user_info(request, authorization)
  if current_user:
    role = (
      current_user.get("role") or current_user.get("_role_claim") or "user"
    ).lower()
    is_admin = role in ("admin", "superadmin", "administrator")
    if (
      not is_admin
      and campaign.created_by is not None
      and campaign.created_by != current_user["id"]
    ):
      raise HTTPException(
        status_code=403, detail="Bạn không có quyền điều khiển chiến dịch này"
      )
  if campaign_id in _active_seeding_campaigns and _active_seeding_campaigns[
    campaign_id
  ].get("running"):
    return {"message": "Chiến dịch đang chạy", "status": "RUNNING"}
  running = _find_running_campaign(db, campaign.created_by)
  if running and running.id not in _batch_campaign_chains.get(campaign_id, [campaign_id]):
    raise HTTPException(status_code=409, detail=_running_conflict_detail(running))
  fetch_job_id = running_post_fetch_job(campaign.created_by)
  if fetch_job_id:
    raise HTTPException(
      status_code=409,
      detail=f"Đang lấy bài viết từ page (lượt #{fetch_job_id}). Dừng lấy bài trước khi chạy seeding.",
    )
  if start_at_dt is not None:
    _batch_start_at[_batch_id(campaign_id)] = start_at_dt
  background_tasks.add_task(_execute_campaign_runner, campaign_id)
  return {
    "message": (
      f"Đã hẹn giờ chạy lúc {start_at_dt.strftime('%H:%M %d/%m/%Y')}" if start_at_dt else "Đã bắt đầu chạy chiến dịch"
    ),
    "campaign_id": campaign_id,
    "status": "RUNNING",
    "scheduled_at": start_at_dt.isoformat() if start_at_dt else None,
  }
@router.post("/campaigns/{campaign_id}/stop")
def stop_seeding_campaign(
  campaign_id: int,
  request: Request = None,
  authorization: str | None = Header(None),
  db: Session = Depends(get_db),
):
  campaign = (
    db.query(SeedingCampaign).filter(SeedingCampaign.id == campaign_id).first()
  )
  if not campaign:
    raise HTTPException(status_code=404, detail="Không tìm thấy chiến dịch")
  current_user = get_current_user_info(request, authorization)
  if current_user:
    role = (
      current_user.get("role") or current_user.get("_role_claim") or "user"
    ).lower()
    is_admin = role in ("admin", "superadmin", "administrator")
    if (
      not is_admin
      and campaign.created_by is not None
      and campaign.created_by != current_user["id"]
    ):
      raise HTTPException(
        status_code=403, detail="Bạn không có quyền dừng chiến dịch này"
      )
  chain = _batch_campaign_chains.get(campaign_id, [campaign_id])
  _paused_batches.discard(_batch_id(campaign_id))
  total_remaining_failed = 0
  for cid in chain:
    _active_seeding_campaigns.setdefault(cid, {})["stop_requested"] = True
    total_remaining_failed += _fail_remaining_campaign_tasks(
      db, cid, reason="Người dùng yêu cầu dừng chiến dịch (Đã dừng thủ công)"
    )
  db.commit()
  _close_scoped_seeding_drivers()
  camp_owner = str(campaign.created_by) if campaign.created_by is not None else None
  broadcast(
    "warning",
    f"⏹ Đã dừng khẩn cấp chiến dịch #{campaign_id}. Đã đánh dấu thất bại {total_remaining_failed} tác vụ chưa hoàn thành do dừng thủ công.",
    owner=camp_owner,
  )
  return {
    "message": f"Đã dừng chiến dịch. {total_remaining_failed} tác vụ còn lại đã được đánh dấu thất bại.",
    "campaign_id": campaign_id,
    "failed_tasks_count": total_remaining_failed,
  }
@router.post("/stop-all")
def stop_all_seeding(
  request: Request = None,
  authorization: str | None = Header(None),
  db: Session = Depends(get_db),
):
  current_user = get_current_user_info(request, authorization)
  is_user_limited = False
  allowed_user_id = None
  if current_user:
    role = (
      current_user.get("role") or current_user.get("_role_claim") or "user"
    ).lower()
    is_admin = role in ("admin", "superadmin", "administrator")
    if not is_admin:
      is_user_limited = True
      allowed_user_id = current_user["id"]
  campaign_ids = set()
  running_here = list(_active_seeding_campaigns.keys()) + [
    cid for chain in list(_running_batches.values()) for cid in chain
  ]
  for cid in running_here:
    campaign_ids.update(_batch_campaign_chains.get(cid, [cid]))
  if current_user and current_user.get("id") is not None:
    stuck_in_db = (
      db.query(SeedingCampaign.id)
      .filter(
        SeedingCampaign.status.in_(["PENDING", "RUNNING"]),
        SeedingCampaign.created_by == current_user["id"],
      )
      .all()
    )
    for (aid,) in stuck_in_db:
      campaign_ids.add(aid)
      campaign_ids.update(_batch_campaign_chains.get(aid, [aid]))
  stopped_ids = []
  total_remaining_failed = 0
  for cid in campaign_ids:
    c = db.query(SeedingCampaign).filter(SeedingCampaign.id == cid).first()
    if c:
      if is_user_limited and c.created_by != allowed_user_id:
        continue
      _paused_batches.discard(_batch_id(cid))
      _active_seeding_campaigns.setdefault(cid, {})["stop_requested"] = True
      total_remaining_failed += _fail_remaining_campaign_tasks(
        db, cid, reason="Người dùng yêu cầu dừng chiến dịch (Đã dừng thủ công)"
      )
      stopped_ids.append(cid)
  db.commit()
  if stopped_ids:
    _close_scoped_seeding_drivers()
  camp_owner = str(allowed_user_id) if allowed_user_id is not None else None
  broadcast(
    "warning",
    f"⏹ Đã dừng khẩn cấp {len(stopped_ids)} chiến dịch seeding. Đã đánh dấu thất bại {total_remaining_failed} tác vụ chưa hoàn thành do dừng thủ công.",
    owner=camp_owner,
  )
  return {
    "message": f"Đã dừng {len(stopped_ids)} chiến dịch seeding. {total_remaining_failed} tác vụ còn lại đã được đánh dấu thất bại.",
    "campaign_ids": sorted(stopped_ids),
    "failed_tasks_count": total_remaining_failed,
  }
@router.get("/campaigns/active")
def get_active_seeding_campaign(
  campaign_type: str | None = Query(None, description="PAGE | PROFILE | POST, bỏ trống = mọi loại"),
  request: Request = None,
  authorization: str | None = Header(None),
  db: Session = Depends(get_db),
):
  current_user = get_current_user_info(request, authorization)
  user_id = current_user.get("id") if current_user else None
  camp = _find_running_campaign(db, user_id, campaign_type)
  if not camp:
    return {"campaign_id": None, "campaign_type": None, "name": None, "batch_id": None, "paused": False, "scheduled_at": None}
  batch = _batch_id(int(camp.id))
  start_at = _batch_start_at.get(batch)
  return {
    "campaign_id": camp.id,
    "campaign_type": camp.campaign_type,
    "name": camp.target_summary,
    "batch_id": batch,
    "paused": batch in _paused_batches,
    "scheduled_at": start_at.isoformat() if start_at and start_at > vn_now() else None,
  }
@router.get("/campaigns")
def list_seeding_campaigns(
  campaign_type: str | None = Query(None, description="PAGE | PROFILE | POST | ALL"),
  status: str | None = Query(None, description="COMPLETED | RUNNING | FAILED | ALL"),
  search: str | None = Query(
    None, description="Tìm kiếm theo tên chiến dịch hoặc mục tiêu"
  ),
  from_date: str | None = Query(None),
  to_date: str | None = Query(None),
  user_id: int | None = Query(
    None, description="Lọc theo created_by (dành cho Admin)"
  ),
  all_records: bool = Query(
    False, description="Lấy toàn bộ bản ghi theo bộ lọc không giới hạn phân trang (dành cho xuất Excel)"
  ),
  terminal_only: bool = Query(
    False, description="Chỉ lấy chiến dịch đã kết thúc (dành cho trang lịch sử)"
  ),
  page: int = Query(1, ge=1),
  page_size: int = Query(10, ge=1, le=100000),
  request: Request = None,
  authorization: str | None = Header(None),
  db: Session = Depends(get_db),
):
  q = db.query(SeedingCampaign)
  if terminal_only:
    q = q.filter(SeedingCampaign.status.in_(
      ["SUCCESS", "COMPLETED", "FAILED", "STOPPED"]
    ))
  current_user = get_current_user_info(request, authorization)
  if current_user:
    role = (
      current_user.get("role") or current_user.get("_role_claim") or "user"
    ).lower()
    is_admin = role in ("admin", "superadmin", "administrator")
    if not is_admin:
      q = q.filter(SeedingCampaign.created_by == current_user["id"])
    else:
      if user_id is not None:
        q = q.filter(SeedingCampaign.created_by == user_id)
  else:
    if user_id is not None:
      q = q.filter(SeedingCampaign.created_by == user_id)
  if campaign_type and campaign_type.upper().strip() not in ("ALL", "TẤT CẢ", "TAT_CA", ""):
    q = q.filter(SeedingCampaign.campaign_type == campaign_type.upper().strip())
  if status and status.upper().strip() not in ("ALL", "TẤT CẢ", "TAT_CA", ""):
    clean_status = status.upper().strip()
    if clean_status in ("HOÀN THÀNH", "COMPLETED", "SUCCESS"):
      q = q.filter(SeedingCampaign.status.in_(["SUCCESS", "COMPLETED"]))
    elif clean_status in ("ĐANG CHẠY", "RUNNING"):
      q = q.filter(SeedingCampaign.status == "RUNNING")
    elif clean_status in ("KHÔNG HOÀN THÀNH", "FAILED", "STOPPED", "THẤT BẠI"):
      q = q.filter(SeedingCampaign.status.in_(["FAILED", "STOPPED"]))
  if search and search.strip():
    raw_search = search.strip()
    term = f"%{raw_search}%"
    clean_num = raw_search.lstrip("#")
    id_filters = []
    if clean_num.isdigit():
      id_filters.append(SeedingCampaign.id == int(clean_num))
    target_campaign_ids = (
      db.query(SeedingCampaignTarget.campaign_id)
      .outerjoin(SeedingTarget, SeedingCampaignTarget.target_id == SeedingTarget.id)
      .filter(
        or_(
          SeedingTarget.display_name.ilike(term),
          SeedingTarget.url.ilike(term),
          SeedingTarget.fb_id.ilike(term),
          SeedingCampaignTarget.display_name.ilike(term),
          SeedingCampaignTarget.target_url.ilike(term),
          SeedingCampaignTarget.note.ilike(term),
        )
      )
    )
    q = q.filter(
      or_(
        SeedingCampaign.id.in_(target_campaign_ids),
        *id_filters,
      )
    )
  if from_date and from_date.strip():
    try:
      q = q.filter(SeedingCampaign.created_at >= vn_date_bound(from_date.strip()))
    except Exception:
      pass
  if to_date and to_date.strip():
    try:
      q = q.filter(SeedingCampaign.created_at < vn_date_bound(to_date.strip(), end_of_day=True))
    except Exception:
      pass
  total = q.count()
  ordered_q = q.order_by(SeedingCampaign.created_at.desc(), SeedingCampaign.id.desc())
  if all_records:
    items = ordered_q.all()
  else:
    items = ordered_q.offset((page - 1) * page_size).limit(page_size).all()
  account_results_by_campaign: dict[int, list[tuple[int, int, int]]] = {}
  campaign_ids = [c.id for c in items]
  if campaign_ids:
    account_task_rows = (
      db.query(
        SeedingTask.campaign_id,
        SeedingTask.account_uid,
        func.count(SeedingTask.id),
        func.sum(case((SeedingTask.status == "SUCCESS", 1), else_=0)),
        func.sum(case((SeedingTask.status == "FAILED", 1), else_=0)),
      )
      .filter(SeedingTask.campaign_id.in_(campaign_ids))
      .group_by(SeedingTask.campaign_id, SeedingTask.account_uid)
      .all()
    )
    for campaign_id, _uid, task_count, success_count, failed_count in account_task_rows:
      account_results_by_campaign.setdefault(campaign_id, []).append(
        (int(task_count or 0), int(success_count or 0), int(failed_count or 0))
      )
  results = []
  for c in items:
    account_results = account_results_by_campaign.get(c.id)
    if account_results:
      successful_accounts = sum(
        1 for task_count, success_count, failed_count in account_results
        if task_count > 0 and success_count == task_count and failed_count == 0
      )
      failed_accounts = sum(
        1 for _task_count, _success_count, failed_count in account_results
        if failed_count > 0
      )
    else:
      successful_accounts = c.total_success or 0
      failed_accounts = c.total_failed or 0
    results.append(
      {
        "id": c.id,
        "created_by": c.created_by,
        "created_at": to_vn_iso(c.created_at),
        "created_at_display": to_vn_display(c.created_at),
        "name": c.target_summary,
        "campaign_type": c.campaign_type,
        "campaign_type_display": "Page"
        if c.campaign_type == "PAGE"
        else ("Trang cá nhân" if c.campaign_type == "PROFILE" else "Bài viết"),
        "target_summary": c.target_summary or "-",
        "actions": [
          a.strip() for a in (c.actions or "").split(",") if a.strip()
        ],
        "reactions": [
          r.strip() for r in (c.reactions or "").split(",") if r.strip()
        ],
        "account_count": c.account_count,
        "total_planned": c.total_planned,
        "total_success": successful_accounts,
        "total_failed": failed_accounts,
        "status": c.status,
        "status_display": "Hoàn thành"
        if c.status == "COMPLETED"
        else (
          "Đang chạy"
          if c.status == "RUNNING"
          else (
            "Không hoàn thành"
            if c.status in ("FAILED", "STOPPED")
            else "Chờ chạy"
          )
        ),
      }
    )
  return {"total": total, "page": page, "page_size": page_size if not all_records else total, "items": results}
@router.get("/campaigns/{campaign_id}/detail")
def get_seeding_campaign_detail(
  campaign_id: int,
  request: Request = None,
  authorization: str | None = Header(None),
  db: Session = Depends(get_db),
):
  campaign = (
    db.query(SeedingCampaign).filter(SeedingCampaign.id == campaign_id).first()
  )
  if not campaign:
    chain = _batch_campaign_chains.get(campaign_id, [])
    is_batch_active = False
    if chain:
      active_camps = (
        db.query(SeedingCampaign)
        .filter(
          SeedingCampaign.id.in_(chain),
          SeedingCampaign.status.in_(["RUNNING", "PENDING"]),
        )
        .count()
      )
      is_batch_active = active_camps > 0
    if is_batch_active:
      return {
        "id": campaign_id,
        "status": "RUNNING",
        "status_display": "Đang chạy",
        "is_batch_active": True,
      }
    raise HTTPException(status_code=404, detail="Không tìm thấy chiến dịch")
  current_user = get_current_user_info(request, authorization)
  if current_user:
    role = (
      current_user.get("role") or current_user.get("_role_claim") or "user"
    ).lower()
    is_admin = role in ("admin", "superadmin", "administrator")
    if (
      not is_admin
      and campaign.created_by is not None
      and campaign.created_by != current_user["id"]
    ):
      raise HTTPException(
        status_code=403, detail="Bạn không có quyền truy cập chiến dịch này"
      )
  targets_data = []
  for ct in campaign.campaign_targets:
    t = ct.target
    target_id = t.id if t else ct.target_id
    target_type = (t.target_type if t else None) or campaign.campaign_type
    fb_id = t.fb_id if t else None
    url = (t.url if t else None) or ct.target_url
    display_name = (t.display_name if t else None) or ct.display_name
    if not url or not display_name:
      first_task = next(
        (tk for tk in ct.tasks if tk.display_name or tk.target_url), None
      )
      if first_task:
        display_name = display_name or first_task.display_name
        url = url or first_task.target_url
    targets_data.append(
      {
        "target_id": target_id,
        "target_type": target_type,
        "fb_id": fb_id,
        "url": url,
        "display_name": display_name
        or (
          f"Page {fb_id}"
          if target_type == "PAGE"
          else (
            f"Trang cá nhân {fb_id}"
            if target_type == "PROFILE"
            else f"Bài viết {fb_id}"
          )
        )
        if fb_id
        else (display_name or "Mục tiêu"),
        "note": ct.note,
        "source": ct.source,
        "planned_count": ct.planned_count,
        "success_count": ct.success_count,
        "failed_count": ct.failed_count,
      }
    )
  tasks_data = []
  interactions_breakdown = {}
  task_uids = list(set(tk.account_uid for tk in campaign.tasks if tk.account_uid))
  acc_map = {}
  if task_uids:
    try:
      acc_records = db.query(Account).filter(Account.uid.in_(task_uids)).all()
      for a in acc_records:
        acc_map[a.uid] = a.profile_name or a.uid
    except Exception:
      pass
  for tk in campaign.tasks:
    acc_name = acc_map.get(tk.account_uid, "Tài khoản")
    st_disp = "Chờ chạy"
    if tk.status == "SUCCESS":
      st_disp = "Thành công"
    elif tk.status == "FAILED":
      st_disp = "Thất bại"
    elif tk.status == "RUNNING":
      st_disp = "Đang chạy"
    action_disp = tk.action
    if tk.action == "REACT":
      react_label = tk.reaction or "LIKE"
      action_disp = f"Cảm xúc {react_label}"
      if tk.status == "SUCCESS":
        interactions_breakdown[react_label] = (
          interactions_breakdown.get(react_label, 0) + 1
        )
    elif tk.action == "FOLLOW":
      action_disp = "Theo dõi"
      if tk.status == "SUCCESS":
        interactions_breakdown["FOLLOW"] = (
          interactions_breakdown.get("FOLLOW", 0) + 1
        )
    elif tk.action == "COMMENT":
      action_disp = "Bình luận"
      if tk.status == "SUCCESS":
        interactions_breakdown["COMMENT"] = (
          interactions_breakdown.get("COMMENT", 0) + 1
        )
    elif tk.action == "SHARE":
      action_disp = "Chia sẻ"
      if tk.status == "SUCCESS":
        interactions_breakdown["SHARE"] = (
          interactions_breakdown.get("SHARE", 0) + 1
        )
    tasks_data.append(
      {
        "id": tk.id,
        "task_id": tk.id,
        "account_uid": tk.account_uid,
        "account_name": acc_name,
        "target_id": tk.target_id,
        "display_name": tk.display_name
        or (tk.target.display_name if tk.target else None),
        "target_url": tk.target_url or (tk.target.url if tk.target else None),
        "action": tk.action,
        "action_display": action_disp,
        "reaction": tk.reaction,
        "comment_content": tk.comment.content if tk.comment else None,
        "status": tk.status,
        "status_display": st_disp,
        "error_message": tk.error_message,
        "started_at": to_vn_iso(tk.started_at),
        "finished_at": to_vn_iso(tk.finished_at),
      }
    )
  actions_list = [a.strip() for a in (campaign.actions or "").split(",") if a.strip()]
  reactions_list = [
    r.strip() for r in (campaign.reactions or "").split(",") if r.strip()
  ]
  comments_list = [c.content for c in campaign.comments]
  is_batch_active = False
  chain = _batch_campaign_chains.get(campaign.id, [campaign.id])
  if chain:
    active_camps = (
      db.query(SeedingCampaign)
      .filter(
        SeedingCampaign.id.in_(chain),
        SeedingCampaign.status.in_(["RUNNING", "PENDING"]),
      )
      .count()
    )
    is_batch_active = (active_camps > 0) or any(
      _active_seeding_campaigns.get(cid, {}).get("running", False)
      for cid in chain
    )
  effective_status = "RUNNING" if is_batch_active else campaign.status
  effective_status_display = (
    "Đang chạy"
    if is_batch_active
    else (
      "Hoàn thành"
      if campaign.status == "COMPLETED"
      else (
        "Đang chạy"
        if campaign.status == "RUNNING"
        else (
          "Không hoàn thành"
          if campaign.status in ("FAILED", "STOPPED")
          else "Chờ chạy"
        )
      )
    )
  )
  first_task = campaign.tasks[0] if campaign.tasks else None
  primary_target_url = (
    (targets_data[0]["url"] if targets_data else None)
    or (first_task.target_url if first_task else None)
    or ""
  )
  primary_target_name = (
    (targets_data[0]["display_name"] if targets_data else None)
    or (first_task.display_name if first_task else None)
    or campaign.target_summary
  )
  return {
    "id": campaign.id,
    "created_by": campaign.created_by,
    "name": primary_target_name or campaign.target_summary,
    "campaign_type": campaign.campaign_type,
    "campaign_type_display": "Page"
    if campaign.campaign_type == "PAGE"
    else ("Trang cá nhân" if campaign.campaign_type == "PROFILE" else "Bài viết"),
    "actions": actions_list,
    "reactions": reactions_list,
    "comments": comments_list,
    "interactions_breakdown": interactions_breakdown,
    "status": effective_status,
    "status_display": effective_status_display,
    "is_batch_active": is_batch_active,
    "created_at_display": to_vn_display(campaign.created_at),
    "total_planned": campaign.total_planned,
    "total_success": campaign.total_success,
    "total_failed": campaign.total_failed,
    "account_count": campaign.account_count,
    "primary_target_url": primary_target_url,
    "primary_target_name": primary_target_name,
    "targets": targets_data,
    "tasks": tasks_data,
  }
@router.get("/stats")
def get_seeding_stats(
  user_id: int | None = Query(None, description="Lọc theo user id (Admin)"),
  request: Request = None,
  authorization: str | None = Header(None),
  db: Session = Depends(get_db),
):
  current_user = get_current_user_info(request, authorization)
  q = db.query(SeedingCampaign)
  sums_q = db.query(
    func.coalesce(func.sum(SeedingCampaign.total_planned), 0),
    func.coalesce(func.sum(SeedingCampaign.total_success), 0),
    func.coalesce(func.sum(SeedingCampaign.total_failed), 0),
  )
  terminal_statuses = ["SUCCESS", "COMPLETED", "FAILED", "STOPPED"]
  q = q.filter(SeedingCampaign.status.in_(terminal_statuses))
  sums_q = sums_q.filter(SeedingCampaign.status.in_(terminal_statuses))
  if current_user:
    role = (
      current_user.get("role") or current_user.get("_role_claim") or "user"
    ).lower()
    is_admin = role in ("admin", "superadmin", "administrator")
    if not is_admin:
      q = q.filter(SeedingCampaign.created_by == current_user["id"])
      sums_q = sums_q.filter(SeedingCampaign.created_by == current_user["id"])
    elif user_id is not None:
      q = q.filter(SeedingCampaign.created_by == user_id)
      sums_q = sums_q.filter(SeedingCampaign.created_by == user_id)
  elif user_id is not None:
    q = q.filter(SeedingCampaign.created_by == user_id)
    sums_q = sums_q.filter(SeedingCampaign.created_by == user_id)
  total_campaigns = q.count()
  sums = sums_q.first()
  total_interactions = int(sums[0]) if sums else 0
  total_success = int(sums[1]) if sums else 0
  total_failed = int(sums[2]) if sums else 0
  return {
    "total_campaigns": total_campaigns,
    "total_interactions": total_interactions,
    "total_success": total_success,
    "total_failed": total_failed,
  }