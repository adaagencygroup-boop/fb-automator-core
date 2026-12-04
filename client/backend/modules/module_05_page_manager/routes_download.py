import os
import sys
import re
import json
import shutil
import threading
from pathlib import Path
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from core.database.connection import db
from .runner import (
  is_job_running,
  mark_job_running,
  stop_job,
  run_tiktok_download_task,
  run_youtube_download_task,
)
router = APIRouter(prefix="/pages", tags=["Module 05: Media & Downloads"])
class TikTokDownloadRequest(BaseModel):
  download_folder: str = ""
  delay_sec: int = 2
  max_videos: int = 5
  concurrency: int = 3
  items: List[Dict[str, Any]] = []
class YouTubeDownloadRequest(BaseModel):
  download_folder: str = ""
  delay_sec: int = 2
  max_videos: int = 5
  concurrency: int = 3
  items: List[Dict[str, Any]] = []
class SelectFolderRequest(BaseModel):
  initial_dir: Optional[str] = None
class UpdatePageKeywordsRequest(BaseModel):
  tiktok_keyword: Optional[str] = None
  tiktok_url: Optional[str] = None
  youtube_keyword: Optional[str] = None
  youtube_url: Optional[str] = None
def ensure_page_activity_table():
  try:
    db.execute("""
      CREATE TABLE IF NOT EXISTS page_activity_logs (
        id SERIAL PRIMARY KEY,
        page_id VARCHAR(100),
        page_name VARCHAR(255),
        action_type VARCHAR(50) NOT NULL,
        title TEXT,
        details TEXT,
        object_path TEXT,
        status VARCHAR(50) DEFAULT 'SUCCESS',
        error_message TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
      )
    """)
  except Exception:
    pass
def log_page_activity(page_id: str, page_name: str, action_type: str, title: str, details: str = "", object_path: str = "", status: str = "SUCCESS", error_message: str = ""):
  ensure_page_activity_table()
  try:
    db.execute(
      """INSERT INTO page_activity_logs (page_id, page_name, action_type, title, details, object_path, status, error_message, created_at)
      VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())""",
      (page_id, page_name, action_type, title, details, object_path, status, error_message)
    )
  except Exception:
    pass
def _resolve_disk_path(path_str: str) -> str:
  norm_p = os.path.normpath(str(path_str or "").strip())
  if norm_p and not os.path.isabs(norm_p):
    from config.constants import BASE_DIR
    norm_p = os.path.join(str(BASE_DIR), norm_p)
  return norm_p
def _remove_empty_dir_chain(pdir: str):
  if not pdir or not os.path.exists(pdir) or not os.path.isdir(pdir):
    return
  try:
    if not os.listdir(pdir):
      os.rmdir(pdir)
      if os.path.basename(pdir).isdigit():
        grand_dir = os.path.dirname(pdir)
        if grand_dir and os.path.exists(grand_dir) and os.path.isdir(grand_dir) and not os.listdir(grand_dir):
          os.rmdir(grand_dir)
  except Exception:
    pass
def _count_media_files(dir_path: str) -> int:
  cnt = 0
  try:
    for _, _, files_w in os.walk(dir_path):
      for f in files_w:
        if f.lower().endswith((".mp4", ".mkv", ".mov", ".webm", ".avi")):
          cnt += 1
  except Exception:
    pass
  return cnt
def _wipe_page_folder_tree(p_dir: str, keep_subdirs: Optional[set] = None) -> int:
  removed = 0
  if not p_dir or not os.path.isdir(p_dir):
    return 0
  keep_norm = {os.path.normcase(os.path.normpath(k)) for k in (keep_subdirs or set()) if k}
  try:
    for name in list(os.listdir(p_dir)):
      full = os.path.join(p_dir, name)
      norm_full = os.path.normcase(os.path.normpath(full))
      if os.path.isdir(full) and name.isdigit():
        if norm_full in keep_norm:
          continue
        removed += _count_media_files(full)
        try:
          shutil.rmtree(full, ignore_errors=True)
        except Exception:
          pass
      elif os.path.isfile(full) and not keep_norm:
        if name.lower().endswith((".mp4", ".mkv", ".mov", ".webm", ".avi", ".part", ".ytdl", ".txt")):
          try:
            os.remove(full)
            if not name.lower().endswith(".txt"):
              removed += 1
          except Exception:
            pass
    if os.path.isdir(p_dir) and not os.listdir(p_dir):
      try:
        os.rmdir(p_dir)
      except Exception:
        pass
  except Exception:
    pass
  return removed
def _collect_keep_subdirs(source_to_delete: Optional[str], page_ids: Optional[List[str]] = None) -> set:
  if not source_to_delete:
    return set()
  query = "SELECT object_path FROM downloaded_videos WHERE upper(source) <> %s"
  params: List[Any] = [source_to_delete.upper()]
  if page_ids:
    placeholders = ",".join(["%s"] * len(page_ids))
    query += f" AND page_id IN ({placeholders})"
    params.extend(page_ids)
  rows = db.fetch_all(query, tuple(params)) or []
  keep = set()
  for r in rows:
    p = r.get("object_path")
    if p:
      norm_p = _resolve_disk_path(p)
      if os.path.exists(norm_p):
        keep.add(os.path.normcase(os.path.normpath(os.path.dirname(norm_p))))
  return keep
def _reset_posting_progress_counters(page_ids: Optional[List[str]] = None):
  try:
    if page_ids:
      placeholders = ",".join(["%s"] * len(page_ids))
      rem = db.fetch_one(f"SELECT COUNT(*) as c FROM downloaded_videos WHERE page_id IN ({placeholders})", tuple(page_ids))
      if not rem or int(rem.get("c") or 0) == 0:
        db.execute(f"UPDATE posting_progress SET last_folder_index = 0, updated_at = NOW() WHERE page_id IN ({placeholders})", tuple(page_ids))
    else:
      rem = db.fetch_one("SELECT COUNT(*) as c FROM downloaded_videos")
      if not rem or int(rem.get("c") or 0) == 0:
        db.execute("UPDATE posting_progress SET last_folder_index = 0, updated_at = NOW()")
      else:
        db.execute("UPDATE posting_progress SET last_folder_index = 0, updated_at = NOW() WHERE page_id NOT IN (SELECT DISTINCT page_id FROM downloaded_videos)")
  except Exception:
    pass
def read_persistent_tiktok_config() -> Dict[str, Any]:
  from config.constants import TIKTOK_CONFIG_PATH, TIKTOK_CONFIG_INI_PATH
  cfg = {"download_folder": "", "max_videos": 5}
  if TIKTOK_CONFIG_PATH.exists():
    try:
      with open(TIKTOK_CONFIG_PATH, "r", encoding="utf-8") as f:
        loaded = json.load(f)
        if isinstance(loaded, dict):
          if loaded.get("download_folder") and str(loaded["download_folder"]).strip():
            cfg["download_folder"] = str(loaded["download_folder"]).strip()
          if "max_videos" in loaded:
            cfg["max_videos"] = int(loaded["max_videos"])
    except Exception:
      pass
  if TIKTOK_CONFIG_INI_PATH.exists():
    try:
      import configparser
      cp = configparser.ConfigParser()
      cp.read(str(TIKTOK_CONFIG_INI_PATH), encoding="utf-8")
      if "TikTok" in cp:
        if cp["TikTok"].get("download_folder") and cp["TikTok"]["download_folder"].strip():
          cfg["download_folder"] = cp["TikTok"]["download_folder"].strip()
        if "max_videos" in cp["TikTok"]:
          cfg["max_videos"] = int(cp["TikTok"]["max_videos"])
    except Exception:
      pass
  return cfg
def write_persistent_tiktok_config(cfg: Dict[str, Any]):
  from config.constants import TIKTOK_CONFIG_PATH, TIKTOK_CONFIG_INI_PATH
  folder_val = str(cfg.get("download_folder", "")).strip()
  payload = {
    "download_folder": folder_val,
    "max_videos": int(cfg.get("max_videos", 5))
  }
  try:
    with open(TIKTOK_CONFIG_PATH, "w", encoding="utf-8") as f:
      json.dump(payload, f, ensure_ascii=False, indent=2)
  except Exception:
    pass
  try:
    import configparser
    cp = configparser.ConfigParser()
    cp["TikTok"] = {
      "download_folder": payload["download_folder"],
      "max_videos": str(payload["max_videos"])
    }
    with open(TIKTOK_CONFIG_INI_PATH, "w", encoding="utf-8") as f:
      cp.write(f)
  except Exception:
    pass
def read_persistent_youtube_config() -> Dict[str, Any]:
  from config.constants import YOUTUBE_CONFIG_PATH, YOUTUBE_CONFIG_INI_PATH
  cfg = {"download_folder": "", "max_videos": 5}
  if YOUTUBE_CONFIG_PATH.exists():
    try:
      with open(YOUTUBE_CONFIG_PATH, "r", encoding="utf-8") as f:
        loaded = json.load(f)
        if isinstance(loaded, dict):
          if loaded.get("download_folder") and str(loaded["download_folder"]).strip():
            cfg["download_folder"] = str(loaded["download_folder"]).strip()
          if "max_videos" in loaded:
            cfg["max_videos"] = int(loaded["max_videos"])
    except Exception:
      pass
  if YOUTUBE_CONFIG_INI_PATH.exists():
    try:
      import configparser
      cp = configparser.ConfigParser()
      cp.read(str(YOUTUBE_CONFIG_INI_PATH), encoding="utf-8")
      if "YouTube" in cp:
        if cp["YouTube"].get("download_folder") and cp["YouTube"]["download_folder"].strip():
          cfg["download_folder"] = cp["YouTube"]["download_folder"].strip()
        if "max_videos" in cp["YouTube"]:
          cfg["max_videos"] = int(cp["YouTube"]["max_videos"])
    except Exception:
      pass
  return cfg
def write_persistent_youtube_config(cfg: Dict[str, Any]):
  from config.constants import YOUTUBE_CONFIG_PATH, YOUTUBE_CONFIG_INI_PATH
  folder_val = str(cfg.get("download_folder", "")).strip()
  payload = {
    "download_folder": folder_val,
    "max_videos": int(cfg.get("max_videos", 5))
  }
  try:
    with open(YOUTUBE_CONFIG_PATH, "w", encoding="utf-8") as f:
      json.dump(payload, f, ensure_ascii=False, indent=2)
  except Exception:
    pass
  try:
    import configparser
    cp = configparser.ConfigParser()
    cp["YouTube"] = {
      "download_folder": payload["download_folder"],
      "max_videos": str(payload["max_videos"])
    }
    with open(YOUTUBE_CONFIG_INI_PATH, "w", encoding="utf-8") as f:
      cp.write(f)
  except Exception:
    pass
@router.get("/history/stats")
def get_history_stats():
  ensure_page_activity_table()
  ai_tot = db.fetch_one("SELECT COUNT(*) as c FROM posting_history WHERE post_type = 'AI'")
  ai_succ = db.fetch_one("SELECT COUNT(*) as c FROM posting_history WHERE post_type = 'AI' AND status = 'SUCCESS'")
  reel_tot = db.fetch_one("SELECT COUNT(*) as c FROM posting_history WHERE post_type = 'REEL' OR post_type = 'REELS'")
  reel_succ = db.fetch_one("SELECT COUNT(*) as c FROM posting_history WHERE (post_type = 'REEL' OR post_type = 'REELS') AND status = 'SUCCESS'")
  tt_tot = db.fetch_one("SELECT COUNT(*) as c FROM download_logs WHERE source = 'TIKTOK'")
  tt_succ = db.fetch_one("SELECT COUNT(*) as c FROM download_logs WHERE source = 'TIKTOK' AND status = 'SUCCESS'")
  yt_tot = db.fetch_one("SELECT COUNT(*) as c FROM download_logs WHERE source = 'YOUTUBE'")
  yt_succ = db.fetch_one("SELECT COUNT(*) as c FROM download_logs WHERE source = 'YOUTUBE' AND status = 'SUCCESS'")
  del_tot = db.fetch_one("SELECT COUNT(*) as c FROM page_activity_logs WHERE action_type = 'DELETE'")
  del_succ = db.fetch_one("SELECT COUNT(*) as c FROM page_activity_logs WHERE action_type = 'DELETE' AND status = 'SUCCESS'")
  ai_t = ai_tot["c"] if ai_tot else 0
  ai_s = ai_succ["c"] if ai_succ else 0
  reel_t = reel_tot["c"] if reel_tot else 0
  reel_s = reel_succ["c"] if reel_succ else 0
  tt_t = tt_tot["c"] if tt_tot else 0
  tt_s = tt_succ["c"] if tt_succ else 0
  yt_t = yt_tot["c"] if yt_tot else 0
  yt_s = yt_succ["c"] if yt_succ else 0
  del_t = del_tot["c"] if del_tot else 0
  del_s = del_succ["c"] if del_succ else 0
  total_all = ai_t + reel_t + tt_t + yt_t + del_t
  return {
    "total": total_all,
    "ai": {"total": ai_t, "success": ai_s, "failed": max(0, ai_t - ai_s)},
    "reels": {"total": reel_t, "success": reel_s, "failed": max(0, reel_t - reel_s)},
    "tiktok": {"total": tt_t, "success": tt_s, "failed": max(0, tt_t - tt_s)},
    "youtube": {"total": yt_t, "success": yt_s, "failed": max(0, yt_t - yt_s)},
    "delete": {"total": del_t, "success": del_s, "failed": max(0, del_t - del_s)}
  }
@router.get("/history/terminal-logs")
def get_terminal_logs(filter_type: Optional[str] = None, lines: int = 300):
  from config.constants import BASE_DIR
  log_file = BASE_DIR / "logs" / "engine.log"
  if not log_file.exists():
    return {"success": True, "lines": [], "full_text": "", "total_lines": 0}
  try:
    content = log_file.read_text(encoding="utf-8", errors="replace")
    all_lines = [l for l in content.splitlines() if l.strip()]
    f = (filter_type or "").upper().strip()
    if f and f != "ALL":
      if f == "TIKTOK":
        all_lines = [l for l in all_lines if any(k in l.lower() for k in ["tiktok", "tik", "video_id"])]
      elif f == "YOUTUBE":
        all_lines = [l for l in all_lines if any(k in l.lower() for k in ["youtube", "shorts", "ytsearch", "yt-dlp", "ydl"])]
      elif f in ("FACEBOOK", "FB", "AI", "REEL", "REELS"):
        all_lines = [l for l in all_lines if any(k in l.lower() for k in ["facebook", "post_feed", "upload_reel", "gemini", "ai"])]
    selected = all_lines[-lines:] if len(all_lines) > lines else all_lines
    return {
      "success": True,
      "lines": selected,
      "full_text": "\n".join(selected),
      "total_lines": len(selected)
    }
  except Exception as e:
    return {"success": False, "lines": [str(e)], "full_text": str(e), "total_lines": 1}
@router.get("/history")
def get_history_list(post_type: Optional[str] = None, status: Optional[str] = None, search: Optional[str] = None, limit: int = 200, offset: int = 0):
  ensure_page_activity_table()
  p_type = post_type.upper().strip() if post_type else None
  st_filter = status.upper().strip() if status else None
  queries = []
  params = []
  if not p_type or p_type == "ALL" or p_type in ("TIKTOK", "YOUTUBE"):
    if db.is_sqlite:
      q1 = (
        "SELECT CAST(l.id AS TEXT) as id, CAST(l.page_id AS TEXT) as page_id, l.source as post_type, "
        "coalesce(l.title, '') as title, coalesce(l.video_id, '') as caption, '' as post_url, "
        "coalesce(l.object_path, '') as object_path, l.status as status, coalesce(l.error_message, '') as error_message, "
        "l.created_at as posted_at, "
        "coalesce(nullif((SELECT page_name FROM pages WHERE page_id = l.page_id OR CAST(id AS TEXT) = l.page_id LIMIT 1), ''), "
        "nullif((SELECT page_name FROM ai_managed_pages WHERE page_key = l.page_id LIMIT 1), ''), 'Fanpage') as page_name, "
        "coalesce(nullif((SELECT account_uid FROM pages WHERE page_id = l.page_id OR CAST(id AS TEXT) = l.page_id LIMIT 1), ''), "
        "nullif((SELECT account_uid FROM ai_managed_pages WHERE page_key = l.page_id LIMIT 1), ''), '') as account_uid, "
        "coalesce((SELECT profile_name FROM accounts WHERE uid = coalesce("
        "nullif((SELECT account_uid FROM pages WHERE page_id = l.page_id OR CAST(id AS TEXT) = l.page_id LIMIT 1), ''), "
        "(SELECT account_uid FROM ai_managed_pages WHERE page_key = l.page_id LIMIT 1)) LIMIT 1), '') as account_name, "
        "coalesce(nullif((SELECT avatar_url FROM ai_managed_pages WHERE page_key = l.page_id LIMIT 1), ''), '') as avatar, "
        "coalesce((SELECT page_id FROM pages WHERE page_id = l.page_id OR CAST(id AS TEXT) = l.page_id LIMIT 1), '') as fb_page_id "
        "FROM download_logs l WHERE 1=1"
      )
    else:
      q1 = "SELECT l.id::text as id, l.page_id::text as page_id, l.source::text as post_type, coalesce(l.title, '')::text as title, coalesce(l.video_id, '')::text as caption, ''::text as post_url, coalesce(l.object_path, '')::text as object_path, l.status::text as status, coalesce(l.error_message, '')::text as error_message, l.created_at as posted_at, coalesce(nullif(p.page_name, ''), nullif(am.page_name, ''), 'Fanpage')::text as page_name, coalesce(nullif(p.account_uid, ''), nullif(am.account_uid, ''), '')::text as account_uid, coalesce((SELECT profile_name FROM accounts WHERE uid = coalesce(nullif(p.account_uid, ''), am.account_uid) LIMIT 1), '')::text as account_name, coalesce(nullif(am.avatar_url, ''), '')::text as avatar, coalesce(p.page_id, '')::text as fb_page_id FROM download_logs l LEFT JOIN LATERAL (SELECT page_id, page_name, account_uid FROM pages WHERE page_id = l.page_id OR id::text = l.page_id LIMIT 1) p ON true LEFT JOIN LATERAL (SELECT page_name, account_uid, avatar_url FROM ai_managed_pages WHERE page_key = l.page_id LIMIT 1) am ON true WHERE 1=1"
    if p_type in ("TIKTOK", "YOUTUBE"):
      q1 += " AND l.source = %s"
      params.append(p_type)
    if st_filter and st_filter != "ALL":
      q1 += " AND l.status = %s"
      params.append(st_filter)
    queries.append(q1)
  if not p_type or p_type == "ALL" or p_type in ("AI", "REEL", "REELS"):
    if db.is_sqlite:
      q2 = (
        "SELECT CAST(h.id AS TEXT) as id, CAST(h.page_id AS TEXT) as page_id, h.post_type as post_type, "
        "coalesce(h.title, '') as title, coalesce(h.caption, '') as caption, coalesce(h.post_url, '') as post_url, "
        "coalesce(h.media_path, '') as object_path, h.status as status, coalesce(h.error_message, '') as error_message, "
        "h.posted_at as posted_at, "
        "coalesce(nullif((SELECT page_name FROM pages WHERE page_id = h.page_id OR CAST(id AS TEXT) = h.page_id LIMIT 1), ''), "
        "nullif((SELECT page_name FROM ai_managed_pages WHERE page_key = h.page_id LIMIT 1), ''), nullif(h.title, ''), 'Fanpage') as page_name, "
        "coalesce(nullif(h.account_uid, ''), nullif((SELECT account_uid FROM pages WHERE page_id = h.page_id OR CAST(id AS TEXT) = h.page_id LIMIT 1), ''), "
        "nullif((SELECT account_uid FROM ai_managed_pages WHERE page_key = h.page_id LIMIT 1), ''), '') as account_uid, "
        "coalesce((SELECT profile_name FROM accounts WHERE uid = coalesce(nullif(h.account_uid, ''), "
        "nullif((SELECT account_uid FROM pages WHERE page_id = h.page_id OR CAST(id AS TEXT) = h.page_id LIMIT 1), ''), "
        "(SELECT account_uid FROM ai_managed_pages WHERE page_key = h.page_id LIMIT 1)) LIMIT 1), '') as account_name, "
        "coalesce(nullif((SELECT avatar_url FROM ai_managed_pages WHERE page_key = h.page_id LIMIT 1), ''), '') as avatar, "
        "coalesce((SELECT page_id FROM pages WHERE page_id = h.page_id OR CAST(id AS TEXT) = h.page_id LIMIT 1), '') as fb_page_id "
        "FROM posting_history h WHERE 1=1"
      )
    else:
      q2 = "SELECT h.id::text as id, h.page_id::text as page_id, h.post_type::text as post_type, coalesce(h.title, '')::text as title, coalesce(h.caption, '')::text as caption, coalesce(h.post_url, '')::text as post_url, coalesce(h.media_path, '')::text as object_path, h.status::text as status, coalesce(h.error_message, '')::text as error_message, h.posted_at as posted_at, coalesce(nullif(p.page_name, ''), nullif(am.page_name, ''), nullif(h.title, ''), 'Fanpage')::text as page_name, coalesce(nullif(h.account_uid, ''), nullif(p.account_uid, ''), nullif(am.account_uid, ''), '')::text as account_uid, coalesce((SELECT profile_name FROM accounts WHERE uid = coalesce(nullif(h.account_uid, ''), nullif(p.account_uid, ''), am.account_uid) LIMIT 1), '')::text as account_name, coalesce(nullif(am.avatar_url, ''), '')::text as avatar, coalesce(p.page_id, '')::text as fb_page_id FROM posting_history h LEFT JOIN LATERAL (SELECT page_id, page_name, account_uid FROM pages WHERE page_id = h.page_id OR id::text = h.page_id LIMIT 1) p ON true LEFT JOIN LATERAL (SELECT page_name, account_uid, avatar_url FROM ai_managed_pages WHERE page_key = h.page_id LIMIT 1) am ON true WHERE 1=1"
    if p_type in ("AI", "REEL", "REELS"):
      target_type = "REEL" if "REEL" in p_type else "AI"
      q2 += " AND (h.post_type = %s OR h.post_type = %s)"
      params.extend([target_type, f"{target_type}S"])
    if st_filter and st_filter != "ALL":
      q2 += " AND h.status = %s"
      params.append(st_filter)
    queries.append(q2)
  if not p_type or p_type == "ALL" or p_type == "DELETE":
    q3 = "SELECT a.id::text as id, a.page_id::text as page_id, a.action_type::text as post_type, coalesce(a.title, '')::text as title, coalesce(a.details, '')::text as caption, ''::text as post_url, coalesce(a.object_path, '')::text as object_path, a.status::text as status, coalesce(a.error_message, '')::text as error_message, a.created_at as posted_at, coalesce(a.page_name, 'Fanpage')::text as page_name, ''::text as account_uid, ''::text as account_name, ''::text as avatar, ''::text as fb_page_id FROM page_activity_logs a WHERE a.action_type = 'DELETE'"
    if st_filter and st_filter != "ALL":
      q3 += " AND a.status = %s"
      params.append(st_filter)
    queries.append(q3)
  if not queries:
    return {"history": []}
  full_union = " UNION ALL ".join(queries)
  final_query = f"SELECT * FROM ({full_union}) u WHERE 1=1"
  final_params = list(params)
  if search:
    final_query += " AND (lower(u.title) LIKE lower(%s) OR lower(u.page_name) LIKE lower(%s) OR lower(u.caption) LIKE lower(%s))"
    final_params.extend([f"%{search}%", f"%{search}%", f"%{search}%"])
  final_query += " ORDER BY u.posted_at DESC LIMIT %s OFFSET %s"
  final_params.extend([limit, offset])
  rows = db.fetch_all(final_query, tuple(final_params)) or []
  for row in rows:
    fb_pid = str(row.pop("fb_page_id", "") or row.get("page_id") or "").strip()
    if not row.get("avatar") and fb_pid.isdigit():
      row["avatar"] = f"https://graph.facebook.com/{fb_pid}/picture?type=square&width=80&height=80"
  return {"history": rows}
@router.get("/history/{page_id}")
def get_page_history_detail(page_id: str, source: Optional[str] = None):
  ensure_page_activity_table()
  s = source.upper().strip() if source else None
  if s in ("TIKTOK", "YOUTUBE"):
    rows = db.fetch_all("SELECT id::text as id, page_id, source as post_type, video_id, title, '' as post_url, object_path, status, error_message, created_at as posted_at FROM download_logs WHERE (page_id = %s OR page_id = (SELECT page_id FROM pages WHERE id::text = %s LIMIT 1)) AND source = %s ORDER BY id DESC LIMIT 100", (page_id, page_id, s))
  elif s in ("AI", "REEL", "REELS"):
    target = "REEL" if "REEL" in s else "AI"
    rows = db.fetch_all("SELECT id::text as id, page_id, post_type, title, caption, coalesce(post_url, '') as post_url, coalesce(media_path, '') as object_path, status, error_message, posted_at FROM posting_history WHERE (page_id = %s OR page_id = (SELECT page_id FROM pages WHERE id::text = %s LIMIT 1)) AND (post_type = %s OR post_type = %s) ORDER BY id DESC LIMIT 100", (page_id, page_id, target, f"{target}S"))
  elif s == "DELETE":
    rows = db.fetch_all("SELECT id::text as id, page_id, action_type as post_type, title, details as caption, '' as post_url, object_path, status, error_message, created_at as posted_at FROM page_activity_logs WHERE (page_id = %s OR page_id = (SELECT page_id FROM pages WHERE id::text = %s LIMIT 1)) AND action_type = 'DELETE' ORDER BY id DESC LIMIT 100", (page_id, page_id))
  else:
    rows = db.fetch_all("""
      SELECT * FROM (
        SELECT id::text as id, page_id, source as post_type, title, video_id as caption, '' as post_url, object_path, status, error_message, created_at as posted_at FROM download_logs WHERE (page_id = %s OR page_id = (SELECT page_id FROM pages WHERE id::text = %s LIMIT 1))
        UNION ALL
        SELECT id::text as id, page_id, post_type, title, caption, coalesce(post_url, '') as post_url, coalesce(media_path, '') as object_path, status, error_message, posted_at FROM posting_history WHERE (page_id = %s OR page_id = (SELECT page_id FROM pages WHERE id::text = %s LIMIT 1))
        UNION ALL
        SELECT id::text as id, page_id, action_type as post_type, title, details as caption, '' as post_url, object_path, status, error_message, created_at as posted_at FROM page_activity_logs WHERE (page_id = %s OR page_id = (SELECT page_id FROM pages WHERE id::text = %s LIMIT 1))
      ) u ORDER BY u.posted_at DESC LIMIT 100
    """, (page_id, page_id, page_id, page_id, page_id, page_id))
  return {"page_id": page_id, "items": rows or []}
@router.get("/video-stream")
def stream_video(path: Optional[str] = None, video_id: Optional[int] = None):
  import mimetypes
  real_path = ""
  if path and path.strip():
    real_path = path.strip()
  elif video_id:
    row = db.fetch_one("SELECT object_path FROM downloaded_videos WHERE id = %s", (video_id,))
    if row and row.get("object_path"):
      real_path = row["object_path"]
  if not real_path:
    raise HTTPException(status_code=400, detail="Thiếu Đường Dẫn Video")
  p = Path(os.path.normpath(real_path))
  if not p.is_absolute():
    from config.constants import BASE_DIR
    p = BASE_DIR / p
  if not p.exists() or not p.is_file():
    raise HTTPException(status_code=404, detail="Không Tìm Thấy Tệp Video Trên Ổ Đĩa")
  mt = mimetypes.guess_type(str(p))[0] or "video/mp4"
  return FileResponse(str(p), media_type=mt, content_disposition_type="inline")
@router.delete("/all-videos")
def clear_all_downloaded_videos(source: Optional[str] = None, folder: Optional[str] = None):
  src_upper = source.upper().strip() if source else None
  query = "SELECT object_path FROM downloaded_videos"
  params = []
  if src_upper:
    query += " WHERE upper(source) = %s"
    params.append(src_upper)
  rows = db.fetch_all(query, tuple(params)) or []
  keep_subdirs = _collect_keep_subdirs(src_upper)
  deleted_count = 0
  touched_page_dirs = set()
  for r in rows:
    p = r.get("object_path")
    if p:
      norm_p = _resolve_disk_path(p)
      sub_dir = os.path.dirname(norm_p)
      if os.path.basename(sub_dir).isdigit():
        touched_page_dirs.add(os.path.dirname(sub_dir))
      if os.path.exists(norm_p):
        try:
          os.remove(norm_p)
          deleted_count += 1
        except Exception:
          pass
      if os.path.basename(sub_dir).isdigit() and os.path.isdir(sub_dir):
        norm_sub = os.path.normcase(os.path.normpath(sub_dir))
        if norm_sub not in keep_subdirs:
          try:
            shutil.rmtree(sub_dir, ignore_errors=True)
          except Exception:
            pass
      else:
        txt_p = os.path.splitext(norm_p)[0] + ".txt"
        if os.path.exists(txt_p):
          try:
            os.remove(txt_p)
          except Exception:
            pass
        _remove_empty_dir_chain(sub_dir)
  base_folders = []
  if folder and folder.strip():
    base_folders.append(folder.strip())
  try:
    if not src_upper or src_upper == "TIKTOK":
      cfg_t = read_persistent_tiktok_config()
      if cfg_t.get("download_folder"):
        base_folders.append(cfg_t["download_folder"])
    if not src_upper or src_upper == "YOUTUBE":
      cfg_y = read_persistent_youtube_config()
      if cfg_y.get("download_folder"):
        base_folders.append(cfg_y["download_folder"])
  except Exception:
    pass
  for p_dir in touched_page_dirs:
    deleted_count += _wipe_page_folder_tree(p_dir, keep_subdirs=keep_subdirs)
  try:
    pages = db.fetch_all("SELECT page_id, page_name FROM pages") or []
    for base in set(base_folders):
      target_f = _resolve_disk_path(base)
      if not target_f or not os.path.isdir(target_f):
        continue
      for p in pages:
        p_id = str(p.get("page_id") or "").strip()
        p_name = str(p.get("page_name") or "").strip()
        safe_name = re.sub(r'[\\/*?:"<>|]', "", p_name).strip()
        names = []
        if safe_name:
          names.append(safe_name)
        if p_id:
          names.append(f"Page_{p_id}")
          names.append(p_id)
        for n in set(names):
          p_dir = os.path.join(target_f, n)
          deleted_count += _wipe_page_folder_tree(p_dir, keep_subdirs=keep_subdirs)
  except Exception:
    pass
  del_query = "DELETE FROM downloaded_videos"
  del_params = []
  if src_upper:
    del_query += " WHERE upper(source) = %s"
    del_params.append(src_upper)
  db.execute(del_query, tuple(del_params))
  _reset_posting_progress_counters()
  db.execute("UPDATE page_job_items SET status = 'PENDING', message = ''")
  log_page_activity(page_id="ALL", page_name="Toàn Bộ Fanpage", action_type="DELETE", title=f"Đã Xóa Toàn Bộ {deleted_count} Video Của Hệ Thống", details=f"Đã Dọn Dẹp {deleted_count} Tệp Video Khỏi Hệ Thống", status="SUCCESS")
  return {"success": True, "deleted_count": deleted_count, "message": "Đã Xóa Toàn Bộ Video & Dữ Liệu Đã Tải"}
@router.put("/{page_id}/keywords")
def update_page_keywords(page_id: str, req: UpdatePageKeywordsRequest):
  updates = []
  params = []
  if req.tiktok_keyword is not None:
    updates.append("tiktok_keyword = %s")
    params.append(req.tiktok_keyword.strip())
  if req.tiktok_url is not None:
    updates.append("tiktok_url = %s")
    params.append(req.tiktok_url.strip())
  if req.youtube_keyword is not None:
    updates.append("youtube_keyword = %s")
    params.append(req.youtube_keyword.strip())
  if req.youtube_url is not None:
    updates.append("youtube_url = %s")
    params.append(req.youtube_url.strip())
  if not updates:
    return {"success": True}
  params.extend([page_id, page_id])
  query = f"UPDATE pages SET {', '.join(updates)}, updated_at = NOW() WHERE page_id = %s OR id::text = %s"
  try:
    db.execute(query, tuple(params))
  except Exception as e:
    return {"success": False, "error": str(e)}
  return {"success": True}
@router.get("/{page_id}/videos")
def get_page_videos(page_id: str, source: Optional[str] = None):
  p_row = db.fetch_one("SELECT page_id, page_name FROM pages WHERE page_id = %s OR id::text = %s", (page_id, page_id))
  real_pid = p_row["page_id"] if p_row else page_id
  query = "SELECT * FROM downloaded_videos WHERE (page_id = %s OR page_id = %s)"
  params = [page_id, real_pid]
  if source:
    query += " AND upper(source) = %s"
    params.append(source.upper())
  query += " ORDER BY id DESC LIMIT 200"
  rows = db.fetch_all(query, tuple(params))
  valid_rows = []
  stale_ids = []
  for r in rows or []:
    p = r.get("object_path")
    if p and str(p).strip():
      resolved = _resolve_disk_path(p)
      if os.path.exists(resolved) and os.path.isfile(resolved):
        valid_rows.append(r)
      elif r.get("id") is not None:
        stale_ids.append(r["id"])
    elif r.get("id") is not None:
      stale_ids.append(r["id"])
  if stale_ids:
    try:
      placeholders = ",".join(["%s"] * len(stale_ids))
      db.execute(f"DELETE FROM downloaded_videos WHERE id IN ({placeholders})", tuple(stale_ids))
    except Exception:
      pass
  return {"page_id": real_pid, "page_name": p_row["page_name"] if p_row else "", "videos": valid_rows}
@router.delete("/{page_id}/videos")
def clear_page_videos(page_id: str, source: Optional[str] = None, folder: Optional[str] = None):
  src_upper = source.upper().strip() if source else None
  p_row = db.fetch_one("SELECT id, page_id, page_name FROM pages WHERE page_id = %s OR id::text = %s", (page_id, page_id))
  real_pid = p_row["page_id"] if p_row else page_id
  id_str = str(p_row["id"]) if p_row and p_row.get("id") else page_id
  page_ids = list({str(page_id), str(real_pid), str(id_str)})
  query = "SELECT object_path, video_id, source FROM downloaded_videos WHERE (page_id = %s OR page_id = %s OR page_id = %s)"
  params = [page_id, real_pid, id_str]
  if src_upper:
    query += " AND upper(source) = %s"
    params.append(src_upper)
  rows = db.fetch_all(query, tuple(params)) or []
  keep_subdirs = _collect_keep_subdirs(src_upper, page_ids=page_ids)
  deleted_count = 0
  touched_page_dirs = set()
  for r in rows:
    p = r.get("object_path")
    if p:
      norm_p = _resolve_disk_path(p)
      sub_dir = os.path.dirname(norm_p)
      if os.path.basename(sub_dir).isdigit():
        touched_page_dirs.add(os.path.dirname(sub_dir))
      if os.path.exists(norm_p):
        try:
          os.remove(norm_p)
          deleted_count += 1
        except Exception:
          pass
      if os.path.basename(sub_dir).isdigit() and os.path.isdir(sub_dir):
        norm_sub = os.path.normcase(os.path.normpath(sub_dir))
        if norm_sub not in keep_subdirs:
          try:
            shutil.rmtree(sub_dir, ignore_errors=True)
          except Exception:
            pass
      else:
        txt_p = os.path.splitext(norm_p)[0] + ".txt"
        if os.path.exists(txt_p):
          try:
            os.remove(txt_p)
          except Exception:
            pass
        _remove_empty_dir_chain(sub_dir)
  base_folders = []
  if folder and folder.strip():
    base_folders.append(folder.strip())
  try:
    if not src_upper or src_upper == "TIKTOK":
      cfg_t = read_persistent_tiktok_config()
      if cfg_t.get("download_folder"):
        base_folders.append(cfg_t["download_folder"])
    if not src_upper or src_upper == "YOUTUBE":
      cfg_y = read_persistent_youtube_config()
      if cfg_y.get("download_folder"):
        base_folders.append(cfg_y["download_folder"])
  except Exception:
    pass
  name_candidates = []
  if p_row and p_row.get("page_name"):
    name_candidates.append(p_row["page_name"])
    s_name = re.sub(r'[\\/*?:"<>|]', "", p_row["page_name"]).strip()
    if s_name:
      name_candidates.append(s_name)
  name_candidates.extend([f"Page_{real_pid}", str(real_pid), str(id_str), f"Page_{id_str}"])
  for p_dir in touched_page_dirs:
    deleted_count += _wipe_page_folder_tree(p_dir, keep_subdirs=keep_subdirs)
  for base in set(base_folders):
    target_base = _resolve_disk_path(base)
    if not target_base or not os.path.isdir(target_base):
      continue
    for d_name in set(name_candidates):
      sub_dir = os.path.join(target_base, d_name)
      deleted_count += _wipe_page_folder_tree(sub_dir, keep_subdirs=keep_subdirs)
  del_query = "DELETE FROM downloaded_videos WHERE (page_id = %s OR page_id = %s OR page_id = %s)"
  del_params = [page_id, real_pid, id_str]
  if src_upper:
    del_query += " AND upper(source) = %s"
    del_params.append(src_upper)
  db.execute(del_query, tuple(del_params))
  _reset_posting_progress_counters(page_ids=page_ids)
  p_name = p_row["page_name"] if p_row and p_row.get("page_name") else "Fanpage"
  log_page_activity(page_id=real_pid, page_name=p_name, action_type="DELETE", title=f"Đã Xóa {deleted_count} Video Của Fanpage: {p_name}", details=f"Đã Xóa {deleted_count} Video Trong Thư Mục Lưu Trữ", status="SUCCESS")
  db.execute("UPDATE page_job_items SET status = 'PENDING', message = '' WHERE page_id = %s OR page_id = %s OR page_id = %s", (page_id, real_pid, id_str))
  return {"success": True, "deleted_count": deleted_count, "message": "Đã Xóa Toàn Bộ Video Và Dữ Liệu Đã Tải Của Fanpage"}
@router.delete("/{page_id}/videos/{video_db_id}")
def delete_single_video(page_id: str, video_db_id: int):
  p_row = db.fetch_one("SELECT id, page_id, page_name FROM pages WHERE page_id = %s OR id::text = %s", (page_id, page_id))
  real_pid = p_row["page_id"] if p_row else page_id
  id_str = str(p_row["id"]) if p_row and p_row.get("id") else page_id
  row = db.fetch_one("SELECT * FROM downloaded_videos WHERE id = %s AND (page_id = %s OR page_id = %s OR page_id = %s)", (video_db_id, page_id, real_pid, id_str))
  if not row:
    row = db.fetch_one("SELECT * FROM downloaded_videos WHERE id = %s", (video_db_id,))
  if not row:
    return {"success": False, "message": "Video Không Tồn Tại"}
  p = row.get("object_path")
  if p:
    norm_p = _resolve_disk_path(p)
    if os.path.exists(norm_p):
      try:
        os.remove(norm_p)
      except Exception:
        pass
    txt_p = os.path.splitext(norm_p)[0] + ".txt"
    if os.path.exists(txt_p):
      try:
        os.remove(txt_p)
      except Exception:
        pass
    pdir = os.path.dirname(norm_p)
    _remove_empty_dir_chain(pdir)
  db.execute("DELETE FROM downloaded_videos WHERE id = %s", (video_db_id,))
  p_name = p_row["page_name"] if p_row and p_row.get("page_name") else "Fanpage"
  vid_title = row.get("title") or "1 Video"
  log_page_activity(page_id=real_pid, page_name=p_name, action_type="DELETE", title=f"Đã Xóa Video '{vid_title}' Của Fanpage: {p_name}", details=row.get("caption") or "", object_path=p or "", status="SUCCESS")
  return {"success": True, "message": "Đã Xóa Video Thành Công"}
@router.post("/tiktok-download")
def start_tiktok_download(req: TikTokDownloadRequest):
  if not req.download_folder or not req.download_folder.strip():
    raise HTTPException(status_code=400, detail="Vui Lòng Chọn Thư Mục Lưu Video Trước Khi Kích Hoạt!")
  if is_job_running("TIKTOK"):
    raise HTTPException(status_code=400, detail="Tác Vụ Tải TikTok Đang Chạy.")
  try:
    cfg = read_persistent_tiktok_config()
    cfg["download_folder"] = req.download_folder
    cfg["max_videos"] = req.max_videos
    write_persistent_tiktok_config(cfg)
  except Exception:
    pass
  job_row = db.fetch_one(
    """INSERT INTO page_jobs (job_type, status, config)
    VALUES ('TIKTOK', 'PENDING', %s) RETURNING id""",
    (json.dumps(req.dict()),)
  )
  job_id = job_row["id"] if isinstance(job_row, dict) else (job_row[0] if job_row else 1)
  seen_pids = set()
  for it in req.items:
    pid = str(it.get("page_id") or it.get("id") or "1")
    if pid in seen_pids:
      continue
    is_first = len(seen_pids) == 0
    seen_pids.add(pid)
    db.execute(
      """INSERT INTO page_job_items (job_id, page_id, status, message)
      VALUES (%s, %s, %s, %s)""",
      (job_id, pid, "RUNNING" if is_first else "PENDING", "Đang Tìm Kiếm Video..." if is_first else "Đang Chờ Lượt...")
    )
  mark_job_running("TIKTOK", job_id)
  thread = threading.Thread(target=run_tiktok_download_task, args=(job_id, req.dict()), daemon=True)
  thread.start()
  return {"success": True, "job_id": job_id, "message": "Đã Khởi Chạy Tác Vụ Tải TikTok"}
@router.post("/tiktok-download/stop")
def stop_tiktok_download():
  stop_job("TIKTOK")
  return {"success": True, "message": "Đã Gửi Lệnh Dừng Tải TikTok"}
@router.post("/youtube-download")
def start_youtube_download(req: YouTubeDownloadRequest):
  if not req.download_folder or not req.download_folder.strip():
    raise HTTPException(status_code=400, detail="Vui Lòng Chọn Thư Mục Lưu Video Trước Khi Kích Hoạt!")
  if is_job_running("YOUTUBE"):
    raise HTTPException(status_code=400, detail="Tác Vụ Tải YouTube Đang Chạy.")
  try:
    cfg = read_persistent_youtube_config()
    cfg["download_folder"] = req.download_folder
    cfg["max_videos"] = req.max_videos
    write_persistent_youtube_config(cfg)
  except Exception:
    pass
  job_row = db.fetch_one(
    """INSERT INTO page_jobs (job_type, status, config)
    VALUES ('YOUTUBE', 'PENDING', %s) RETURNING id""",
    (json.dumps(req.dict()),)
  )
  job_id = job_row["id"] if isinstance(job_row, dict) else (job_row[0] if job_row else 1)
  seen_pids = set()
  for it in req.items:
    pid = str(it.get("page_id") or it.get("id") or "1")
    if pid in seen_pids:
      continue
    is_first = len(seen_pids) == 0
    seen_pids.add(pid)
    db.execute(
      """INSERT INTO page_job_items (job_id, page_id, status, message)
      VALUES (%s, %s, %s, %s)""",
      (job_id, pid, "RUNNING" if is_first else "PENDING", "Đang Tìm Kiếm Video..." if is_first else "Đang Chờ Lượt...")
    )
  mark_job_running("YOUTUBE", job_id)
  thread = threading.Thread(target=run_youtube_download_task, args=(job_id, req.dict()), daemon=True)
  thread.start()
  return {"success": True, "job_id": job_id, "message": "Đã Khởi Chạy Tác Vụ Tải YouTube"}
@router.post("/youtube-download/stop")
def stop_youtube_download():
  stop_job("YOUTUBE")
  return {"success": True, "message": "Đã Gửi Lệnh Dừng Tải YouTube"}
@router.get("/jobs/{job_id}")
def get_job_status(job_id: int):
  job = db.fetch_one("SELECT * FROM page_jobs WHERE id = %s", (job_id,))
  if not job:
    raise HTTPException(status_code=404, detail="Không Tìm Thấy Job")
  items = db.fetch_all("SELECT * FROM page_job_items WHERE job_id = %s", (job_id,))
  return {"job": job, "items": items}
@router.post("/select-folder")
def select_folder_endpoint(req: Optional[SelectFolderRequest] = None):
  from modules.module_05_page_manager.picker_helper import open_module05_folder_dialog
  init_dir = (req.initial_dir if req else None) or ""
  return open_module05_folder_dialog(init_dir, "Chọn thư mục lưu video")
@router.get("/tiktok/auth-status")
def get_tiktok_auth_status_endpoint():
  from core.media.tiktok_browser import get_tiktok_auth_status
  return get_tiktok_auth_status()
@router.post("/tiktok/open-login")
def open_tiktok_login_endpoint():
  from core.media.tiktok_browser import open_tiktok_login_browser
  return open_tiktok_login_browser()
@router.post("/tiktok/disconnect")
def disconnect_tiktok_endpoint():
  from core.media.tiktok_browser import disconnect_tiktok
  try:
    return {"success": disconnect_tiktok()}
  except RuntimeError as e:
    raise HTTPException(409, str(e)) from e
@router.get("/tiktok/config")
def get_tiktok_config_endpoint():
  return read_persistent_tiktok_config()
@router.post("/tiktok/config")
def save_tiktok_config_endpoint(req: Dict[str, Any]):
  try:
    cfg = read_persistent_tiktok_config()
    df = str(req.get("download_folder", "")).strip()
    if df:
      cfg["download_folder"] = df
    if "max_videos" in req and req["max_videos"]:
      cfg["max_videos"] = int(req["max_videos"])
    write_persistent_tiktok_config(cfg)
    return {"success": True, "config": cfg}
  except Exception as e:
    return {"success": False, "error": str(e)}
@router.get("/youtube/config")
def get_youtube_config_endpoint():
  return read_persistent_youtube_config()
@router.post("/youtube/config")
def save_youtube_config_endpoint(req: Dict[str, Any]):
  try:
    cfg = read_persistent_youtube_config()
    df = str(req.get("download_folder", "")).strip()
    if df:
      cfg["download_folder"] = df
    if "max_videos" in req and req["max_videos"]:
      cfg["max_videos"] = int(req["max_videos"])
    write_persistent_youtube_config(cfg)
    return {"success": True, "config": cfg}
  except Exception as e:
    return {"success": False, "error": str(e)}