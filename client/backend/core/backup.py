from __future__ import annotations
import hashlib
import io
import json
import os
import shutil
import sqlite3
import tempfile
import threading
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from fastapi import HTTPException, Request
from config.constants import DATA_DIR, IS_LOCAL_MODE
from config.settings import settings
from core.database.connection import db
MAX_BACKUP_BYTES = 25 * 1024 * 1024
_BACKUP_LOCK = threading.RLock()
_SETTINGS_ALLOWLIST: tuple[str, ...] = (
  "config.json",
  "keys.txt",
  "proxies.txt",
  "tiktok_config.json",
  "tiktok_config.ini",
  "tiktok_session.json",
  "youtube_config.json",
  "youtube_config.ini",
  "module_07_group_spam/settings.json",
)
_COUNTABLE_TABLES: tuple[str, ...] = (
  "accounts",
  "pages",
  "group_spam_campaigns",
  "scanned_groups",
  "scanned_pages",
  "scanned_profiles",
)
def _require_user(authorization: Optional[str], request: Optional[Request] = None) -> dict[str, Any]:
  if IS_LOCAL_MODE:
    from modules.module_auth.remote_client import verify_remote_token
    return verify_remote_token(authorization, request=request, feature_key=None)
  from modules.module_auth.service import bearer_user
  return bearer_user(authorization, require_session=True, request=request)
def _encryption_hwid() -> str:
  try:
    from modules.module_02_account_manager.security.encryption import get_hwid
    return str(get_hwid() or "")
  except Exception:
    return ""
def _auth_hwid() -> str:
  try:
    from modules.module_auth.hwid import get_hwid
    return str(get_hwid() or "")
  except Exception:
    return ""
def _collect_secondary_sqlite_dbs(main_db_path: Path) -> list[tuple[str, Path]]:
  found: list[tuple[str, Path]] = []
  if not DATA_DIR.exists():
    return found
  main_resolved = main_db_path.resolve()
  skip_dirs = {"uploads", "browser_profiles"}
  def _scan_dir(base: Path, depth: int) -> None:
    if depth > 2:
      return
    try:
      entries = sorted(base.iterdir(), key=lambda p: p.name)
    except OSError:
      return
    for entry in entries:
      if entry.is_dir():
        if entry.name in skip_dirs or entry.name.startswith("."):
          continue
        if depth == 0 or entry.name.startswith("module_"):
          _scan_dir(entry, depth + 1)
      elif entry.is_file() and entry.suffix.lower() == ".db":
        try:
          if entry.resolve() == main_resolved:
            continue
        except OSError:
          continue
        rel = entry.relative_to(DATA_DIR).as_posix()
        found.append((rel, entry))
  _scan_dir(DATA_DIR, 0)
  return found
def _snapshot_sqlite_file(src_path: Path, dst_path: Path) -> None:
  dst_path.parent.mkdir(parents=True, exist_ok=True)
  src = sqlite3.connect(str(src_path), timeout=30.0)
  try:
    dst = sqlite3.connect(str(dst_path))
    try:
      src.backup(dst)
    finally:
      dst.close()
  finally:
    src.close()
def _collect_local_summary() -> dict[str, int]:
  summary: dict[str, int] = {}
  if not db.is_sqlite:
    return summary
  for table in _COUNTABLE_TABLES:
    try:
      exists = db.fetch_one(
        "SELECT 1 AS ok FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
      )
      if not exists:
        continue
      row = db.fetch_one(f"SELECT COUNT(*) AS c FROM {table}")
      summary[table] = int((row or {}).get("c") or 0)
    except Exception:
      continue
  return summary
def build_local_backup_zip(user: dict[str, Any]) -> tuple[bytes, str, dict[str, Any]]:
  if not db.is_sqlite or db.sqlite_path is None:
    raise HTTPException(400, "Sao lưu cục bộ chỉ khả dụng khi ứng dụng chạy ở chế độ SQLite local.")
  with _BACKUP_LOCK, tempfile.TemporaryDirectory(prefix="fb_backup_") as tmp_root_str:
    tmp_root = Path(tmp_root_str)
    db_stage = tmp_root / "db"
    db_stage.mkdir(parents=True, exist_ok=True)
    main_snapshot = db_stage / "fb_automator.db"
    db.backup_sqlite_to(main_snapshot)
    included_files: list[str] = ["db/fb_automator.db"]
    secondary_dbs: list[str] = []
    for rel_db, abs_db in _collect_secondary_sqlite_dbs(db.sqlite_path):
      snap_target = db_stage / rel_db
      _snapshot_sqlite_file(abs_db, snap_target)
      included_files.append(f"db/{rel_db}")
      secondary_dbs.append(rel_db)
    settings_stage = tmp_root / "settings"
    included_settings: list[str] = []
    for rel_setting in _SETTINGS_ALLOWLIST:
      src = DATA_DIR / rel_setting
      if src.is_file():
        dst = settings_stage / rel_setting
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        included_files.append(f"settings/{rel_setting}")
        included_settings.append(rel_setting)
    now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    summary = _collect_local_summary()
    manifest: dict[str, Any] = {
      "format_version": 1,
      "scope": "sqlite_and_settings",
      "created_at": now_iso,
      "user_id": int(user["id"]),
      "username": str(user.get("username") or ""),
      "auth_hwid": _auth_hwid(),
      "encryption_hwid": _encryption_hwid(),
      "secondary_dbs": secondary_dbs,
      "settings_files": included_settings,
      "files": included_files,
      "summary": summary,
      "db_size_bytes": main_snapshot.stat().st_size,
    }
    (tmp_root / "manifest.json").write_text(
      json.dumps(manifest, ensure_ascii=False, indent=2),
      encoding="utf-8",
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
      zf.write(tmp_root / "manifest.json", "manifest.json")
      for rel in included_files:
        zf.write(tmp_root / rel, rel)
    zip_bytes = buf.getvalue()
  if len(zip_bytes) > MAX_BACKUP_BYTES:
    raise HTTPException(413, "Bản sao lưu cục bộ vượt quá giới hạn 25 MB.")
  ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
  filename = f"fb_automator_backup_u{int(user['id'])}_{ts}.zip"
  manifest["archive_size_bytes"] = len(zip_bytes)
  manifest["sha256"] = hashlib.sha256(zip_bytes).hexdigest()
  return zip_bytes, filename, manifest
def _validate_sqlite_file(path: Path) -> None:
  conn = sqlite3.connect(str(path), timeout=10.0)
  try:
    row = conn.execute("PRAGMA quick_check").fetchone()
    if not row or str(row[0]).lower() != "ok":
      raise HTTPException(400, "Tệp cơ sở dữ liệu trong bản sao lưu bị hỏng.")
  except sqlite3.DatabaseError as exc:
    raise HTTPException(400, f"Tệp sao lưu không phải SQLite hợp lệ: {exc}") from exc
  finally:
    conn.close()
def _safe_extract_member(zf: zipfile.ZipFile, member: str, target: Path) -> None:
  norm = member.replace("\\", "/")
  if norm.startswith("/") or ".." in Path(norm).parts:
    raise HTTPException(400, f"Đường dẫn không hợp lệ trong bản sao lưu: {member}")
  target.parent.mkdir(parents=True, exist_ok=True)
  with zf.open(member, "r") as src, open(target, "wb") as dst:
    shutil.copyfileobj(src, dst)
def _shutdown_local_engines() -> None:
  try:
    from modules.module_02_account_manager.database import connection as m02_conn
    m02_conn.shutdown()
  except Exception:
    pass
  try:
    from modules.module_06_omnichannel_chat import database as m06_conn
    m06_conn.shutdown()
  except Exception:
    pass
  db.close_for_restore()
def _reopen_local_engines() -> None:
  db.reopen()
  try:
    from modules.module_02_account_manager.database import connection as m02_conn
    m02_conn.reopen()
  except Exception:
    pass
  try:
    from modules.module_06_omnichannel_chat import database as m06_conn
    m06_conn.reopen()
  except Exception:
    pass
def _reencrypt_restored_secrets(old_hwid: str, new_hwid: str) -> dict[str, int]:
  stats = {"accounts_updated": 0, "m07_keys_updated": 0}
  if not old_hwid or not new_hwid or old_hwid == new_hwid:
    return stats
  from modules.module_02_account_manager.security.encryption import _crypt, _decrypt
  try:
    with db.session() as cur:
      cur.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'accounts'")
      if cur.fetchone():
        cur.execute("SELECT id, password, two_fa, pass_mail FROM accounts")
        rows = cur.fetchall()
        for row in rows:
          updates: dict[str, str] = {}
          for col in ("password", "two_fa", "pass_mail"):
            val = str(row.get(col) or "")
            if not val:
              continue
            try:
              plain = _decrypt(val, old_hwid)
            except Exception:
              continue
            updates[col] = _crypt(plain, new_hwid)
          if updates:
            sets = ", ".join(f"{col} = ?" for col in updates)
            cur.execute(
              f"UPDATE accounts SET {sets} WHERE id = ?",
              (*updates.values(), row["id"]),
            )
            stats["accounts_updated"] += 1
  except Exception:
    pass
  m07_path = DATA_DIR / "module_07_group_spam" / "settings.json"
  if m07_path.is_file():
    try:
      payload = json.loads(m07_path.read_text(encoding="utf-8"))
      if isinstance(payload, dict):
        changed = False
        creds = payload.get("credentials")
        if isinstance(creds, list):
          for item in creds:
            if not isinstance(item, dict):
              continue
            enc = str(item.get("encrypted_key") or "")
            if not enc:
              continue
            try:
              plain = _decrypt(enc, old_hwid)
              item["encrypted_key"] = _crypt(plain, new_hwid)
              stats["m07_keys_updated"] += 1
              changed = True
            except Exception:
              continue
        api_keys = payload.get("api_keys")
        if isinstance(api_keys, dict):
          for provider, enc in list(api_keys.items()):
            if not enc:
              continue
            try:
              plain = _decrypt(str(enc), old_hwid)
              api_keys[provider] = _crypt(plain, new_hwid)
              stats["m07_keys_updated"] += 1
              changed = True
            except Exception:
              continue
        if changed:
          tmp = m07_path.with_suffix(".json.tmp")
          tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
          os.replace(tmp, m07_path)
    except Exception:
      pass
  return stats
def _ensure_restored_schemas() -> None:
  try:
    from core.database.models import init_database
    init_database()
  except Exception:
    pass
  try:
    from modules.module_02_account_manager.plugin import initialize as init_accounts
    init_accounts(run_migrations=True)
  except Exception:
    pass
  for mod_path, fn_name in (
    ("modules.module_04_page_creator.database", "ensure_schema"),
    ("modules.module_06_omnichannel_chat.database", "init_models"),
    ("modules.module_07_group_spam.app.models", "init_models"),
    ("modules.module_08_interaction_seeding.schema", "init_models"),
    ("modules.module_10_group_scan.models", "init_models"),
    ("modules.module_11_page_scanner.models", "init_models"),
    ("modules.module_12_post_engagement.models", "init_models"),
    ("modules.module_13_profile_scan.models", "init_models"),
  ):
    try:
      mod = __import__(mod_path, fromlist=[fn_name])
      getattr(mod, fn_name)()
    except Exception:
      pass
def apply_backup_archive(zip_bytes: bytes, current_user: dict[str, Any]) -> dict[str, Any]:
  if not db.is_sqlite or db.sqlite_path is None:
    raise HTTPException(400, "Khôi phục cục bộ chỉ khả dụng ở chế độ SQLite local.")
  if not zip_bytes:
    raise HTTPException(400, "Tệp sao lưu trống.")
  with _BACKUP_LOCK, tempfile.TemporaryDirectory(prefix="fb_restore_") as tmp_root_str:
    tmp_root = Path(tmp_root_str)
    try:
      zf = zipfile.ZipFile(io.BytesIO(zip_bytes), "r")
    except zipfile.BadZipFile as exc:
      raise HTTPException(400, f"Tệp sao lưu không phải định dạng ZIP hợp lệ: {exc}") from exc
    with zf:
      names = set(zf.namelist())
      if "db/fb_automator.db" not in names:
        raise HTTPException(400, "Bản sao lưu thiếu tệp cơ sở dữ liệu chính (db/fb_automator.db).")
      manifest: dict[str, Any] = {}
      if "manifest.json" in names:
        try:
          manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        except Exception:
          manifest = {}
      staged_main = tmp_root / "db" / "fb_automator.db"
      _safe_extract_member(zf, "db/fb_automator.db", staged_main)
      _validate_sqlite_file(staged_main)
      staged_secondary: list[tuple[Path, Path]] = []
      for member in names:
        norm = member.replace("\\", "/")
        if norm.startswith("db/") and norm != "db/fb_automator.db" and norm.endswith(".db"):
          rel_db = norm[len("db/"):]
          dst = (DATA_DIR / rel_db).resolve()
          if not dst.is_relative_to(DATA_DIR.resolve()):
            raise HTTPException(400, f"Đường dẫn DB không hợp lệ: {member}")
          staged_file = tmp_root / norm
          _safe_extract_member(zf, member, staged_file)
          _validate_sqlite_file(staged_file)
          staged_secondary.append((staged_file, dst))
      staged_settings: list[tuple[Path, Path]] = []
      for rel_setting in _SETTINGS_ALLOWLIST:
        member = f"settings/{rel_setting}"
        if member in names:
          staged_file = tmp_root / member
          _safe_extract_member(zf, member, staged_file)
          staged_settings.append((staged_file, DATA_DIR / rel_setting))
    target_db = db.sqlite_path
    _shutdown_local_engines()
    reopened = False
    restored_settings: list[str] = []
    try:
      for sidecar in (f"{target_db}-wal", f"{target_db}-shm"):
        p = Path(sidecar)
        if p.exists():
          try:
            p.unlink()
          except OSError:
            pass
      tmp_target = target_db.with_suffix(".db.restore_tmp")
      shutil.copyfile(staged_main, tmp_target)
      os.replace(tmp_target, target_db)
      for staged_file, dst in staged_secondary:
        dst.parent.mkdir(parents=True, exist_ok=True)
        for sidecar in (f"{dst}-wal", f"{dst}-shm"):
          p = Path(sidecar)
          if p.exists():
            try:
              p.unlink()
            except OSError:
              pass
        tmp_sec = dst.with_suffix(".db.restore_tmp")
        shutil.copyfile(staged_file, tmp_sec)
        os.replace(tmp_sec, dst)
      for staged_file, dst in staged_settings:
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp_set = dst.with_name(dst.name + ".restore_tmp")
        shutil.copy2(staged_file, tmp_set)
        os.replace(tmp_set, dst)
        restored_settings.append(dst.relative_to(DATA_DIR).as_posix())
    finally:
      _reopen_local_engines()
      reopened = True
    if reopened:
      old_enc_hwid = str(manifest.get("encryption_hwid") or manifest.get("hwid") or "")
      new_enc_hwid = _encryption_hwid()
      reencrypt_stats = _reencrypt_restored_secrets(old_enc_hwid, new_enc_hwid)
      try:
        settings._config = settings._load_config()
      except Exception:
        pass
      _ensure_restored_schemas()
    else:
      reencrypt_stats = {"accounts_updated": 0, "m07_keys_updated": 0}
  return {
    "restored": True,
    "backup_created_at": manifest.get("created_at"),
    "restored_settings": restored_settings,
    "reencrypt": reencrypt_stats,
    "summary": _collect_local_summary(),
  }
def get_backup_status(authorization: Optional[str], request: Optional[Request] = None) -> dict[str, Any]:
  user = _require_user(authorization, request=request)
  if IS_LOCAL_MODE:
    from modules.module_auth.remote_client import remote_backup_meta
    return remote_backup_meta(authorization, request=request)
  from modules.module_auth.service import get_user_backup_meta
  return get_user_backup_meta(user["id"])
def create_backup(authorization: Optional[str], request: Optional[Request] = None) -> dict[str, Any]:
  user = _require_user(authorization, request=request)
  zip_bytes, filename, manifest = build_local_backup_zip(user)
  if IS_LOCAL_MODE:
    from modules.module_auth.remote_client import remote_backup_upload
    return remote_backup_upload(authorization, zip_bytes, filename, manifest, request=request)
  from modules.module_auth.service import save_user_backup
  return save_user_backup(user["id"], zip_bytes, filename=filename, meta=manifest)
def restore_backup(authorization: Optional[str], request: Optional[Request] = None) -> dict[str, Any]:
  user = _require_user(authorization, request=request)
  if IS_LOCAL_MODE:
    from modules.module_auth.remote_client import remote_backup_download
    zip_bytes = remote_backup_download(authorization, request=request)
  else:
    from modules.module_auth.service import get_user_backup_file
    path, _ = get_user_backup_file(user["id"])
    zip_bytes = Path(path).read_bytes()
  return apply_backup_archive(zip_bytes, user)
def delete_backup(authorization: Optional[str], request: Optional[Request] = None) -> dict[str, Any]:
  user = _require_user(authorization, request=request)
  if IS_LOCAL_MODE:
    from modules.module_auth.remote_client import remote_backup_delete
    return remote_backup_delete(authorization, request=request)
  from modules.module_auth.service import delete_user_backup
  return delete_user_backup(user["id"])