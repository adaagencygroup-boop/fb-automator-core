import asyncio
import hashlib
import hmac
import json
import os
from typing import Any, Dict, Iterable, Optional, Set
from fastapi import APIRouter, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect, status
from modules.module_auth.service import bearer_user
webhook_router = APIRouter(prefix="/api/facebook", tags=["Facebook Webhook Relay"])
_MAX_PAGES_PER_SOCKET = 500
class _WebhookRelayManager:
  def __init__(self) -> None:
    self._connections: Dict[WebSocket, Set[str]] = {}
    self._page_subscribers: Dict[str, Set[WebSocket]] = {}
  def set_pages(self, websocket: WebSocket, page_ids: Iterable[Any]) -> int:
    normalized = {str(pid).strip() for pid in page_ids if str(pid).strip()}
    if len(normalized) > _MAX_PAGES_PER_SOCKET:
      normalized = set(list(normalized)[:_MAX_PAGES_PER_SOCKET])
    previous = self._connections.get(websocket, set())
    for pid in previous - normalized:
      subs = self._page_subscribers.get(pid)
      if subs:
        subs.discard(websocket)
        if not subs:
          self._page_subscribers.pop(pid, None)
    for pid in normalized - previous:
      self._page_subscribers.setdefault(pid, set()).add(websocket)
    self._connections[websocket] = normalized
    return len(normalized)
  def disconnect(self, websocket: WebSocket) -> None:
    previous = self._connections.pop(websocket, set())
    for pid in previous:
      subs = self._page_subscribers.get(pid)
      if subs:
        subs.discard(websocket)
        if not subs:
          self._page_subscribers.pop(pid, None)
  async def relay_page_entry(self, page_id: str, entry: Dict[str, Any]) -> None:
    targets = list(self._page_subscribers.get(page_id) or ())
    if not targets:
      return
    message = {"type": "fb_webhook_event", "payload": {"object": "page", "entry": [entry]}}
    for ws in targets:
      try:
        await ws.send_json(message)
      except Exception:
        self.disconnect(ws)
_relay = _WebhookRelayManager()
def _verify_signature(raw_body: bytes, signature_header: str) -> bool:
  secret = os.getenv("FACEBOOK_APP_SECRET", "").strip()
  if not secret:
    return True
  if not signature_header or not signature_header.startswith("sha256="):
    return False
  expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
  return hmac.compare_digest(signature_header[7:].strip(), expected)
@webhook_router.get("/webhook")
def verify_webhook(
  mode: Optional[str] = Query(None, alias="hub.mode"),
  token: Optional[str] = Query(None, alias="hub.verify_token"),
  challenge: Optional[str] = Query(None, alias="hub.challenge"),
):
  expected = os.getenv("FACEBOOK_WEBHOOK_VERIFY_TOKEN", "omnichannel_verify_token_2026").strip()
  if mode == "subscribe" and token and hmac.compare_digest(token, expected):
    return Response(content=challenge or "", media_type="text/plain")
  raise HTTPException(
    status_code=status.HTTP_403_FORBIDDEN,
    detail="Verification token mismatch or invalid mode",
  )
@webhook_router.post("/webhook")
async def receive_webhook_event(request: Request):
  raw_body = await request.body()
  if not _verify_signature(raw_body, request.headers.get("x-hub-signature-256", "")):
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid webhook signature")
  try:
    payload = json.loads(raw_body.decode("utf-8"))
  except Exception:
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON payload")
  if isinstance(payload, dict) and payload.get("object") == "page":
    entries = payload.get("entry")
    if isinstance(entries, list):
      for entry in entries:
        if not isinstance(entry, dict):
          continue
        page_id = str(entry.get("id") or "").strip()
        if page_id:
          await _relay.relay_page_entry(page_id, entry)
    return Response(content="EVENT_RECEIVED", status_code=200)
  raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown event subscription object")
@webhook_router.websocket("/ws/relay")
async def webhook_relay_socket(websocket: WebSocket):
  await websocket.accept()
  authenticated = False
  try:
    raw = await asyncio.wait_for(websocket.receive_text(), timeout=10.0)
    first_msg = json.loads(raw) if raw else {}
    if not isinstance(first_msg, dict):
      first_msg = {}
    token = str(first_msg.get("token") or "").strip()
    auth_header = f"Bearer {token}" if token else websocket.headers.get("authorization")
    await asyncio.to_thread(bearer_user, auth_header, True, websocket)
    authenticated = True
    count = _relay.set_pages(websocket, first_msg.get("page_ids") or [])
    await websocket.send_json({"type": "subscribed", "count": count})
    while True:
      raw_next = await websocket.receive_text()
      try:
        msg = json.loads(raw_next)
      except Exception:
        continue
      if not isinstance(msg, dict):
        continue
      msg_type = msg.get("type")
      if msg_type == "subscribe":
        count = _relay.set_pages(websocket, msg.get("page_ids") or [])
        await websocket.send_json({"type": "subscribed", "count": count})
      elif msg_type == "ping":
        await websocket.send_json({"type": "pong"})
  except HTTPException:
    if not authenticated:
      try:
        await websocket.send_json({"type": "error", "detail": "UNAUTHORIZED"})
      except Exception:
        pass
    try:
      await websocket.close(code=1008)
    except Exception:
      pass
  except (WebSocketDisconnect, asyncio.TimeoutError):
    pass
  except Exception:
    try:
      await websocket.close(code=1011)
    except Exception:
      pass
  finally:
    _relay.disconnect(websocket)