from __future__ import annotations
import hashlib
import json
import threading
import time
from typing import Any, Optional
import requests
from fastapi import APIRouter, HTTPException, Request, Response
from config.constants import AUTH_SERVER_URL
from modules.module_auth.hwid import get_hwid
_CACHE_TTL_SECONDS = 30.0
_NETWORK_GRACE_SECONDS = 120.0
_CACHE_LOCK = threading.Lock()
_TOKEN_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
remote_auth_router = APIRouter(prefix="/api/v1/auth", tags=["RemoteAuth"])
_HOP_BY_HOP = {
  "connection",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "te",
  "trailers",
  "transfer-encoding",
  "upgrade",
  "host",
  "content-length",
}
def _token_hash(token: str) -> str:
  return hashlib.sha256(token.encode("utf-8")).hexdigest()
def _extract_token(authorization: Optional[str], request: Optional[Request] = None) -> str:
  if authorization and authorization.startswith("Bearer "):
    return authorization[7:].strip()
  if request is not None:
    if request.headers.get("x-auth-client") == "user":
      return request.cookies.get("fb_user_access") or ""
    return request.cookies.get("fb_user_access") or request.cookies.get("fb_access") or ""
  return ""
def evict_remote_token(token: Optional[str] = None) -> None:
  with _CACHE_LOCK:
    if not token:
      _TOKEN_CACHE.clear()
    else:
      _TOKEN_CACHE.pop(_token_hash(token), None)
def _cache_user_payload(token: str, payload: dict[str, Any]) -> dict[str, Any]:
  if not token or not isinstance(payload, dict) or not payload.get("id"):
    return payload
  with _CACHE_LOCK:
    if len(_TOKEN_CACHE) > 256:
      _TOKEN_CACHE.clear()
    _TOKEN_CACHE[_token_hash(token)] = (time.monotonic(), dict(payload))
  return payload
def _check_feature_access(user: dict[str, Any], feature_key: Optional[str]) -> None:
  role = str(user.get("role") or "").lower()
  status = str(user.get("status") or "").lower()
  if status in ("banned", "locked", "rejected", "pending"):
    raise HTTPException(401, f"ACCOUNT_{status.upper()}")
  if role == "admin":
    return
  if status != "approved" or not user.get("modules_unlocked", True):
    raise HTTPException(403, "LICENSE_REQUIRED")
  if feature_key:
    perms = user.get("permissions")
    if isinstance(perms, list) and feature_key not in perms:
      raise HTTPException(403, "LICENSE_REQUIRED")
def verify_remote_token(
  authorization: Optional[str],
  request: Optional[Request] = None,
  feature_key: Optional[str] = None,
) -> dict[str, Any]:
  token = _extract_token(authorization, request)
  if not token:
    raise HTTPException(401, "Thiếu thông tin xác thực đăng nhập")
  key = _token_hash(token)
  now = time.monotonic()
  cached_entry: Optional[tuple[float, dict[str, Any]]] = None
  with _CACHE_LOCK:
    cached_entry = _TOKEN_CACHE.get(key)
  if cached_entry and (now - cached_entry[0]) < _CACHE_TTL_SECONDS:
    user = dict(cached_entry[1])
    if request is not None:
      expected_user = request.headers.get("x-auth-user-id")
      if expected_user and str(user.get("id")) != expected_user:
        raise HTTPException(401, "SESSION_IDENTITY_CHANGED")
    _check_feature_access(user, feature_key)
    return user
  headers = {
    "Authorization": f"Bearer {token}",
    "X-Auth-Client": "user",
    "X-Machine-Hwid": get_hwid(),
  }
  if request is not None and request.headers.get("x-auth-user-id"):
    headers["X-Auth-User-Id"] = request.headers["x-auth-user-id"]
  try:
    resp = requests.get(f"{AUTH_SERVER_URL}/api/v1/auth/me", headers=headers, timeout=10)
  except requests.RequestException as exc:
    if cached_entry and (now - cached_entry[0]) < _NETWORK_GRACE_SECONDS:
      user = dict(cached_entry[1])
      _check_feature_access(user, feature_key)
      return user
    raise HTTPException(503, f"Không thể kết nối máy chủ xác thực: {exc}") from exc
  if resp.status_code >= 400:
    evict_remote_token(token)
    try:
      detail = resp.json().get("detail", "TOKEN_INVALID")
    except Exception:
      detail = "TOKEN_INVALID"
    raise HTTPException(resp.status_code, detail)
  user = _cache_user_payload(token, resp.json())
  if request is not None:
    expected_user = request.headers.get("x-auth-user-id")
    if expected_user and str(user.get("id")) != expected_user:
      raise HTTPException(401, "SESSION_IDENTITY_CHANGED")
  _check_feature_access(user, feature_key)
  return user
@remote_auth_router.get("/hwid")
def read_local_hwid():
  return {"hwid": get_hwid()}
@remote_auth_router.api_route("/{subpath:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
async def proxy_auth_request(subpath: str, request: Request) -> Response:
  import anyio
  target_url = f"{AUTH_SERVER_URL}/api/v1/auth/{subpath.lstrip('/')}"
  if request.url.query:
    target_url = f"{target_url}?{request.url.query}"
  local_hwid = get_hwid()
  raw_body = await request.body()
  content_type = (request.headers.get("content-type") or "").lower()
  if raw_body and "application/json" in content_type and subpath in {
    "register",
    "login",
    "verify-license",
    "claim-approval",
  }:
    try:
      parsed = json.loads(raw_body.decode("utf-8"))
      if isinstance(parsed, dict) and not parsed.get("hwid"):
        parsed["hwid"] = local_hwid
        raw_body = json.dumps(parsed).encode("utf-8")
    except Exception:
      pass
  fwd_headers = {
    k: v
    for k, v in request.headers.items()
    if k.lower() not in _HOP_BY_HOP
  }
  fwd_headers["X-Machine-Hwid"] = local_hwid
  def _do_request():
    return requests.request(
      method=request.method,
      url=target_url,
      headers=fwd_headers,
      data=raw_body if raw_body else None,
      timeout=20,
      allow_redirects=False,
    )
  try:
    upstream = await anyio.to_thread.run_sync(_do_request)
  except requests.RequestException as exc:
    raise HTTPException(503, f"Không thể kết nối máy chủ xác thực: {exc}") from exc
  if subpath in {"logout", "change-password"} and upstream.status_code < 400:
    tok = _extract_token(request.headers.get("authorization"), request)
    evict_remote_token(tok or None)
  elif subpath == "me" and upstream.status_code == 200:
    tok = _extract_token(request.headers.get("authorization"), request)
    if tok:
      try:
        _cache_user_payload(tok, upstream.json())
      except Exception:
        pass
  elif subpath == "refresh" and upstream.status_code == 200:
    try:
      data = upstream.json()
      new_tok = data.get("access_token")
      if new_tok:
        evict_remote_token(new_tok)
    except Exception:
      pass
  out_headers = {}
  resp_ct = upstream.headers.get("content-type")
  if resp_ct:
    out_headers["Content-Type"] = resp_ct
  response = Response(content=upstream.content, status_code=upstream.status_code, headers=out_headers)
  raw_cookies = upstream.headers.get("set-cookie")
  if raw_cookies:
    response.headers["set-cookie"] = raw_cookies
  return response
def _auth_headers(authorization: Optional[str], request: Optional[Request] = None) -> dict[str, str]:
  token = _extract_token(authorization, request)
  if not token:
    raise HTTPException(401, "Thiếu thông tin xác thực đăng nhập")
  headers = {
    "Authorization": f"Bearer {token}",
    "X-Auth-Client": "user",
    "X-Machine-Hwid": get_hwid(),
  }
  if request is not None and request.headers.get("x-auth-user-id"):
    headers["X-Auth-User-Id"] = request.headers["x-auth-user-id"]
  return headers
def remote_backup_meta(authorization: Optional[str], request: Optional[Request] = None) -> dict[str, Any]:
  headers = _auth_headers(authorization, request)
  try:
    resp = requests.get(f"{AUTH_SERVER_URL}/api/v1/auth/backup", headers=headers, timeout=15)
  except requests.RequestException as exc:
    raise HTTPException(503, f"Không thể kết nối máy chủ sao lưu: {exc}") from exc
  if resp.status_code >= 400:
    detail = resp.json().get("detail") if "application/json" in (resp.headers.get("content-type") or "") else resp.text
    raise HTTPException(resp.status_code, detail or "Không kiểm tra được bản sao lưu.")
  return resp.json()
def remote_backup_upload(
  authorization: Optional[str],
  zip_bytes: bytes,
  filename: str,
  meta: dict[str, Any],
  request: Optional[Request] = None,
) -> dict[str, Any]:
  headers = _auth_headers(authorization, request)
  try:
    resp = requests.put(
      f"{AUTH_SERVER_URL}/api/v1/auth/backup",
      headers=headers,
      files={"file": (filename, zip_bytes, "application/zip")},
      data={"meta": json.dumps(meta, ensure_ascii=False)},
      timeout=120,
    )
  except requests.RequestException as exc:
    raise HTTPException(503, f"Không thể tải bản sao lưu lên máy chủ: {exc}") from exc
  if resp.status_code >= 400:
    detail = resp.json().get("detail") if "application/json" in (resp.headers.get("content-type") or "") else resp.text
    raise HTTPException(resp.status_code, detail or "Tải bản sao lưu thất bại.")
  return resp.json()
def remote_backup_download(authorization: Optional[str], request: Optional[Request] = None) -> bytes:
  headers = _auth_headers(authorization, request)
  try:
    resp = requests.get(f"{AUTH_SERVER_URL}/api/v1/auth/backup/download", headers=headers, timeout=120)
  except requests.RequestException as exc:
    raise HTTPException(503, f"Không thể tải bản sao lưu từ máy chủ: {exc}") from exc
  if resp.status_code >= 400:
    detail = resp.json().get("detail") if "application/json" in (resp.headers.get("content-type") or "") else resp.text
    raise HTTPException(resp.status_code, detail or "Không tải được bản sao lưu.")
  return resp.content
def remote_backup_delete(authorization: Optional[str], request: Optional[Request] = None) -> dict[str, Any]:
  headers = _auth_headers(authorization, request)
  try:
    resp = requests.delete(f"{AUTH_SERVER_URL}/api/v1/auth/backup", headers=headers, timeout=15)
  except requests.RequestException as exc:
    raise HTTPException(503, f"Không thể xóa bản sao lưu trên máy chủ: {exc}") from exc
  if resp.status_code >= 400:
    detail = resp.json().get("detail") if "application/json" in (resp.headers.get("content-type") or "") else resp.text
    raise HTTPException(resp.status_code, detail or "Xóa bản sao lưu thất bại.")
  return resp.json()