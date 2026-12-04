import os
import requests
import asyncio
from typing import Dict, Any
from sqlalchemy.orm import Session
from modules.module_06_omnichannel_chat.repositories import PageRepository
from modules.module_06_omnichannel_chat.services.facebook_auth import FacebookAPIError, FacebookAuthService
FACEBOOK_API_VERSION = os.getenv("FACEBOOK_GRAPH_API_VERSION", "v19.0")
REACTION_TYPES = ("LIKE", "LOVE", "CARE", "HAHA", "WOW", "SAD", "ANGRY")
COMMENT_ORDERS = ("chronological", "reverse_chronological")
COMMENTS_PAGE_SIZE = 25
REPLIES_PAGE_SIZE = 3
MAX_PAGE_SIZE = 100
COMMENT_FIELDS = (
  "id,message,created_time,like_count,is_hidden,user_likes,can_like,can_reply_privately,permalink_url,"
  "from{id,name,picture.width(100).height(100){url}},"
  "reactions.summary(total_count),"
  "attachment{media,target,type,url,subattachments},parent{id}"
)
class FacebookPostService:
  def __init__(self, db: Session):
    self.db = db
    self.page_repo = PageRepository(db)
    self.auth_service = FacebookAuthService(db)
  def is_internal_page_post(self, post_id: str, page_id: str) -> bool:
    if not post_id or not page_id:
      return False
    if "_" in str(post_id):
      target_id = str(post_id).split("_")[0]
      return target_id == str(page_id)
    return True
  async def _fetch_reaction_breakdown(self, post_id: str, access_token: str) -> Dict[str, int]:
    fields = ",".join(
      f"reactions.type({t}).summary(total_count).limit(0).as({t.lower()})"
      for t in REACTION_TYPES
    )
    url = f"https://graph.facebook.com/{FACEBOOK_API_VERSION}/{post_id}"
    params = {"fields": fields, "access_token": access_token}
    try:
      response = await asyncio.to_thread(requests.get, url, params=params, timeout=15)
      data = response.json()
    except Exception as e:
      print(f"[FacebookPostService] Reaction breakdown skipped (network): {e}")
      return {}
    if not isinstance(data, dict) or "error" in data:
      err = (data or {}).get("error", {}) if isinstance(data, dict) else {}
      print(f"[FacebookPostService] Reaction breakdown skipped: {err.get('message', 'unknown')}")
      return {}
    breakdown: Dict[str, int] = {}
    for t in REACTION_TYPES:
      key = t.lower()
      node = data.get(key)
      if not isinstance(node, dict):
        continue
      summary = node.get("summary")
      count = summary.get("total_count") if isinstance(summary, dict) else None
      if isinstance(count, int) and count > 0:
        breakdown[key] = count
    return breakdown
  async def _fetch_post_insights(self, post_id: str, access_token: str):
    metrics = (
      "post_media_view,post_total_media_view_unique,"
      "post_video_view_time,post_video_avg_time_watched,"
      "post_clicks,post_video_views"
    )
    url = f"https://graph.facebook.com/{FACEBOOK_API_VERSION}/{post_id}/insights"
    params = {"metric": metrics, "period": "lifetime", "access_token": access_token}
    try:
      response = await asyncio.to_thread(requests.get, url, params=params, timeout=15)
      data = response.json()
    except Exception as e:
      print(f"[FacebookPostService] Post insights skipped (network): {e}")
      return None
    if not isinstance(data, dict) or "error" in data:
      err = (data or {}).get("error", {}) if isinstance(data, dict) else {}
      print(f"[FacebookPostService] Post insights skipped: {err.get('message', 'unknown')}")
      return None
    raw = {}
    for item in data.get("data") or []:
      if not isinstance(item, dict):
        continue
      values = item.get("values") or []
      value = values[0].get("value") if values and isinstance(values[0], dict) else None
      if isinstance(value, dict):
        value = sum(v for v in value.values() if isinstance(v, int))
      if isinstance(value, int):
        raw[item.get("name")] = value
    out = {}
    for key, metric in (
      ("views", "post_media_view"),
      ("viewers", "post_total_media_view_unique"),
      ("watch_time_ms", "post_video_view_time"),
      ("avg_watch_ms", "post_video_avg_time_watched"),
      ("clicks", "post_clicks"),
      ("video_views", "post_video_views"),
    ):
      if raw.get(metric):
        out[key] = raw[metric]
    if "views" not in out and out.get("video_views"):
      out["views"] = out["video_views"]
    return out or None
  async def _fetch_comment_total(self, post_id: str, access_token: str):
    url = f"https://graph.facebook.com/{FACEBOOK_API_VERSION}/{post_id}"
    params = {
      "fields": "comments.filter(stream).summary(total_count).limit(0)",
      "access_token": access_token,
    }
    try:
      response = await asyncio.to_thread(requests.get, url, params=params, timeout=15)
      data = response.json()
    except Exception as e:
      print(f"[FacebookPostService] Comment total skipped (network): {e}")
      return None
    if not isinstance(data, dict) or "error" in data:
      err = (data or {}).get("error", {}) if isinstance(data, dict) else {}
      print(f"[FacebookPostService] Comment total skipped: {err.get('message', 'unknown')}")
      return None
    summary = (data.get("comments") or {}).get("summary")
    count = summary.get("total_count") if isinstance(summary, dict) else None
    return count if isinstance(count, int) else None
  async def get_comments(
    self,
    object_id: str,
    page_id: str,
    order: str = None,
    after: str = None,
    limit: int = COMMENTS_PAGE_SIZE,
    nest_replies: int = 0,
    deep: bool = False,
  ) -> Dict[str, Any]:
    page = self.page_repo.get_by_page_id(page_id)
    if not page or not page.page_access_token:
      raise ValueError(f"Page or page access token not found for Page ID {page_id}")
    fields = COMMENT_FIELDS
    if nest_replies > 0:
      inner = f"comments.filter(stream).summary(true).limit({int(nest_replies)})"
      fields = COMMENT_FIELDS + "," + inner + "{" + COMMENT_FIELDS + "}"
    try:
      size = int(limit)
    except (TypeError, ValueError):
      size = COMMENTS_PAGE_SIZE
    params = {
      "fields": fields,
      "filter": "stream" if deep else "toplevel",
      "limit": max(1, min(size, MAX_PAGE_SIZE)),
      "access_token": page.page_access_token,
    }
    order = str(order or "").strip().lower()
    if order in COMMENT_ORDERS:
      params["order"] = order
    if after:
      params["after"] = str(after)
    url = f"https://graph.facebook.com/{FACEBOOK_API_VERSION}/{object_id}/comments"
    try:
      response = await asyncio.to_thread(requests.get, url, params=params, timeout=15)
      response_json = response.json()
    except Exception as e:
      raise FacebookAPIError(f"Network error fetching comments: {str(e)}")
    self.auth_service.handle_api_errors(response_json)
    return response_json
  async def get_post_reactions(
    self,
    post_id: str,
    page_id: str,
    reaction_type: str = None,
    after: str = None,
    limit: int = 100,
  ) -> Dict[str, Any]:
    page = self.page_repo.get_by_page_id(page_id)
    if not page or not page.page_access_token:
      raise ValueError(f"Page or page access token not found for Page ID {page_id}")
    try:
      size = int(limit)
    except (TypeError, ValueError):
      size = 100
    params = {
      "fields": "id,name,type,profile_type,picture{url,is_silhouette}",
      "summary": "total_count",
      "limit": max(1, min(size, 100)),
      "access_token": page.page_access_token,
    }
    rt = str(reaction_type or "").strip().upper()
    if rt in REACTION_TYPES:
      params["type"] = rt
    if after:
      params["after"] = str(after)
    url = f"https://graph.facebook.com/{FACEBOOK_API_VERSION}/{post_id}/reactions"
    try:
      response = await asyncio.to_thread(requests.get, url, params=params, timeout=15)
      response_json = response.json()
    except Exception as e:
      raise FacebookAPIError(f"Network error fetching reactions: {str(e)}")
    self.auth_service.handle_api_errors(response_json)
    return response_json
  async def get_post_details(self, post_id: str, page_id: str, order: str = None) -> Dict[str, Any]:
    if not self.is_internal_page_post(post_id, page_id):
      print(f"[FacebookPostService] Post {post_id} belongs to external group/page. Returning external post payload.")
      return {
        "id": post_id,
        "is_external": True,
        "message": "📌 Bài viết này được đăng trong Nhóm hoặc Trang khác.",
        "created_time": None,
        "full_picture": None,
        "source": None,
        "comments": {"data": [], "summary": {"total_count": 0}},
        "reactions": {"summary": {"total_count": 0}},
        "shares": {"count": 0}
      }
    page = self.page_repo.get_by_page_id(page_id)
    if not page or not page.page_access_token:
      raise ValueError(f"Page or page access token not found for Page ID {page_id}")
    order = str(order or "").strip().lower()
    outer = "comments.filter(toplevel)"
    if order in COMMENT_ORDERS:
      outer += f".order({order})"
    outer += f".summary(true).limit({COMMENTS_PAGE_SIZE})"
    inner = f"comments.filter(stream).summary(true).limit({REPLIES_PAGE_SIZE})"
    comments_field = (
      outer + "{" + COMMENT_FIELDS + "," + inner + "{" + COMMENT_FIELDS + "}}"
    )
    fields = (
      "id,message,created_time,shares,permalink_url,"
      "reactions.summary(total_count,viewer_reaction),"
      "likes.summary(total_count,can_like,has_liked).limit(0),"
      "attachments{media,url,type},"
      + comments_field
    )
    url = f"https://graph.facebook.com/{FACEBOOK_API_VERSION}/{post_id}"
    params = {
      "fields": fields,
      "access_token": page.page_access_token
    }
    try:
      response, breakdown, comment_total, insights = await asyncio.gather(
        asyncio.to_thread(requests.get, url, params=params, timeout=15),
        self._fetch_reaction_breakdown(post_id, page.page_access_token),
        self._fetch_comment_total(post_id, page.page_access_token),
        self._fetch_post_insights(post_id, page.page_access_token),
      )
      response_json = response.json()
    except Exception as e:
      raise FacebookAPIError(f"Network error fetching post details: {str(e)}")
    if "error" in response_json:
      err_detail = response_json.get("error", {})
      err_code = err_detail.get("code")
      if err_code in (10, 200, 100):
        return {
          "id": post_id,
          "is_external": True,
          "message": f"📌 {err_detail.get('message', 'Bài viết không thuộc quyền quản lý của Fanpage.')}",
          "comments": {"data": [], "summary": {"total_count": 0}},
          "reactions": {"summary": {"total_count": 0}}
        }
    self.auth_service.handle_api_errors(response_json)
    if "attachments" in response_json and isinstance(response_json["attachments"], dict):
      attachments = response_json["attachments"].get("data", [])
      if attachments and isinstance(attachments, list) and len(attachments) > 0:
        att = attachments[0]
        if isinstance(att, dict):
          att_type = att.get("type", "")
          media = att.get("media") or {}
          if not isinstance(media, dict):
            media = {}
          if "video" in str(att_type):
            response_json["source"] = media.get("source", "") or att.get("url", "")
          else:
            img_dict = media.get("image") or {}
            if not isinstance(img_dict, dict):
              img_dict = {}
            img_src = img_dict.get("src", "")
            response_json["full_picture"] = img_src or att.get("url", "")
    if breakdown:
      response_json["reaction_breakdown"] = breakdown
    if comment_total is not None:
      response_json["comment_total"] = comment_total
    if insights:
      response_json["insights"] = insights
    return response_json
  async def set_post_like(self, post_id: str, page_id: str, liked: bool = True) -> Dict[str, Any]:
    page = self.page_repo.get_by_page_id(page_id)
    if not page or not page.page_access_token:
      raise ValueError(f"Page or page access token not found for Page ID {page_id}")
    url = f"https://graph.facebook.com/{FACEBOOK_API_VERSION}/{post_id}/likes"
    params = {"access_token": page.page_access_token}
    try:
      response = await asyncio.to_thread(
        requests.post if liked else requests.delete, url, params=params, timeout=15
      )
      response_json = response.json()
      print(f"[Post Like] liked={liked} -> {response_json}", flush=True)
    except Exception as e:
      raise FacebookAPIError(f"Network error liking post: {str(e)}")
    self.auth_service.handle_api_errors(response_json)
    return response_json
  async def create_post_comment(self, post_id: str, page_id: str, message: str, attachment_url: str = None) -> Dict[str, Any]:
    page = self.page_repo.get_by_page_id(page_id)
    if not page or not page.page_access_token:
      raise ValueError(f"Page or page access token not found for Page ID {page_id}")
    url = f"https://graph.facebook.com/{FACEBOOK_API_VERSION}/{post_id}/comments"
    payload = {}
    if message:
      payload["message"] = message
    if attachment_url:
      payload["attachment_url"] = attachment_url
    params = {"access_token": page.page_access_token}
    try:
      response = await asyncio.to_thread(
        requests.post, url, params=params, json=payload, timeout=15
      )
      response_json = response.json()
    except Exception as e:
      raise FacebookAPIError(f"Network error creating comment on post: {str(e)}")
    self.auth_service.handle_api_errors(response_json)
    return response_json