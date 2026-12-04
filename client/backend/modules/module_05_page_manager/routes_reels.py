import os
import sys
import json
import asyncio
import queue
import threading
from typing import List, Dict, Any, Optional
from pydantic import BaseModel
from fastapi import APIRouter, HTTPException, Query, Request, Depends
from fastapi.responses import StreamingResponse
from core.database.connection import db
from modules.module_02_account_manager.api.router import scoped_owner
from modules.module_02_account_manager.context import owner_context
from modules.module_05_page_manager.reels_service import (
  scan_root_directory, auto_match_folders
)
from modules.module_05_page_manager.reels_runner import ReelsTaskRunner
router = APIRouter(
  prefix="/pages/reels",
  tags=["Module 05 Reels"]
)
def get_current_owner(request: Optional[Request] = None) -> Optional[str]:
  owner = owner_context.get()
  if owner:
    return str(owner).strip()
  if request:
    auth_user = request.headers.get("x-auth-user-id") or request.headers.get("x-user-id")
    if auth_user:
      return str(auth_user).strip()
  return None
def require_owner():
  owner = owner_context.get()
  if not owner:
    raise HTTPException(401, "Phiên đăng nhập không hợp lệ.")
  return str(owner)
def current_runner():
  return ReelsTaskRunner(require_owner())
class SelectFolderRequest(BaseModel):
  initial_dir: Optional[str] = None
class ScanFoldersRequest(BaseModel):
  root_dir: str
class PageTargetConfig(BaseModel):
  page_id: str
  page_name: str = ""
  account_uid: Optional[str] = None
  access_token: str = ""
  folder_name: Optional[str] = ""
class StartJobRequest(BaseModel):
  root_dir: str
  pages_config: List[PageTargetConfig]
  schedule_enabled: bool = False
  schedule_times: List[str] = []
  sleep_min: int = 600
  sleep_max: int = 900
@router.get("/accounts-pages", dependencies=[Depends(scoped_owner)])
def get_accounts_and_pages(request: Request):
  owner = get_current_owner(request)
  if not owner:
    return {"success": True, "accounts": []}
  try:
    pages_raw = db.fetch_all(
      "SELECT id, page_id, page_name, account_uid, category, status, reels_folder, web_connection_id FROM pages WHERE user_id = %s ORDER BY id DESC",
      (owner,)
    )
  except Exception as e:
    pages_raw = []
  acc_map = {}
  try:
    accounts_raw = db.fetch_all(
      "SELECT uid, profile_name, avatar_url, status, login_status FROM accounts WHERE user_id = %s ORDER BY id DESC",
      (owner,)
    )
    for acc in accounts_raw:
      acc_map[str(acc["uid"])] = acc
  except Exception:
    pass
  web_map = {str(row["id"]): row for row in db.fetch_all(
    "SELECT id, facebook_name FROM meta_web_connections WHERE user_id = %s", (owner,)
  )}
  grouped: Dict[str, Dict[str, Any]] = {}
  for p in pages_raw:
    uid = str(p.get("account_uid") or "").strip()
    web_info = web_map.get(str(p.get("web_connection_id")))
    group_key = f"web:{p['web_connection_id']}" if web_info else uid or "unknown"
    if group_key not in grouped:
      acc_info = acc_map.get(uid, {})
      grouped[group_key] = {
        "group_key": group_key,
        "manager_kind": "web" if web_info else "account",
        "web_connection_id": p.get("web_connection_id"),
        "account_uid": uid if uid else None,
        "account_name": web_info["facebook_name"] if web_info else acc_info.get("profile_name") or (f"Tài khoản {uid}" if uid else "Chưa gán tài khoản"),
        "avatar_url": acc_info.get("avatar_url") or "",
        "login_status": "CONNECTED" if web_info else acc_info.get("login_status") or "LOGGED_IN",
        "pages": []
      }
    grouped[group_key]["pages"].append({
      "id": p.get("id"),
      "page_id": str(p.get("page_id")),
      "page_name": p.get("page_name") or f"Page {p.get('page_id')}",
      "category": p.get("category") or "",
      "status": p.get("status") or "ACTIVE",
      "reels_folder": p.get("reels_folder") or "",
    })
  for uid, acc in acc_map.items():
    if uid not in grouped:
      grouped[uid] = {
        "group_key": uid,
        "account_uid": uid,
        "account_name": acc.get("profile_name") or f"Tài khoản {uid}",
        "avatar_url": acc.get("avatar_url") or "",
        "login_status": acc.get("login_status") or "LOGGED_IN",
        "pages": []
      }
  accounts_list = list(grouped.values())
  for a in accounts_list:
    a["pages_count"] = len(a["pages"])
  return {"success": True, "accounts": accounts_list}
@router.post("/select-folder")
def select_reels_folder(req: Optional[SelectFolderRequest] = None):
  from modules.module_05_page_manager.picker_helper import open_module05_folder_dialog
  init_dir = (req.initial_dir if req else None) or ""
  return open_module05_folder_dialog(init_dir, "Chọn thư mục gốc video Reels")
@router.post("/scan-folders", dependencies=[Depends(scoped_owner)])
def scan_folders(req: ScanFoldersRequest):
  clean_dir = os.path.normpath(req.root_dir.strip().strip('"').strip("'")) if req.root_dir else ""
  scan_res = scan_root_directory(clean_dir)
  if not scan_res.get("success"):
    return scan_res
  try:
    pages_raw = db.fetch_all("SELECT page_id, page_name FROM pages WHERE user_id = %s", (require_owner(),))
  except Exception:
    pages_raw = []
  matches = auto_match_folders(pages_raw, scan_res.get("folders", []))
  return {
    "success": True,
    "root_dir": scan_res["root_dir"],
    "folders": scan_res["folders"],
    "matches": matches
  }
@router.post("/start", dependencies=[Depends(scoped_owner)])
def start_reels_job(req: StartJobRequest):
  owner = require_owner()
  payload = req.model_dump()
  selected = []
  seen = set()
  for target in req.pages_config:
    if target.page_id in seen:
      continue
    seen.add(target.page_id)
    page = db.fetch_one("SELECT page_id, page_name, account_uid, reels_folder FROM pages WHERE user_id = %s AND page_id = %s", (owner, target.page_id))
    if not page:
      raise HTTPException(404, "Page không thuộc owner hiện tại.")
    selected.append({**page, "folder_name": target.folder_name or page.get("reels_folder") or page["page_name"]})
  payload["pages_config"] = selected
  res = current_runner().start_job(payload)
  if not res.get("success"):
    raise HTTPException(status_code=400, detail=res.get("error"))
  return res
@router.post("/stop", dependencies=[Depends(scoped_owner)])
def stop_reels_job():
  return current_runner().stop_job()
@router.get("/status", dependencies=[Depends(scoped_owner)])
def get_reels_status():
  return current_runner().get_status()
@router.post("/clear-logs", dependencies=[Depends(scoped_owner)])
def clear_logs():
  current_runner().clear_logs()
  return {"success": True}
@router.get("/logs/stream", dependencies=[Depends(scoped_owner)])
async def stream_logs():
  runner = current_runner()
  q: queue.Queue = queue.Queue()
  def on_log(entry):
    q.put(entry)
  runner.subscribe(on_log)
  async def event_generator():
    try:
      status = runner.get_status()
      for log_item in status.get("recent_logs", []):
        yield f"data: {json.dumps(log_item, ensure_ascii=False)}\n\n"
      while True:
        try:
          entry = q.get_nowait()
          yield f"data: {json.dumps(entry, ensure_ascii=False)}\n\n"
        except queue.Empty:
          yield ": ping\n\n"
          await asyncio.sleep(1.0)
    except asyncio.CancelledError:
      pass
    finally:
      runner.unsubscribe(on_log)
  return StreamingResponse(
    event_generator(),
    media_type="text/event-stream",
    headers={
      "Cache-Control": "no-cache",
      "Connection": "keep-alive",
      "X-Accel-Buffering": "no"
    }
  )