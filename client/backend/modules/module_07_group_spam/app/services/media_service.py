from __future__ import annotations
import logging
from pathlib import Path
from typing import Callable, Protocol
import uuid
from fastapi import UploadFile
from ..constants.media_constant import (
  ALLOWED_EXTENSIONS,
  ALLOWED_MIME_PREFIXES,
  CHUNK_SIZE,
  MAX_FILE_COUNT,
  MAX_FILE_SIZE,
  MAX_TOTAL_SIZE,
  MEDIA_CACHE_DIR,
  UPLOAD_MEDIA_DIR,
)
from .local_media import (
  is_media_storage_available,
  download_or_cache_media,
  list_campaign_media,
)
logger = logging.getLogger("module_07.media_service")
class MediaStorageError(RuntimeError):
  pass
class MediaDownloader(Protocol):
  def __call__(self, token: str, campaign_id: str | None = None) -> Path:
    ...
def _is_remote_token(raw: str) -> bool:
  return raw.startswith(("http://", "https://", "campaign/"))
def _safe_path(token: str) -> Path:
  raw = str(token or "").strip().replace("\\", "/").lstrip("/")
  if not raw:
    raise MediaStorageError("Đường dẫn media trống")
  base_dir = UPLOAD_MEDIA_DIR.resolve()
  candidate = (base_dir / raw).resolve()
  if not candidate.is_relative_to(base_dir) or candidate == base_dir:
    raise MediaStorageError("Đường dẫn media không hợp lệ")
  if candidate.suffix.lower() not in ALLOWED_EXTENSIONS:
    raise MediaStorageError("Định dạng media không được hỗ trợ")
  return candidate
def _resolve_local_or_cached(
  raw: str,
  campaign_id: str | None,
  downloader: MediaDownloader,
) -> Path:
  path = _safe_path(raw)
  if path.is_file():
    return path
  cached_candidate = downloader(raw, campaign_id)
  if cached_candidate.is_file():
    return cached_candidate
  raise MediaStorageError(f"Không tìm thấy media: {path.name}")
def resolve_media_paths(
  tokens: list[str],
  campaign_id: str | None = None,
  *,
  downloader: MediaDownloader | None = None,
) -> list[str]:
  fetch_media = downloader or download_or_cache_media
  resolved: list[str] = []
  for token in dict.fromkeys(tokens):
    raw = str(token or "").strip()
    if not raw:
      continue
    if _is_remote_token(raw):
      try:
        resolved.append(str(fetch_media(raw, campaign_id)))
        continue
      except Exception as exc:
        raise MediaStorageError(f"Không thể tải media từ cloud ({raw}): {exc}") from exc
    try:
      resolved.append(str(_resolve_local_or_cached(raw, campaign_id, fetch_media)))
    except MediaStorageError:
      raise
    except Exception as exc:
      raise MediaStorageError(f"Không tìm thấy media: {raw}") from exc
  return resolved
def resolve_media_tokens_for_config(
  tokens: list[str],
  campaign_id: str | None = None,
  *,
  downloader: MediaDownloader | None = None,
) -> list[str]:
  fetch_media = downloader or download_or_cache_media
  validated: list[str] = []
  for token in dict.fromkeys(tokens):
    raw = str(token or "").strip()
    if not raw:
      continue
    if _is_remote_token(raw):
      validated.append(raw)
      continue
    _resolve_local_or_cached(raw, campaign_id, fetch_media)
    validated.append(raw)
  return validated
def _validate_upload_metadata(file: UploadFile) -> str:
  extension = Path(file.filename or "").suffix.lower()
  content_type = (file.content_type or "").lower()
  if extension not in ALLOWED_EXTENSIONS or not content_type.startswith(ALLOWED_MIME_PREFIXES):
    raise MediaStorageError(f"Tệp {file.filename or '(không tên)'} không phải ảnh/video được hỗ trợ")
  return extension
def _read_validated_content(file: UploadFile, current_total_size: int) -> tuple[bytes, int, int]:
  content = file.file.read()
  size = len(content)
  new_total_size = current_total_size + size
  if size > MAX_FILE_SIZE:
    raise MediaStorageError(f"Tệp {file.filename} vượt quá 25 MB")
  if new_total_size > MAX_TOTAL_SIZE:
    raise MediaStorageError("Tổng dung lượng tải lên vượt quá 100 MB")
  return content, size, new_total_size
def _persist_media_file(
  camp_upload_dir: Path,
  saved_name: str,
  content: bytes,
  created_local_files: list[Path],
) -> None:
  target_path = camp_upload_dir / saved_name
  target_path.write_bytes(content)
  created_local_files.append(target_path)
def _cleanup_files(paths: list[Path]) -> None:
  for path in paths:
    path.unlink(missing_ok=True)
def save_uploaded_media(
  files: list[UploadFile],
  campaign_id: str | None = None,
) -> list[dict[str, str | int | None]]:
  if len(files) > MAX_FILE_COUNT:
    raise MediaStorageError(f"Chỉ được tải tối đa {MAX_FILE_COUNT} tệp mỗi lần")
  active_campaign_id = str(campaign_id or "").strip() or uuid.uuid4().hex
  UPLOAD_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
  camp_upload_dir = UPLOAD_MEDIA_DIR / active_campaign_id
  camp_upload_dir.mkdir(parents=True, exist_ok=True)
  uploaded: list[dict[str, str | int | None]] = []
  created_local_files: list[Path] = []
  total_size = 0
  try:
    for file in files:
      extension = _validate_upload_metadata(file)
      content, size, total_size = _read_validated_content(file, total_size)
      saved_name = f"{uuid.uuid4().hex}{extension}"
      _persist_media_file(camp_upload_dir, saved_name, content, created_local_files)
      relative_path = f"{active_campaign_id}/{saved_name}"
      uploaded.append({
        "original_name": file.filename,
        "saved_name": saved_name,
        "path": relative_path,
        "relative_path": relative_path,
        "url": None,
        "size": size,
        "campaign_id": active_campaign_id,
      })
  except Exception as exc:
    _cleanup_files(created_local_files)
    if isinstance(exc, MediaStorageError):
      raise
    raise MediaStorageError(f"Không thể lưu media: {exc}") from exc
  return uploaded
def list_stored_media(
  campaign_id: str | None = None,
  *,
  remote_lister: Callable[[str], list[dict[str, str | int]]] | None = None,
) -> list[dict[str, str | int]]:
  if campaign_id and is_media_storage_available():
    fetch_remote = remote_lister or list_campaign_media
    remote_items = fetch_remote(campaign_id)
    if remote_items:
      return remote_items
  UPLOAD_MEDIA_DIR.mkdir(parents=True, exist_ok=True)
  return [
    {
      "name": path.name,
      "path": path.relative_to(UPLOAD_MEDIA_DIR).as_posix(),
      "relative_path": path.relative_to(UPLOAD_MEDIA_DIR).as_posix(),
      "size": path.stat().st_size,
    }
    for path in sorted(UPLOAD_MEDIA_DIR.rglob("*"), key=lambda item: item.stat().st_mtime, reverse=True)
    if path.is_file() and path.suffix.lower() in ALLOWED_EXTENSIONS
  ]
__all__ = [
  "MediaStorageError",
  "list_stored_media",
  "resolve_media_paths",
  "resolve_media_tokens_for_config",
  "save_uploaded_media",
  "UPLOAD_MEDIA_DIR",
]