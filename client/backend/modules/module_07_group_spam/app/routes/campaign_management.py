from __future__ import annotations
from datetime import datetime, timedelta, timezone
import json
import math
import re
import uuid
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from core.database.connection import db
from modules.module_02_account_manager.api.router import scoped_owner
from modules.module_02_account_manager.context import normalize_owner, owner_scope
from ..services.campaign import _friendly_automation_error
from ..services.local_media import delete_campaign_media
router = APIRouter(tags=["Module 07: Campaigns & History"])
MODULE_07_TIMEZONE = timezone(timedelta(hours=7))
async def scoped_group_owner(request: Request):
  user_id = request.scope.get("state", {}).get("module_07_user_id")
  if user_id is None:
    async for owner in scoped_owner(request):
      yield owner
    return
  values = [
    request.headers.get("X-User-Id"),
    request.headers.get("X-Owner-Username"),
    request.query_params.get("user_id"),
    request.query_params.get("owner_username"),
  ]
  if request.method in ("POST", "PATCH"):
    try:
      body = await request.json()
    except Exception:
      body = {}
    if isinstance(body, dict):
      values.extend([body.get("user_id"), body.get("owner_username")])
      accounts = body.get("accounts")
      if isinstance(accounts, list):
        values.extend(
          value
          for account in accounts
          if isinstance(account, dict)
          for value in (account.get("user_id"), account.get("owner_username"))
        )
  owners = {normalize_owner(value) for value in values if normalize_owner(value) is not None}
  if len(owners) > 1 or any(len(owner) > 100 for owner in owners):
    raise HTTPException(422, "Owner không hợp lệ hoặc mâu thuẫn")
  explicit_owner = next(iter(owners), None)
  authenticated_owner = str(user_id)
  if explicit_owner is not None and explicit_owner != authenticated_owner:
    raise HTTPException(403, "Không có quyền truy cập dữ liệu của người dùng khác")
  with owner_scope(authenticated_owner):
    yield authenticated_owner
@router.post("/campaigns/draft")
def save_campaign_draft(payload: dict[str, Any], owner: str | None = Depends(scoped_group_owner)):
  name = str(payload.get("name") or "").strip()
  if not name:
    raise HTTPException(422, "Vui lòng nhập tên chiến dịch")
  action_type = str(payload.get("action_type") or "POST").upper()
  if action_type not in {"POST", "COMMENT"}:
    raise HTTPException(422, "Loại chiến dịch không hợp lệ")
  campaign_id = str(payload.get("campaign_id") or "").strip() or str(uuid.uuid4())
  description = str(payload.get("description") or "").strip() or None
  config = payload.get("config")
  if config is not None and not isinstance(config, dict):
    raise HTTPException(422, "Cấu hình chiến dịch không hợp lệ")
  config_json = json.dumps(config, ensure_ascii=False) if config is not None else None
  row = db.fetch_one(
    """
        INSERT INTO group_spam_campaigns
            (campaign_id, owner_key, name, description, action_type, status, draft_config_json)
        VALUES (?, ?, ?, ?, ?, 'DRAFT', ?::jsonb)
        ON CONFLICT (campaign_id) DO UPDATE SET
            name = EXCLUDED.name,
            description = EXCLUDED.description,
            action_type = EXCLUDED.action_type,
            draft_config_json = COALESCE(EXCLUDED.draft_config_json, group_spam_campaigns.draft_config_json),
            updated_at = now()
        WHERE group_spam_campaigns.owner_key = EXCLUDED.owner_key
        RETURNING campaign_id AS id, name, description, action_type, created_at
        """,
    (campaign_id, owner or "", name, description, action_type, config_json),
  )
  if not row:
    raise HTTPException(409, "Không thể lưu chiến dịch này")
  return {"campaign": row, "success": True}
def _history_result_message(status: str | None, message: str | None) -> str:
  value = str(message or "")
  if str(status or "").upper() == "FAILED" and value:
    return _friendly_automation_error(value)["message"]
  return value
def _history_group_uid(group_key: str | None, group_url: str | None) -> str:
  url_match = re.search(r"/groups/([^/?#]+)", str(group_url or ""), flags=re.IGNORECASE)
  if url_match:
    return url_match.group(1)
  key = str(group_key or "").strip()
  return key[6:] if key.lower().startswith("group_") else key
def _is_post_permalink(url: str | None) -> bool:
  value = str(url or "").lower()
  return any(
    token in value
    for token in ("/posts/", "/permalink/", "story_fbid=", "/share/p/", "/share/v/")
  )
def _append_local_date_range(
  where_clauses: list[str],
  params: list[Any],
  column: str,
  start_date: str | None,
  end_date: str | None,
) -> None:
  if db.is_sqlite:
    if start_date and start_date.strip():
      start_utc = datetime.strptime(start_date.strip()[:10], "%Y-%m-%d").replace(tzinfo=MODULE_07_TIMEZONE).astimezone(timezone.utc)
      where_clauses.append(f"substr(replace({column}, 'T', ' '), 1, 19) >= ?")
      params.append(start_utc.strftime("%Y-%m-%d %H:%M:%S"))
    if end_date and end_date.strip():
      end_utc = (datetime.strptime(end_date.strip()[:10], "%Y-%m-%d") + timedelta(days=1)).replace(tzinfo=MODULE_07_TIMEZONE).astimezone(timezone.utc)
      where_clauses.append(f"substr(replace({column}, 'T', ' '), 1, 19) < ?")
      params.append(end_utc.strftime("%Y-%m-%d %H:%M:%S"))
    return
  if start_date and start_date.strip():
    where_clauses.append(f"{column} >= (CAST(? AS DATE)::timestamp AT TIME ZONE 'Asia/Ho_Chi_Minh')")
    params.append(start_date.strip())
  if end_date and end_date.strip():
    where_clauses.append(f"{column} < ((CAST(? AS DATE) + INTERVAL '1 day') AT TIME ZONE 'Asia/Ho_Chi_Minh')")
    params.append(end_date.strip())
@router.get("/campaigns")
def list_campaigns(
  q: str | None = Query(None, description="Tìm theo tên chiến dịch"),
  time_filter: str = Query("all", description="Khoảng thời gian: all, today, 7days, 30days, custom"),
  from_date: str | None = Query(None, description="Từ ngày (YYYY-MM-DD)"),
  to_date: str | None = Query(None, description="Đến ngày (YYYY-MM-DD)"),
  action_type: str = Query("ALL", description="Loại tác vụ: ALL, POST, COMMENT"),
  status: str = Query("ALL", description="Trạng thái: ALL, COMPLETED, FAILED"),
  owner: str | None = Depends(scoped_group_owner),
):
  where_clauses = ["1=1"]
  params: list[Any] = []
  sub_params: list[Any] = []
  if owner:
    where_clauses.append("c.owner_key = ?")
    params.append(owner)
    run_owner_clause = "AND r.owner_key = ?"
    log_owner_clause = "AND l.owner_key = ?"
    sub_params.extend([owner, owner])
  else:
    run_owner_clause = ""
    log_owner_clause = ""
  if q and q.strip():
    where_clauses.append("LOWER(c.name) LIKE ?")
    params.append(f"%{q.strip().lower()}%")
  if action_type and action_type.upper() in {"POST", "COMMENT"}:
    where_clauses.append("c.action_type = ?")
    params.append(action_type.upper())
  now = datetime.now(MODULE_07_TIMEZONE)
  if time_filter == "today":
    today_str = now.strftime("%Y-%m-%d")
    _append_local_date_range(where_clauses, params, "c.created_at", today_str, today_str)
  elif time_filter == "7days":
    seven_days_ago = (now - timedelta(days=7)).strftime("%Y-%m-%d")
    _append_local_date_range(where_clauses, params, "c.created_at", seven_days_ago, None)
  elif time_filter == "30days":
    thirty_days_ago = (now - timedelta(days=30)).strftime("%Y-%m-%d")
    _append_local_date_range(where_clauses, params, "c.created_at", thirty_days_ago, None)
  elif time_filter == "custom":
    _append_local_date_range(where_clauses, params, "c.created_at", from_date, to_date)
  normalized_status = str(status or "ALL").upper()
  if normalized_status != "ALL":
    where_clauses.append("c.status = ?")
    params.append(normalized_status)
  where_sql = " AND ".join(where_clauses)
  if db.is_sqlite:
    base_rows = db.fetch_all(
      f"""
      SELECT
        c.campaign_id AS id,
        c.name,
        c.description,
        c.action_type,
        c.status AS campaign_status,
        c.draft_config_json,
        c.created_at
      FROM group_spam_campaigns c
      WHERE {where_sql}
      """,
      tuple(params),
    )
    cids = [str(r["id"]) for r in base_rows]
    latest_run: dict[str, dict[str, Any]] = {}
    run_counts: dict[str, int] = {}
    log_stats: dict[str, tuple[int, int]] = {}
    if cids:
      ph = ",".join("?" for _ in cids)
      run_where = f"campaign_id IN ({ph})" + (" AND owner_key = ?" if owner else "")
      run_args = tuple(cids) + ((owner,) if owner else ())
      for rr in db.fetch_all(
        f"SELECT campaign_id, started_at, finished_at, synced_at, status "
        f"FROM group_spam_runs WHERE {run_where} ORDER BY run_number DESC",
        run_args,
      ):
        cid = str(rr["campaign_id"])
        run_counts[cid] = run_counts.get(cid, 0) + 1
        if cid not in latest_run:
          latest_run[cid] = rr
      log_where = f"campaign_id IN ({ph})" + (" AND owner_key = ?" if owner else "")
      log_args = tuple(cids) + ((owner,) if owner else ())
      for lr in db.fetch_all(
        f"SELECT campaign_id, "
        f"COUNT(DISTINCT account_uid) AS total_accounts_run, "
        f"SUM(CASE WHEN status = 'SUCCESS' THEN 1 ELSE 0 END) AS total_interactions "
        f"FROM group_spam_logs WHERE {log_where} GROUP BY campaign_id",
        log_args,
      ):
        log_stats[str(lr["campaign_id"])] = (
          int(lr.get("total_accounts_run") or 0),
          int(lr.get("total_interactions") or 0),
        )
    rows = []
    for row in base_rows:
      cid = str(row["id"])
      lr = latest_run.get(cid) or {}
      last_run_at = lr.get("started_at") or lr.get("finished_at") or lr.get("synced_at")
      acc_cnt, inter_cnt = log_stats.get(cid, (0, 0))
      if not acc_cnt and row.get("draft_config_json"):
        try:
          dc = json.loads(row["draft_config_json"]) if isinstance(row["draft_config_json"], str) else row["draft_config_json"]
          if isinstance(dc, dict) and isinstance(dc.get("account_ids"), list):
            acc_cnt = len(dc["account_ids"])
        except Exception:
          pass
      rows.append(
        {
          "id": cid,
          "name": row["name"],
          "description": row.get("description") or "",
          "action_type": row["action_type"],
          "campaign_status": row.get("campaign_status"),
          "created_at": row["created_at"],
          "last_run_at": last_run_at,
          "total_accounts_run": acc_cnt,
          "total_interactions": inter_cnt,
          "total_runs": run_counts.get(cid, 0),
        }
      )
    rows.sort(key=lambda r: str(r["last_run_at"] or r["created_at"] or ""), reverse=True)
  else:
    query = f"""
      SELECT
        c.campaign_id AS id,
        c.name,
        c.description,
        c.action_type,
        c.status AS campaign_status,
        c.created_at,
        COALESCE(lr.started_at, lr.finished_at, lr.synced_at) AS last_run_at,
        lr.status AS latest_status,
        COALESCE(rc.total_runs, 0) AS total_runs,
        COALESCE(NULLIF(ac.total_accounts_run, 0), jsonb_array_length(c.draft_config_json->'account_ids'), 0) AS total_accounts_run,
        COALESCE(ac.total_interactions, 0) AS total_interactions
      FROM group_spam_campaigns c
      LEFT JOIN LATERAL (
        SELECT r.started_at, r.finished_at, r.synced_at, r.status
        FROM group_spam_runs r
        WHERE r.campaign_id = c.campaign_id
        ORDER BY r.run_number DESC
        LIMIT 1
      ) lr ON TRUE
      LEFT JOIN LATERAL (
        SELECT COUNT(r.run_id) AS total_runs
        FROM group_spam_runs r
        WHERE r.campaign_id = c.campaign_id
        {run_owner_clause}
      ) rc ON TRUE
      LEFT JOIN LATERAL (
        SELECT
          COUNT(DISTINCT l.account_uid) AS total_accounts_run,
          COUNT(*) FILTER (WHERE l.status = 'SUCCESS') AS total_interactions
        FROM group_spam_logs l
        WHERE l.campaign_id = c.campaign_id
        {log_owner_clause}
      ) ac ON TRUE
      WHERE {where_sql}
      ORDER BY COALESCE(lr.started_at, lr.finished_at, lr.synced_at, c.created_at) DESC
    """
    rows = db.fetch_all(query, tuple(sub_params + params))
  items = []
  for row in rows:
    st = str(row.get("campaign_status") or "DRAFT").upper()
    items.append({
      "id": row["id"],
      "name": row["name"],
      "description": row.get("description") or "",
      "action_type": row["action_type"],
      "created_at": row["created_at"],
      "last_run_at": row["last_run_at"] or row["created_at"],
      "status": st,
      "total_accounts_run": row.get("total_accounts_run") or 0,
      "total_interactions": row.get("total_interactions") or 0,
      "total_runs": row.get("total_runs") or 0,
    })
  return {"campaigns": items, "count": len(items)}
@router.get("/campaigns/{campaign_id}/details")
def get_campaign_details(
  campaign_id: str,
  owner: str | None = Depends(scoped_group_owner),
):
  campaign_where = "c.campaign_id = ?"
  campaign_params: list[Any] = [campaign_id]
  if owner:
    campaign_where += " AND c.owner_key = ?"
    campaign_params.append(owner)
  if db.is_sqlite:
    campaign = db.fetch_one(
      f"""
      SELECT
        c.campaign_id AS id,
        c.name,
        c.description,
        c.action_type,
        c.created_at
      FROM group_spam_campaigns c
      WHERE {campaign_where}
      """,
      tuple(campaign_params),
    )
    if campaign:
      lr = db.fetch_one(
        "SELECT finished_at, started_at, synced_at FROM group_spam_runs "
        "WHERE campaign_id = ? ORDER BY run_number DESC LIMIT 1",
        (campaign_id,),
      ) or {}
      campaign["last_run_at"] = lr.get("finished_at") or lr.get("started_at") or lr.get("synced_at")
  else:
    campaign = db.fetch_one(
      f"""
      SELECT
        c.campaign_id AS id,
        c.name,
        c.description,
        c.action_type,
        c.created_at,
        COALESCE(lr.finished_at, lr.started_at, lr.synced_at) AS last_run_at
      FROM group_spam_campaigns c
      LEFT JOIN LATERAL (
        SELECT r.finished_at, r.started_at, r.synced_at
        FROM group_spam_runs r
        WHERE r.campaign_id = c.campaign_id
        ORDER BY r.run_number DESC
        LIMIT 1
      ) lr ON TRUE
      WHERE {campaign_where}
      """,
      tuple(campaign_params),
    )
  if not campaign:
    raise HTTPException(404, "Không tìm thấy chiến dịch")
  tasks_where = ["l.campaign_id = ?"]
  task_params: list[Any] = [campaign_id]
  if owner:
    tasks_where.append("l.owner_key = ?")
    task_params.append(owner)
  tasks_query = f"""
    SELECT
      l.log_id AS id,
      l.account_uid,
      l.account_name,
      l.group_key,
      l.group_name,
      l.group_url,
      l.result_url,
      l.status,
      l.result_message,
      l.finished_at,
      l.synced_at
    FROM group_spam_logs l
    WHERE {' AND '.join(tasks_where)}
    ORDER BY l.finished_at DESC
  """
  task_rows = db.fetch_all(tasks_query, tuple(task_params))
  items = []
  campaign_action_type = str(campaign.get("action_type") or "POST").upper()
  for idx, task in enumerate(task_rows, 1):
    raw_result_url = task.get("result_url") or ""
    items.append({
      "stt": idx,
      "id": task["id"],
      "action_type": campaign_action_type,
      "account_uid": task["account_uid"],
      "account_name": task.get("account_name") or "",
      "group_name": task.get("group_name") or task.get("group_key") or "",
      "group_uid": _history_group_uid(task.get("group_key"), task.get("group_url")),
      "group_url": task.get("group_url") or "",
      "result_url": raw_result_url,
      "has_permalink": _is_post_permalink(raw_result_url),
      "status": task.get("status") or "PENDING",
      "result_message": _history_result_message(task.get("status"), task.get("result_message")),
      "created_at": task.get("finished_at") or task.get("synced_at") or "",
    })
  return {
    "campaign": dict(campaign),
    "details": items,
    "count": len(items),
  }
@router.get("/campaigns/{campaign_id}/rerun")
def get_campaign_rerun_config(
  campaign_id: str,
  owner: str | None = Depends(scoped_group_owner),
):
  where = "campaign_id = ?"
  params: list[Any] = [campaign_id]
  if owner:
    where += " AND owner_key = ?"
    params.append(owner)
  campaign = db.fetch_one(
    f"SELECT campaign_id AS id, name, description, action_type, draft_config_json "
    f"FROM group_spam_campaigns WHERE {where}",
    tuple(params),
  )
  if not campaign:
    raise HTTPException(404, "Không tìm thấy chiến dịch để chạy lại")
  run = db.fetch_one(
    "SELECT run_id AS id, config_json, run_number, synced_at AS created_at "
    "FROM group_spam_runs WHERE campaign_id = ? "
    "ORDER BY run_number DESC LIMIT 1",
    (campaign_id,),
  )
  raw_config = run.get("config_json") if run and run.get("config_json") else campaign.get("draft_config_json")
  if not raw_config:
    raise HTTPException(404, "Không tìm thấy cấu hình lượt chạy trước")
  try:
    config = raw_config if isinstance(raw_config, dict) else json.loads(raw_config)
  except Exception as exc:
    raise HTTPException(500, f"Không thể giải mã cấu hình chạy lại: {exc}") from exc
  return {
    "campaign_id": campaign["id"],
    "name": campaign["name"],
    "description": campaign.get("description") or "",
    "action_type": campaign["action_type"],
    "run_number": (run.get("run_number") if run else None) or 0,
    "config": config,
  }
@router.delete("/campaigns/{campaign_id}")
def delete_campaign(
  campaign_id: str,
  owner: str | None = Depends(scoped_group_owner),
):
  where = "campaign_id = ?"
  params: list[Any] = [campaign_id]
  if owner:
    where += " AND owner_key = ?"
    params.append(owner)
  campaign = db.fetch_one(
    f"SELECT campaign_id AS id, name FROM group_spam_campaigns WHERE {where}",
    tuple(params),
  )
  if not campaign:
    raise HTTPException(404, "Không tìm thấy chiến dịch hoặc đã bị xóa")
  delete_where = "campaign_id = ?"
  delete_params: list[Any] = [campaign_id]
  if owner:
    delete_where += " AND owner_key = ?"
    delete_params.append(owner)
  db.execute(
    f"DELETE FROM group_spam_campaigns WHERE {delete_where}",
    tuple(delete_params),
  )
  delete_campaign_media(campaign_id)
  return {
    "success": True,
    "message": f"Đã xóa vĩnh viễn chiến dịch \"{campaign['name']}\"",
    "campaign_id": campaign_id,
  }
@router.get("/history/campaigns")
def get_group_history_campaign_options(owner: str | None = Depends(scoped_group_owner)):
  campaign_filter = "1=1"
  campaign_filter_params: tuple[Any, ...] = ()
  if owner:
    campaign_filter += " AND owner_key = ?"
    campaign_filter_params = (owner,)
  campaigns_list = db.fetch_all(
    f"SELECT campaign_id AS id, name FROM group_spam_campaigns WHERE {campaign_filter} "
    "ORDER BY created_at DESC LIMIT 100",
    campaign_filter_params,
  )
  return {"campaigns": campaigns_list, "count": len(campaigns_list)}
@router.get("/history")
def get_group_history_records(
  include_campaigns: bool = Query(True),
  q: str | None = Query(None, description="Tìm kiếm: chiến dịch, UID, link bài viết"),
  campaign_id: str | None = Query(None, description="Mã chiến dịch"),
  action_type: str = Query("ALL", description="Loại seeding: ALL, POST, COMMENT"),
  status: str = Query("ALL", description="Trạng thái: ALL, SUCCESS, FAILED"),
  from_date: str | None = Query(None, description="Từ ngày (YYYY-MM-DD)"),
  to_date: str | None = Query(None, description="Đến ngày (YYYY-MM-DD)"),
  page: int = Query(1, ge=1, description="Trang hiện tại"),
  page_size: int = Query(10, ge=1, le=100, description="Số bản ghi mỗi trang"),
  owner: str | None = Depends(scoped_group_owner),
):
  if from_date and to_date and from_date.strip() > to_date.strip():
    raise HTTPException(400, "Thời gian 'Từ ngày' không được lớn hơn 'Đến ngày'")
  where_clauses = ["1=1"]
  params: list[Any] = []
  if owner:
    where_clauses.append("l.owner_key = ?")
    params.append(owner)
  if q and q.strip():
    term = f"%{q.strip().lower()}%"
    where_clauses.append(
      "(LOWER(COALESCE(c.name, '')) LIKE ? OR LOWER(l.account_uid) LIKE ? OR LOWER(COALESCE(l.result_url, '')) LIKE ? OR LOWER(COALESCE(l.group_name, '')) LIKE ?)"
    )
    params.extend([term, term, term, term])
  if campaign_id and campaign_id.strip() and campaign_id.strip() != "ALL":
    where_clauses.append("l.campaign_id = ?")
    params.append(campaign_id.strip())
  if action_type and action_type.upper() in {"POST", "COMMENT"}:
    where_clauses.append("l.action_type = ?")
    params.append(action_type.upper())
  if status and status.upper() in {"SUCCESS", "FAILED"}:
    if status.upper() == "SUCCESS":
      where_clauses.append("l.status = 'SUCCESS'")
    else:
      where_clauses.append("l.status IN ('FAILED', 'CANCELLED')")
  _append_local_date_range(where_clauses, params, "l.finished_at", from_date, to_date)
  where_sql = " AND ".join(where_clauses)
  has_q_filter = bool(q and q.strip())
  stats_join = "JOIN group_spam_campaigns c ON c.campaign_id = l.campaign_id" if has_q_filter else ""
  offset = (page - 1) * page_size
  if db.is_sqlite:
    stats_row = db.fetch_one(
      f"""
      SELECT
        COUNT(*) AS total_count,
        COALESCE(SUM(CASE WHEN l.status = 'SUCCESS' THEN 1 ELSE 0 END), 0) AS success_count,
        COALESCE(SUM(CASE WHEN l.status IN ('FAILED', 'CANCELLED') THEN 1 ELSE 0 END), 0) AS failed_count
      FROM group_spam_logs l
      {stats_join}
      WHERE {where_sql}
      """,
      tuple(params),
    ) or {}
    page_rows = db.fetch_all(
      f"""
      SELECT
        l.log_id AS id,
        l.run_id,
        l.campaign_id,
        c.name AS campaign_name,
        l.action_type,
        l.account_uid,
        l.account_name,
        l.group_key,
        l.group_name,
        l.group_url,
        l.content,
        l.status,
        l.result_message,
        l.result_url,
        l.finished_at,
        l.synced_at
      FROM group_spam_logs l
      JOIN group_spam_campaigns c ON c.campaign_id = l.campaign_id
      WHERE {where_sql}
      ORDER BY l.finished_at DESC, l.log_id DESC
      LIMIT ? OFFSET ?
      """,
      tuple(params + [page_size, offset]),
    ) or []
    result = {**stats_row, "records": page_rows}
  else:
    history_query = f"""
      WITH filtered_logs AS MATERIALIZED (
        SELECT l.log_id, l.status, l.finished_at
        FROM group_spam_logs l
        {stats_join}
        WHERE {where_sql}
      ),
      stats AS (
        SELECT
          COUNT(*) AS total_count,
          COALESCE(SUM(CASE WHEN status = 'SUCCESS' THEN 1 ELSE 0 END), 0) AS success_count,
          COALESCE(SUM(CASE WHEN status IN ('FAILED', 'CANCELLED') THEN 1 ELSE 0 END), 0) AS failed_count
        FROM filtered_logs
      ),
      page_rows AS (
        SELECT
          l.log_id AS id,
          l.run_id,
          l.campaign_id,
          c.name AS campaign_name,
          l.action_type,
          l.account_uid,
          l.account_name,
          l.group_key,
          l.group_name,
          l.group_url,
          l.content,
          l.status,
          l.result_message,
          l.result_url,
          l.finished_at,
          l.synced_at
        FROM filtered_logs f
        JOIN group_spam_logs l ON l.log_id = f.log_id
        JOIN group_spam_campaigns c ON c.campaign_id = l.campaign_id
        ORDER BY f.finished_at DESC, f.log_id DESC
        LIMIT ? OFFSET ?
      )
      SELECT
        stats.total_count,
        stats.success_count,
        stats.failed_count,
        COALESCE((SELECT json_agg(to_jsonb(page_rows)) FROM page_rows), '[]'::json) AS records
      FROM stats
    """
    result = db.fetch_one(history_query, tuple(params + [page_size, offset])) or {}
  stats_row = result
  total = int(stats_row.get("total_count") or 0)
  total_pages = max(1, math.ceil(total / page_size))
  success_cnt = int(stats_row.get("success_count") or 0)
  failed_cnt = int(stats_row.get("failed_count") or 0)
  if total > 0:
    success_rate = f"{(success_cnt / total * 100):.1f}%"
    failed_rate = f"{(failed_cnt / total * 100):.1f}%"
  else:
    success_rate = "0%"
    failed_rate = "0%"
  stats = {
    "total": total,
    "success": success_cnt,
    "failed": failed_cnt,
    "success_rate": success_rate,
    "failed_rate": failed_rate,
  }
  campaigns_list = []
  if include_campaigns:
    campaign_filter = "1=1"
    campaign_filter_params: tuple[Any, ...] = ()
    if owner:
      campaign_filter += " AND owner_key = ?"
      campaign_filter_params = (owner,)
    campaigns_list = db.fetch_all(
      f"SELECT campaign_id AS id, name FROM group_spam_campaigns WHERE {campaign_filter} "
      "ORDER BY created_at DESC LIMIT 100",
      campaign_filter_params,
    )
  rows = result.get("records") or []
  if isinstance(rows, str):
    rows = json.loads(rows)
  records = []
  start_index = (page - 1) * page_size + 1
  for i, row in enumerate(rows):
    is_post = row["action_type"] == "POST"
    st = "SUCCESS" if row["status"] == "SUCCESS" else "FAILED"
    if st == "SUCCESS":
      result_desc = "Đã đăng bài" if is_post else "Đã bình luận"
    else:
      result_desc = _history_result_message(row.get("status"), row.get("result_message")) or "Lỗi"
    time_val = row.get("finished_at") or row.get("synced_at") or ""
    records.append({
      "stt": start_index + i,
      "id": row["id"],
      "run_id": row["run_id"],
      "campaign_id": row["campaign_id"],
      "campaign_name": row["campaign_name"],
      "action_type": row["action_type"],
      "account_uid": row["account_uid"],
      "account_name": row.get("account_name") or "",
      "group_name": row.get("group_name") or row.get("group_key") or "",
      "group_uid": _history_group_uid(row.get("group_key"), row.get("group_url")),
      "group_url": row.get("group_url") or "",
      "content": row.get("content") or "",
      "status": st,
      "result": result_desc,
      "result_url": row.get("result_url") or row.get("group_url") or "",
      "has_permalink": _is_post_permalink(row.get("result_url")),
      "time": time_val,
    })
  return {
    "stats": stats,
    "campaigns": campaigns_list,
    "records": records,
    "pagination": {
      "total": total,
      "page": page,
      "page_size": page_size,
      "total_pages": total_pages,
    },
  }
@router.post("/history/{log_id}/open")
def open_history_result(
  log_id: str,
  owner: str | None = Depends(scoped_group_owner),
):
  where = ["l.log_id = ?"]
  params: list[Any] = [log_id]
  if owner:
    where.append("l.owner_key = ?")
    params.append(owner)
  record = db.fetch_one(
    f"""
    SELECT l.account_uid, l.action_type, l.result_url, l.group_url
    FROM group_spam_logs l
    WHERE {' AND '.join(where)}
    """,
    tuple(params),
  )
  if not record:
    raise HTTPException(404, "Không tìm thấy bản ghi tác vụ")
  account_uid = str(record.get("account_uid") or "").strip()
  target_url = str(record.get("result_url") or record.get("group_url") or "").strip()
  if not account_uid:
    raise HTTPException(422, "Bản ghi chưa có mã tài khoản")
  if not re.match(
    r"^https?://(?:(?:www|m|web)\.)?facebook\.com/",
    target_url,
    flags=re.IGNORECASE,
  ):
    raise HTTPException(422, "Bản ghi chưa có liên kết Facebook hợp lệ")
  from modules.module_02_account_manager.services.browser_service import queue_open_browser
  has_permalink = _is_post_permalink(record.get("result_url"))
  action_type = str(record.get("action_type") or "POST").upper()
  if has_permalink and action_type == "COMMENT":
    target_label = "bình luận"
  elif has_permalink:
    target_label = "bài đăng"
  else:
    target_label = "nhóm"
  result = queue_open_browser(account_uid, target_url=target_url)
  return {
    **result,
    "target_url": target_url,
    "message": f"Đang mở {target_label} bằng trình duyệt của tài khoản {account_uid}",
  }