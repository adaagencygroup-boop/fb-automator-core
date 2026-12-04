from __future__ import annotations
import json
import logging
from typing import Any, Dict, List, Optional
from core.database.connection import db
logger = logging.getLogger(__name__)
STALE_HEARTBEAT_SECONDS = 120
UNCATEGORIZED = "category:none"
DDL = [
  """
    CREATE TABLE IF NOT EXISTS profile_scan_sessions (
        id SERIAL PRIMARY KEY,
        owner_key VARCHAR(100) NOT NULL,
        status VARCHAR(20) NOT NULL,
        mode VARCHAR(20) NOT NULL,
        settings TEXT NOT NULL,
        message TEXT,
        created_at TIMESTAMP NOT NULL DEFAULT NOW(),
        finished_at TIMESTAMP,
        heartbeat_at TIMESTAMP NOT NULL DEFAULT NOW()
    )
    """,
  """
    CREATE TABLE IF NOT EXISTS profile_scan_targets (
        id SERIAL PRIMARY KEY,
        session_id INT NOT NULL REFERENCES profile_scan_sessions(id) ON DELETE CASCADE,
        profile_key VARCHAR(100) NOT NULL,
        url TEXT NOT NULL,
        name TEXT,
        avatar_url TEXT,
        source_keys TEXT NOT NULL DEFAULT '[]',
        status VARCHAR(20) NOT NULL DEFAULT 'PENDING',
        attempts INT NOT NULL DEFAULT 0,
        uid VARCHAR(100),
        reason TEXT,
        account_uid VARCHAR(50),
        updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
        UNIQUE (session_id, profile_key)
    )
    """,
  """
    CREATE TABLE IF NOT EXISTS profile_scan_logs (
        id SERIAL PRIMARY KEY,
        session_id INT NOT NULL REFERENCES profile_scan_sessions(id) ON DELETE CASCADE,
        level VARCHAR(10) NOT NULL,
        message TEXT NOT NULL,
        created_at TIMESTAMP NOT NULL DEFAULT NOW()
    )
    """,
  """
    CREATE TABLE IF NOT EXISTS scanned_profiles (
        id SERIAL PRIMARY KEY,
        owner_key VARCHAR(100) NOT NULL,
        uid VARCHAR(100) NOT NULL,
        username VARCHAR(100),
        name TEXT,
        url TEXT,
        avatar_url TEXT,
        friends BIGINT,
        followers BIGINT,
        bio TEXT,
        birthday TEXT,
        hometown TEXT,
        location TEXT,
        education TEXT,
        job_title TEXT,
        job_place TEXT,
        phone TEXT,
        phone_source VARCHAR(10),
        last_session_id INT,
        scanned_at TIMESTAMP NOT NULL DEFAULT NOW(),
        UNIQUE (owner_key, uid)
    )
    """,
  """
    CREATE TABLE IF NOT EXISTS profile_sources (
        owner_key VARCHAR(100) NOT NULL,
        source_key VARCHAR(255) NOT NULL,
        type VARCHAR(10) NOT NULL,
        name TEXT NOT NULL,
        url TEXT,
        scale BIGINT,
        scale_label TEXT,
        updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
        PRIMARY KEY (owner_key, source_key)
    )
    """,
  """
    CREATE TABLE IF NOT EXISTS profile_categories (
        id SERIAL PRIMARY KEY,
        owner_key VARCHAR(100) NOT NULL,
        name TEXT NOT NULL,
        color VARCHAR(20) NOT NULL DEFAULT '#2563EB',
        created_at TIMESTAMP NOT NULL DEFAULT NOW()
    )
    """,
  """
    CREATE TABLE IF NOT EXISTS profile_members (
        owner_key VARCHAR(100) NOT NULL,
        collection_key VARCHAR(255) NOT NULL,
        uid VARCHAR(100) NOT NULL,
        added_at TIMESTAMP NOT NULL DEFAULT NOW(),
        PRIMARY KEY (owner_key, collection_key, uid)
    )
    """,
  "CREATE UNIQUE INDEX IF NOT EXISTS uq_profile_categories_name ON profile_categories (owner_key, LOWER(name))",
  "CREATE UNIQUE INDEX IF NOT EXISTS uq_profile_scan_live ON profile_scan_sessions (owner_key) WHERE status IN ('RUNNING', 'PAUSED')",
  "CREATE INDEX IF NOT EXISTS ix_profile_targets_status ON profile_scan_targets (session_id, status, id)",
  "CREATE INDEX IF NOT EXISTS ix_profile_logs_session ON profile_scan_logs (session_id, id)",
  "CREATE INDEX IF NOT EXISTS ix_profile_members_uid ON profile_members (owner_key, uid)",
]
def init_models() -> None:
  for statement in DDL:
    stmt = statement
    if not db.is_postgres:
      stmt = stmt.replace("source_keys TEXT NOT NULL DEFAULT '[]'", "source_keys TEXT NOT NULL DEFAULT '[]'")
    else:
      stmt = stmt.replace("source_keys TEXT NOT NULL DEFAULT '[]'", "source_keys TEXT[] NOT NULL DEFAULT '{}'")
    db.execute(stmt)
  db.ensure_columns("profile_scan_logs", [("thread", "SMALLINT")])
  suspend_orphans()
def suspend_orphans(owner: Optional[str] = None, exclude: Optional[List[int]] = None) -> None:
  if not db.is_postgres:
    from datetime import datetime, timedelta, timezone
    cutoff = (datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=STALE_HEARTBEAT_SECONDS)).strftime("%Y-%m-%d %H:%M:%S")
    excl = [int(x) for x in (exclude or [])]
    params: List[Any] = [cutoff]
    conds = ["status IN ('RUNNING', 'PAUSED')", "heartbeat_at < ?"]
    if owner is not None:
      conds.append("owner_key = ?")
      params.append(owner)
    if excl:
      placeholders = ", ".join("?" for _ in excl)
      conds.append(f"id NOT IN ({placeholders})")
      params.extend(excl)
    with db.session() as cur:
      cur.execute(
        f"""
        UPDATE profile_scan_sessions
        SET status = 'SUSPENDED', message = 'Phiên bị gián đoạn do ứng dụng đã tắt — bấm Chạy tiếp để quét phần còn lại'
        WHERE {' AND '.join(conds)}
        RETURNING id
        """,
        tuple(params),
      )
      ids = [r["id"] for r in cur.fetchall()]
      if ids:
        ph = ", ".join("?" for _ in ids)
        cur.execute(
          f"UPDATE profile_scan_targets SET status = 'PENDING' WHERE status = 'RUNNING' AND session_id IN ({ph})",
          tuple(ids),
        )
    return
  with db.session() as cur:
    cur.execute(
      """
            UPDATE profile_scan_sessions
            SET status = 'SUSPENDED', message = 'Phiên bị gián đoạn do ứng dụng đã tắt — bấm Chạy tiếp để quét phần còn lại'
            WHERE status IN ('RUNNING', 'PAUSED')
              AND heartbeat_at < NOW() - (%s * INTERVAL '1 second')
              AND (%s::text IS NULL OR owner_key = %s) AND NOT (id = ANY(%s::int[]))
            RETURNING id
            """,
      (STALE_HEARTBEAT_SECONDS, owner, owner, list(exclude or [])),
    )
    ids = [r["id"] for r in cur.fetchall()]
    if ids:
      cur.execute(
        "UPDATE profile_scan_targets SET status = 'PENDING' WHERE status = 'RUNNING' AND session_id = ANY(%s)", (ids,)
      )
def create_session(
  owner: str, mode: str, settings: Dict[str, Any], targets: List[Dict[str, Any]], sources: List[Dict[str, Any]]
) -> int:
  with db.session() as cur:
    cur.execute(
      "INSERT INTO profile_scan_sessions (owner_key, status, mode, settings) VALUES (%s, 'RUNNING', %s, %s) RETURNING id",
      (owner, mode, json.dumps(settings)),
    )
    sid = cur.fetchone()["id"]
    for s in sources:
      cur.execute(
        """
                INSERT INTO profile_sources (owner_key, source_key, type, name, url, scale, scale_label)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (owner_key, source_key) DO UPDATE
                SET name = EXCLUDED.name, url = EXCLUDED.url, scale = EXCLUDED.scale,
                    scale_label = EXCLUDED.scale_label, updated_at = NOW()
                """,
        (owner, s["key"], s["type"], s["name"], s.get("url"), s.get("scale"), s.get("scale_label")),
      )
    if db.is_sqlite:
      cur.executemany(
        """
                INSERT INTO profile_scan_targets (session_id, profile_key, url, name, avatar_url, source_keys)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
        [
          (
            sid,
            e.get("key"),
            e.get("url"),
            e.get("name"),
            e.get("avatar"),
            json.dumps(e.get("source_keys") or [], ensure_ascii=False),
          )
          for e in (targets or [])
        ],
      )
    else:
      cur.execute(
        """
                INSERT INTO profile_scan_targets (session_id, profile_key, url, name, avatar_url, source_keys)
                SELECT %s, e->>'key', e->>'url', e->>'name', e->>'avatar',
                       ARRAY(SELECT jsonb_array_elements_text(e->'source_keys'))
                FROM jsonb_array_elements(%s::jsonb) WITH ORDINALITY AS t(e, n) ORDER BY n
                """,
        (sid, json.dumps(targets)),
      )
  return sid
def get_session(owner: str, session_id: int) -> Optional[Dict[str, Any]]:
  return db.fetch_one("SELECT * FROM profile_scan_sessions WHERE id = %s AND owner_key = %s", (session_id, owner))
def latest_session(owner: str) -> Optional[Dict[str, Any]]:
  return db.fetch_one("SELECT * FROM profile_scan_sessions WHERE owner_key = %s ORDER BY id DESC LIMIT 1", (owner,))
def session_counts(session_id: int) -> Dict[str, int]:
  rows = db.fetch_all("SELECT status, COUNT(*) AS c FROM profile_scan_targets WHERE session_id = %s GROUP BY status", (session_id,))
  by = {r["status"]: int(r["c"]) for r in rows}
  return {
    "total": sum(by.values()), "done": by.get("DONE", 0), "skipped": by.get("SKIPPED", 0),
    "failed": by.get("FAILED", 0), "pending": by.get("PENDING", 0) + by.get("RUNNING", 0),
  }
def set_status(session_id: int, status: str, message: Optional[str] = None, only_from: Optional[tuple] = None) -> bool:
  allowed = list(only_from) if only_from else None
  if db.is_sqlite:
    params: List[Any] = [status, message, status, session_id]
    clause = ""
    if allowed:
      ph = ", ".join("?" for _ in allowed)
      clause = f" AND status IN ({ph})"
      params.extend(allowed)
    row = db.fetch_one(
      f"""
      UPDATE profile_scan_sessions
      SET status = ?, message = ?, heartbeat_at = CURRENT_TIMESTAMP,
        finished_at = CASE WHEN ? IN ('COMPLETED', 'STOPPED', 'FAILED') THEN CURRENT_TIMESTAMP ELSE NULL END
      WHERE id = ?{clause} RETURNING id
      """,
      tuple(params),
    )
    return bool(row)
  row = db.fetch_one(
    """
        UPDATE profile_scan_sessions
        SET status = %s, message = %s, heartbeat_at = NOW(),
            finished_at = CASE WHEN %s IN ('COMPLETED', 'STOPPED', 'FAILED') THEN NOW() ELSE NULL END
        WHERE id = %s AND (%s::text[] IS NULL OR status = ANY(%s::text[])) RETURNING id
        """,
    (status, message, status, session_id, allowed, allowed),
  )
  return bool(row)
def save_settings(session_id: int, settings: Dict[str, Any]) -> None:
  db.execute("UPDATE profile_scan_sessions SET settings = %s WHERE id = %s", (json.dumps(settings), session_id))
def heartbeat(session_id: int) -> None:
  db.execute("UPDATE profile_scan_sessions SET heartbeat_at = NOW() WHERE id = %s", (session_id,))
def log(session_id: int, message: str, level: str = "info", thread: Optional[int] = None) -> None:
  try:
    db.execute(
      "INSERT INTO profile_scan_logs (session_id, level, message, thread) VALUES (%s, %s, %s, %s)",
      (session_id, level, message[:1000], thread),
    )
  except Exception as exc:
    logger.warning(f"[Module 13] ghi log phiên #{session_id}: {exc}")
def get_logs(session_id: int, after: int) -> List[Dict[str, Any]]:
  if db.is_sqlite:
    return db.fetch_all(
      """
            SELECT * FROM (
                SELECT id, level, message, thread,
                       strftime('%H:%M:%S', datetime(created_at, '+7 hours')) AS time
                FROM profile_scan_logs WHERE session_id = ? AND id > ? ORDER BY id DESC LIMIT 500
            ) t ORDER BY id
            """,
      (session_id, after),
    )
  return db.fetch_all(
    """
        SELECT * FROM (
            SELECT id, level, message, thread, TO_CHAR((created_at AT TIME ZONE current_setting('TIMEZONE')) AT TIME ZONE 'Asia/Ho_Chi_Minh', 'HH24:MI:SS') AS time
            FROM profile_scan_logs WHERE session_id = %s AND id > %s ORDER BY id DESC LIMIT 500
        ) t ORDER BY id
        """,
    (session_id, after),
  )
def claim_target(session_id: int, account_uid: str) -> Optional[Dict[str, Any]]:
  if db.is_sqlite:
    row = db.fetch_one(
      """
            UPDATE profile_scan_targets SET status = 'RUNNING', account_uid = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = (
                SELECT id FROM profile_scan_targets WHERE session_id = ? AND status = 'PENDING'
                ORDER BY id LIMIT 1
            )
            RETURNING *
            """,
      (account_uid, session_id),
    )
    if row and isinstance(row.get("source_keys"), str):
      try:
        row["source_keys"] = json.loads(row["source_keys"])
      except Exception:
        row["source_keys"] = []
    return row
  return db.fetch_one(
    """
        UPDATE profile_scan_targets SET status = 'RUNNING', account_uid = %s, updated_at = NOW()
        WHERE id = (
            SELECT id FROM profile_scan_targets WHERE session_id = %s AND status = 'PENDING'
            ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED
        )
        RETURNING *
        """,
    (account_uid, session_id),
  )
def finish_target(
  target_id: int, status: str, uid: Optional[str] = None, reason: Optional[str] = None, count_attempt: bool = True
) -> None:
  db.execute(
    "UPDATE profile_scan_targets SET status = %s, uid = %s, reason = %s, attempts = attempts + %s, updated_at = NOW() WHERE id = %s",
    (status, uid, reason, 1 if count_attempt else 0, target_id),
  )
def done_in_session(session_id: int, uid: str, except_target: int) -> bool:
  return bool(db.fetch_one(
    "SELECT 1 FROM profile_scan_targets WHERE session_id = %s AND uid = %s AND status = 'DONE' AND id <> %s LIMIT 1",
    (session_id, uid, except_target),
  ))
def requeue_running(session_id: int) -> None:
  db.execute("UPDATE profile_scan_targets SET status = 'PENDING' WHERE session_id = %s AND status = 'RUNNING'", (session_id,))
def pending_count(session_id: int) -> int:
  return session_counts(session_id)["pending"]
_TZ = "AT TIME ZONE current_setting('TIMEZONE')"
def list_sessions(
  owner: str, page: int, page_size: int, keyword: str = "", mode: str = "", statuses: Optional[List[str]] = None,
  date_from: Any = None, date_to: Any = None,
) -> Dict[str, Any]:
  if db.is_sqlite:
    where = ["s.owner_key = ?"]
    params: List[Any] = [owner]
    if mode:
      where.append("s.mode = ?")
      params.append(mode)
    if statuses:
      ph = ", ".join("?" for _ in statuses)
      where.append(f"s.status IN ({ph})")
      params.extend(statuses)
    if date_from:
      df_str = date_from.strftime("%Y-%m-%d %H:%M:%S") if hasattr(date_from, "strftime") else str(date_from)
      where.append("s.created_at >= ?")
      params.append(df_str)
    if date_to:
      dt_str = date_to.strftime("%Y-%m-%d %H:%M:%S") if hasattr(date_to, "strftime") else str(date_to)
      where.append("s.created_at < ?")
      params.append(dt_str)
    if keyword:
      like = f"%{keyword}%"
      where.append(
        """(CAST(s.id AS TEXT) = ? OR COALESCE(s.message, '') LIKE ? OR COALESCE(json_extract(s.settings, '$.account_uids'), '') LIKE ?
                    OR EXISTS (
                        SELECT 1 FROM profile_scan_targets t
                        JOIN json_each(CASE WHEN json_valid(t.source_keys) THEN t.source_keys ELSE '[]' END) AS k
                        JOIN profile_sources ps ON ps.owner_key = s.owner_key AND ps.source_key = k.value
                        WHERE t.session_id = s.id AND ps.name LIKE ?
                    ))"""
      )
      params += [keyword.lstrip("#"), like, like, like]
    cond = " AND ".join(where)
    total = db.fetch_one(f"SELECT COUNT(*) AS c FROM profile_scan_sessions s WHERE {cond}", tuple(params))["c"]
    rows = db.fetch_all(
      f"""
      SELECT s.id, s.status, s.mode, s.message, s.settings,
          s.created_at AS started_at, s.finished_at,
          CAST((strftime('%s',
            CASE WHEN s.finished_at IS NOT NULL THEN s.finished_at
              WHEN s.status IN ('RUNNING', 'PAUSED') THEN CURRENT_TIMESTAMP ELSE s.heartbeat_at END
          ) - strftime('%s', s.created_at)) AS INTEGER) AS duration_seconds
      FROM profile_scan_sessions s
      WHERE {cond}
      ORDER BY s.id DESC LIMIT ? OFFSET ?
      """,
      tuple(params + [page_size, (page - 1) * page_size]),
    )
    sids = [r["id"] for r in rows]
    counts_map: Dict[int, Dict[str, int]] = {}
    sources_map: Dict[int, Dict[str, Any]] = {}
    if sids:
      ph = ", ".join("?" for _ in sids)
      for cr in db.fetch_all(
        f"""
        SELECT session_id,
            COUNT(*) AS total,
            SUM(CASE WHEN status = 'DONE' THEN 1 ELSE 0 END) AS done,
            SUM(CASE WHEN status = 'SKIPPED' THEN 1 ELSE 0 END) AS skipped,
            SUM(CASE WHEN status = 'FAILED' THEN 1 ELSE 0 END) AS failed,
            SUM(CASE WHEN status IN ('PENDING', 'RUNNING') THEN 1 ELSE 0 END) AS pending
        FROM profile_scan_targets WHERE session_id IN ({ph}) GROUP BY session_id
        """,
        tuple(sids),
      ):
        counts_map[int(cr["session_id"])] = {
          "total": int(cr["total"] or 0),
          "done": int(cr["done"] or 0),
          "skipped": int(cr["skipped"] or 0),
          "failed": int(cr["failed"] or 0),
          "pending": int(cr["pending"] or 0),
        }
      src_rows = db.fetch_all(
        f"""
        SELECT t.session_id, ps.source_key, ps.name, ps.type, MIN(t.id) AS first
        FROM profile_scan_targets t
        JOIN json_each(CASE WHEN json_valid(t.source_keys) THEN t.source_keys ELSE '[]' END) AS k
        JOIN profile_sources ps ON ps.owner_key = ? AND ps.source_key = k.value
        WHERE t.session_id IN ({ph})
        GROUP BY t.session_id, ps.source_key, ps.name, ps.type
        ORDER BY first ASC
        """,
        (owner, *sids),
      )
      for sr in src_rows:
        entry = sources_map.setdefault(
          int(sr["session_id"]),
          {"source_count": 0, "source_name": sr["name"], "source_type": sr["type"]},
        )
        entry["source_count"] += 1
    for r in rows:
      c = counts_map.get(r["id"], {"total": 0, "done": 0, "skipped": 0, "failed": 0, "pending": 0})
      sinfo = sources_map.get(r["id"], {"source_count": 0, "source_name": None, "source_type": None})
      r.update(c)
      r.update(sinfo)
      try:
        settings = json.loads(r.pop("settings") or "{}")
      except ValueError:
        settings = {}
      r["account_uids"] = settings.get("account_uids") or []
      r["workers"] = settings.get("workers")
      r["delay_min"] = settings.get("delay_min")
      r["delay_max"] = settings.get("delay_max")
      r["min_friends"] = settings.get("min_friends") or 0
    return {"items": rows, "total": total}
  where = ["s.owner_key = %s"]
  params = [owner]
  if mode:
    where.append("s.mode = %s")
    params.append(mode)
  if statuses:
    where.append("s.status = ANY(%s)")
    params.append(statuses)
  if date_from:
    where.append(f"(s.created_at {_TZ}) >= %s")
    params.append(date_from)
  if date_to:
    where.append(f"(s.created_at {_TZ}) < %s")
    params.append(date_to)
  if keyword:
    like = f"%{keyword}%"
    where.append(
      """(s.id::text = %s OR s.message ILIKE %s OR (s.settings::jsonb -> 'account_uids')::text ILIKE %s
                OR EXISTS (SELECT 1 FROM profile_scan_targets t CROSS JOIN LATERAL unnest(t.source_keys) AS k(key)
                           JOIN profile_sources ps ON ps.owner_key = s.owner_key AND ps.source_key = k.key
                           WHERE t.session_id = s.id AND ps.name ILIKE %s))"""
    )
    params += [keyword.lstrip("#"), like, like, like]
  cond = " AND ".join(where)
  total = db.fetch_one(f"SELECT COUNT(*)::int AS c FROM profile_scan_sessions s WHERE {cond}", tuple(params))["c"]
  rows = db.fetch_all(
    f"""
    SELECT s.id, s.status, s.mode, s.message, s.settings,
        (s.created_at {_TZ}) AS started_at, (s.finished_at {_TZ}) AS finished_at,
        EXTRACT(EPOCH FROM (
          CASE WHEN s.finished_at IS NOT NULL THEN s.finished_at
            WHEN s.status IN ('RUNNING', 'PAUSED') THEN NOW()::timestamp ELSE s.heartbeat_at END
        ) - s.created_at)::int AS duration_seconds,
        c.total, c.done, c.skipped, c.failed, c.pending,
        COALESCE(src.source_count, 0) AS source_count, src.source_name, src.source_type
    FROM profile_scan_sessions s
    LEFT JOIN LATERAL (
      SELECT COUNT(*)::int AS total,
          COUNT(*) FILTER (WHERE status = 'DONE')::int AS done,
          COUNT(*) FILTER (WHERE status = 'SKIPPED')::int AS skipped,
          COUNT(*) FILTER (WHERE status = 'FAILED')::int AS failed,
          COUNT(*) FILTER (WHERE status IN ('PENDING', 'RUNNING'))::int AS pending
      FROM profile_scan_targets WHERE session_id = s.id
    ) c ON TRUE
    LEFT JOIN LATERAL (
      SELECT COUNT(*)::int AS source_count,
          (ARRAY_AGG(x.name ORDER BY x.first))[1] AS source_name,
          (ARRAY_AGG(x.type ORDER BY x.first))[1] AS source_type
      FROM (
        SELECT ps.name, ps.type, MIN(t.id) AS first
        FROM profile_scan_targets t CROSS JOIN LATERAL unnest(t.source_keys) AS k(key)
        JOIN profile_sources ps ON ps.owner_key = s.owner_key AND ps.source_key = k.key
        WHERE t.session_id = s.id
        GROUP BY ps.source_key, ps.name, ps.type
      ) x
    ) src ON TRUE
    WHERE {cond}
    ORDER BY s.id DESC LIMIT %s OFFSET %s
    """,
    tuple(params + [page_size, (page - 1) * page_size]),
  )
  for r in rows:
    try:
      settings = json.loads(r.pop("settings") or "{}")
    except ValueError:
      settings = {}
    r["account_uids"] = settings.get("account_uids") or []
    r["workers"] = settings.get("workers")
    r["delay_min"] = settings.get("delay_min")
    r["delay_max"] = settings.get("delay_max")
    r["min_friends"] = settings.get("min_friends") or 0
  return {"items": rows, "total": total}
def session_targets(session_id: int, status: str, page: int, page_size: int) -> Dict[str, Any]:
  statuses = {"DONE": ["DONE"], "SKIPPED": ["SKIPPED"], "FAILED": ["FAILED"], "PENDING": ["PENDING", "RUNNING"]}.get(status)
  if db.is_sqlite:
    if statuses:
      ph = ", ".join("?" for _ in statuses)
      cond = f"t.session_id = ? AND t.status IN ({ph})"
      base: List[Any] = [session_id, *statuses]
    else:
      cond = "t.session_id = ?"
      base = [session_id]
  else:
    cond = "t.session_id = %s" + (" AND t.status = ANY(%s)" if statuses else "")
    base = [session_id] + ([statuses] if statuses else [])
  total = db.fetch_one(f"SELECT COUNT(*)::int AS c FROM profile_scan_targets t WHERE {cond}", tuple(base))["c"]
  items = db.fetch_all(
    f"""
    SELECT t.id, t.url, t.status, t.uid, t.reason, t.account_uid, t.attempts,
        COALESCE(p.name, t.name) AS name, COALESCE(p.avatar_url, t.avatar_url) AS avatar, p.friends, p.followers, p.phone
    FROM profile_scan_targets t
    JOIN profile_scan_sessions s ON s.id = t.session_id
    LEFT JOIN scanned_profiles p ON p.owner_key = s.owner_key AND p.uid = t.uid
    WHERE {cond}
    ORDER BY t.id LIMIT %s OFFSET %s
    """,
    tuple(base + [page_size, (page - 1) * page_size]),
  )
  return {"items": items, "total": total}
FIELDS = (
  "username", "name", "url", "avatar_url", "friends", "followers", "bio", "birthday", "hometown", "location",
  "education", "job_title", "job_place", "phone", "phone_source",
)
_SELECT_PG = """
    p.uid, p.name, p.url, p.avatar_url AS avatar, p.friends, p.followers, p.bio, p.birthday, p.hometown, p.location,
    p.education, p.job_title, p.job_place, p.phone, p.phone_source, TO_CHAR((p.scanned_at AT TIME ZONE current_setting('TIMEZONE')) AT TIME ZONE 'Asia/Ho_Chi_Minh', 'DD/MM/YYYY HH24:MI') AS scanned_at
"""
_SELECT_SQLITE = """
    p.uid, p.name, p.url, p.avatar_url AS avatar, p.friends, p.followers, p.bio, p.birthday, p.hometown, p.location,
    p.education, p.job_title, p.job_place, p.phone, p.phone_source, strftime('%d/%m/%Y %H:%M', datetime(p.scanned_at, '+7 hours')) AS scanned_at
"""
def _profile_select() -> str:
  return _SELECT_SQLITE if db.is_sqlite else _SELECT_PG
def find_profile(owner: str, profile_key: str) -> Optional[Dict[str, Any]]:
  kind, value = profile_key.split(":", 1)
  if kind == "id":
    return db.fetch_one("SELECT * FROM scanned_profiles WHERE owner_key = %s AND uid = %s", (owner, value))
  return db.fetch_one("SELECT * FROM scanned_profiles WHERE owner_key = %s AND username = %s LIMIT 1", (owner, value))
_SOURCE_TABLES = {
  "group": ("scanned_group_members", "owner_username", "group_id", "member_uid", "member_name", "t.scanned_at DESC, t.id DESC", ""),
  "page": ("scanned_page_followers", "owner_key", "page_key", "follower_key", "follower_name", "t.id DESC", ""),
  "post_like": ("pe_users", "owner_username", "post_key", "uid", "name", "t.id", " AND t.has_like AND NOT t.is_page"),
  "post_comment": ("pe_users", "owner_username", "post_key", "uid", "name", "t.id", " AND t.has_comment AND NOT t.is_page"),
  "post": ("pe_users", "owner_username", "post_key", "uid", "name", "t.id", " AND (t.has_like OR t.has_comment) AND NOT t.is_page"),
}
def _table_exists(name: str) -> bool:
  if db.is_sqlite:
    row = db.fetch_one("SELECT 1 AS ok FROM sqlite_master WHERE type = 'table' AND name = ?", (name,))
    return bool(row and row["ok"])
  row = db.fetch_one("SELECT to_regclass(%s) IS NOT NULL AS ok", (f"public.{name}",))
  return bool(row and row["ok"])
def source_posts(owner: str, search: str, limit: int = 500) -> List[Dict[str, Any]]:
  if not (_table_exists("pe_posts") and _table_exists("pe_users")):
    return []
  where = "p.owner_username = %s AND p.scanned_at IS NOT NULL"
  params: List[Any] = [owner]
  if search:
    where += " AND (p.content ILIKE %s OR p.post_key ILIKE %s OR p.fb_post_id ILIKE %s OR p.source_name ILIKE %s OR p.author_name ILIKE %s)"
    params += [f"%{search}%"] * 5
  return db.fetch_all(
    f"""
    SELECT p.post_key AS id, p.post_url AS url, p.fb_post_id, p.content, p.source_type, p.source_name, p.author_name,
      p.scanned_at, COALESCE(u.likes, 0) AS likes, COALESCE(u.comments, 0) AS comments
    FROM pe_posts p
    LEFT JOIN (
      SELECT post_key, COUNT(*) FILTER (WHERE has_like) AS likes, COUNT(*) FILTER (WHERE has_comment) AS comments
      FROM pe_users WHERE owner_username = %s AND NOT is_page GROUP BY post_key
    ) u ON u.post_key = p.post_key
    WHERE {where} ORDER BY p.scanned_at DESC LIMIT %s
    """,
    (owner, *params, limit),
  )
def source_stats(owner: str, type_: str) -> Dict[str, Dict[str, int]]:
  table, owner_col, source_col, uid_col, _name, _order, extra = _SOURCE_TABLES[type_]
  if table == "pe_users" and not _table_exists(table):
    return {}
  rows = db.fetch_all(
    f"""
    WITH done AS (
      SELECT uid AS k FROM scanned_profiles WHERE owner_key = %s
      UNION SELECT LOWER(username) FROM scanned_profiles WHERE owner_key = %s AND username IS NOT NULL
    )
    SELECT t.{source_col} AS id, COUNT(*)::int AS total,
      COUNT(*) FILTER (WHERE LOWER(REGEXP_REPLACE(t.{uid_col}, '^(id|user):', '')) IN (SELECT k FROM done))::int AS scanned
    FROM {table} t WHERE t.{owner_col} = %s{extra} GROUP BY t.{source_col}
    """,
    (owner, owner, owner),
  )
  return {str(r["id"]): {"total": r["total"], "scanned": r["scanned"]} for r in rows}
def source_people(owner: str, type_: str, source_id: str, search: str, limit: int, offset: int) -> Dict[str, Any]:
  table, owner_col, source_col, uid_col, name_col, order, extra = _SOURCE_TABLES[type_]
  if table == "pe_users" and not _table_exists(table):
    return {"items": [], "total": 0}
  where = f"t.{owner_col} = %s AND t.{source_col} = %s{extra}"
  params: List[Any] = [owner, source_id]
  if search:
    where += f" AND (t.{name_col} ILIKE %s OR t.{uid_col} ILIKE %s OR t.profile_url ILIKE %s)"
    params += [f"%{search}%"] * 3
  total = db.fetch_one(f"SELECT COUNT(*) AS c FROM {table} t WHERE {where}", tuple(params))["c"]
  items = db.fetch_all(
    f"""
    SELECT t.{uid_col} AS uid, t.{name_col} AS name, t.profile_url AS url, t.avatar_url AS avatar,
      LOWER(REGEXP_REPLACE(t.{uid_col}, '^(id|user):', '')) IN (
        SELECT uid FROM scanned_profiles WHERE owner_key = %s
        UNION ALL
        SELECT username FROM scanned_profiles WHERE owner_key = %s AND username IS NOT NULL
      ) AS scanned
    FROM {table} t WHERE {where} ORDER BY scanned, {order} LIMIT %s OFFSET %s
    """,
    (owner, owner, *params, limit, offset),
  )
  return {"items": items, "total": total}
def _add_members(cur, owner: str, keys: List[str], uid: str) -> None:
  for key in keys:
    cur.execute(
      "INSERT INTO profile_members (owner_key, collection_key, uid) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
      (owner, key, uid),
    )
def _link(cur, owner: str, uid: str, source_keys: List[str]) -> None:
  if source_keys:
    _add_members(cur, owner, source_keys, uid)
    return
  cur.execute(
    "SELECT 1 FROM profile_members WHERE owner_key = %s AND uid = %s AND collection_key LIKE 'category:%%' LIMIT 1", (owner, uid)
  )
  if not cur.fetchone():
    _add_members(cur, owner, [UNCATEGORIZED], uid)
def link_profile(owner: str, uid: str, source_keys: List[str]) -> None:
  with db.session() as cur:
    _link(cur, owner, uid, source_keys)
def save_profile(owner: str, uid: str, data: Dict[str, Any], session_id: int, source_keys: List[str]) -> None:
  values = [data.get(f) if data.get(f) != "" else None for f in FIELDS]
  sets = ", ".join(f"{f} = COALESCE(EXCLUDED.{f}, scanned_profiles.{f})" for f in FIELDS)
  with db.session() as cur:
    cur.execute(
      f"""
      INSERT INTO scanned_profiles (owner_key, uid, {', '.join(FIELDS)}, last_session_id, scanned_at)
      VALUES (%s, %s, {', '.join(['%s'] * len(FIELDS))}, %s, NOW())
      ON CONFLICT (owner_key, uid) DO UPDATE SET {sets}, last_session_id = EXCLUDED.last_session_id, scanned_at = NOW()
      """,
      (owner, uid, *values, session_id),
    )
    if uid.isdigit() and data.get("username"):
      old = f"user:{data['username']}"
      cur.execute(
        """
                INSERT INTO profile_members (owner_key, collection_key, uid)
                SELECT owner_key, collection_key, %s FROM profile_members WHERE owner_key = %s AND uid = %s
                ON CONFLICT DO NOTHING
                """,
        (uid, owner, old),
      )
      cur.execute("DELETE FROM profile_members WHERE owner_key = %s AND uid = %s", (owner, old))
      cur.execute("DELETE FROM scanned_profiles WHERE owner_key = %s AND uid = %s", (owner, old))
    _link(cur, owner, uid, source_keys)
def session_results(owner: str, session_id: int) -> List[Dict[str, Any]]:
  sel = _profile_select()
  if db.is_sqlite:
    return db.fetch_all(
      f"""
      SELECT {sel}, COALESCE(k.value, '') AS "sourceKey"
      FROM profile_scan_targets t
      JOIN scanned_profiles p ON p.owner_key = ? AND p.uid = t.uid
      LEFT JOIN json_each(CASE WHEN json_valid(t.source_keys) THEN t.source_keys ELSE '[]' END) AS k ON 1=1
      WHERE t.session_id = ? AND t.status = 'DONE'
      ORDER BY t.id
      """,
      (owner, session_id),
    )
  return db.fetch_all(
    f"""
    SELECT {sel}, COALESCE(k.key, '') AS "sourceKey"
    FROM profile_scan_targets t
    JOIN scanned_profiles p ON p.owner_key = %s AND p.uid = t.uid
    LEFT JOIN LATERAL unnest(t.source_keys) AS k(key) ON TRUE
    WHERE t.session_id = %s AND t.status = 'DONE'
    ORDER BY t.id
    """,
    (owner, session_id),
  )
def session_sources(owner: str, session_id: int) -> List[Dict[str, Any]]:
  if db.is_sqlite:
    return db.fetch_all(
      """
            SELECT s.source_key AS key, s.type, s.name, s.url, s.scale, s.scale_label, COUNT(*) AS target_count
            FROM profile_scan_targets t
            JOIN json_each(CASE WHEN json_valid(t.source_keys) THEN t.source_keys ELSE '[]' END) AS k
            JOIN profile_sources s ON s.owner_key = ? AND s.source_key = k.value
            WHERE t.session_id = ?
            GROUP BY s.source_key, s.type, s.name, s.url, s.scale, s.scale_label ORDER BY MIN(t.id)
            """,
      (owner, session_id),
    )
  return db.fetch_all(
    """
        SELECT s.source_key AS key, s.type, s.name, s.url, s.scale, s.scale_label, COUNT(*)::int AS target_count
        FROM profile_scan_targets t CROSS JOIN LATERAL unnest(t.source_keys) AS k(key)
        JOIN profile_sources s ON s.owner_key = %s AND s.source_key = k.key
        WHERE t.session_id = %s
        GROUP BY s.source_key, s.type, s.name, s.url, s.scale, s.scale_label ORDER BY MIN(t.id)
        """,
    (owner, session_id),
  )
def post_source_stats(owner: str, post_keys: List[str]) -> Dict[str, Dict[str, int]]:
  if not post_keys or not (_table_exists("pe_posts") and _table_exists("pe_users")):
    return {}
  if db.is_sqlite:
    ph = ", ".join("?" for _ in post_keys)
    rows = db.fetch_all(
      f"""
      WITH done AS (
        SELECT uid AS k FROM scanned_profiles WHERE owner_key = ?
        UNION SELECT LOWER(username) FROM scanned_profiles WHERE owner_key = ? AND username IS NOT NULL
      ),
      u AS (
        SELECT post_key, has_like, has_comment,
            LOWER(REGEXP_REPLACE(uid, '^(id|user):', '')) IN (SELECT k FROM done) AS scanned
        FROM pe_users WHERE owner_username = ? AND post_key IN ({ph}) AND NOT is_page
      )
      SELECT p.post_key,
          MAX(COALESCE(p.fb_like_count, 0), COALESCE(p.like_count, 0)) AS likes,
          MAX(COALESCE(p.fb_comment_count, 0), COALESCE(p.comment_count, 0)) AS comments,
          MAX(COALESCE(p.fb_share_count, 0), COALESCE(p.share_count, 0)) AS shares,
          (SELECT COUNT(*) FROM u WHERE u.post_key = p.post_key AND u.has_like) AS like_people,
          (SELECT COUNT(*) FROM u WHERE u.post_key = p.post_key AND u.has_comment) AS comment_people,
          (SELECT COUNT(*) FROM u WHERE u.post_key = p.post_key AND u.has_like AND u.scanned) AS scanned_likes,
          (SELECT COUNT(*) FROM u WHERE u.post_key = p.post_key AND u.has_comment AND u.scanned) AS scanned_comments
      FROM pe_posts p WHERE p.owner_username = ? AND p.post_key IN ({ph})
      """,
      (owner, owner, owner, *post_keys, owner, *post_keys),
    )
    return {r.pop("post_key"): r for r in rows}
  rows = db.fetch_all(
    """
        WITH done AS (
            SELECT uid AS k FROM scanned_profiles WHERE owner_key = %s
            UNION SELECT LOWER(username) FROM scanned_profiles WHERE owner_key = %s AND username IS NOT NULL
        ),
        u AS (
            SELECT post_key, has_like, has_comment,
                   LOWER(REGEXP_REPLACE(uid, '^(id|user):', '')) IN (SELECT k FROM done) AS scanned
            FROM pe_users WHERE owner_username = %s AND post_key = ANY(%s) AND NOT is_page
        )
        SELECT p.post_key,
               GREATEST(COALESCE(p.fb_like_count, 0), COALESCE(p.like_count, 0))::int AS likes,
               GREATEST(COALESCE(p.fb_comment_count, 0), COALESCE(p.comment_count, 0))::int AS comments,
               GREATEST(COALESCE(p.fb_share_count, 0), COALESCE(p.share_count, 0))::int AS shares,
               (SELECT COUNT(*) FROM u WHERE u.post_key = p.post_key AND u.has_like)::int AS like_people,
               (SELECT COUNT(*) FROM u WHERE u.post_key = p.post_key AND u.has_comment)::int AS comment_people,
               (SELECT COUNT(*) FROM u WHERE u.post_key = p.post_key AND u.has_like AND u.scanned)::int AS scanned_likes,
               (SELECT COUNT(*) FROM u WHERE u.post_key = p.post_key AND u.has_comment AND u.scanned)::int AS scanned_comments
        FROM pe_posts p WHERE p.owner_username = %s AND p.post_key = ANY(%s)
        """,
    (owner, owner, owner, post_keys, owner, post_keys),
  )
  return {r.pop("post_key"): r for r in rows}
def collections(owner: str) -> List[Dict[str, Any]]:
  counts = {
    r["collection_key"]: int(r["c"])
    for r in db.fetch_all("SELECT collection_key, COUNT(*) AS c FROM profile_members WHERE owner_key = %s GROUP BY 1", (owner,))
  }
  if db.is_sqlite:
    targets = {
      r["key"]: int(r["c"])
      for r in db.fetch_all(
        """
                SELECT k.value AS key, COUNT(DISTINCT t.profile_key) AS c
                FROM profile_scan_targets t
                JOIN profile_scan_sessions s ON s.id = t.session_id AND s.owner_key = ?
                JOIN json_each(CASE WHEN json_valid(t.source_keys) THEN t.source_keys ELSE '[]' END) AS k
                GROUP BY k.value
                """,
        (owner,),
      )
    }
  else:
    targets = {
      r["key"]: int(r["c"])
      for r in db.fetch_all(
        """
                SELECT k.key, COUNT(DISTINCT t.profile_key) AS c
                FROM profile_scan_targets t
                JOIN profile_scan_sessions s ON s.id = t.session_id AND s.owner_key = %s
                CROSS JOIN LATERAL unnest(t.source_keys) AS k(key) GROUP BY k.key
                """,
        (owner,),
      )
    }
  out = []
  sources = db.fetch_all("SELECT * FROM profile_sources WHERE owner_key = %s ORDER BY updated_at DESC", (owner,))
  try:
    posts = post_source_stats(owner, [s["source_key"][len("post:"):] for s in sources if s["type"] == "post"])
  except Exception as exc:
    logger.warning(f"[Module 13] số liệu bài viết nguồn: {exc}")
    posts = {}
  for s in sources:
    n = counts.get(s["source_key"], 0)
    if n:
      item = {
        "key": s["source_key"], "type": s["type"], "name": s["name"], "url": s["url"], "scale": s["scale"],
        "profile_count": n, "target_count": max(n, targets.get(s["source_key"], 0)),
      }
      if s["type"] == "post":
        item.update(posts.get(s["source_key"][len("post:"):]) or {})
      out.append(item)
  for c in categories(owner):
    out.append({
      "key": f"category:{c['id']}", "type": "category", "name": c["name"], "color": c["color"], "profile_count": c["profile_count"],
    })
  out.append({"key": UNCATEGORIZED, "type": "category", "name": "Chưa có danh mục", "profile_count": counts.get(UNCATEGORIZED, 0)})
  return out
def collection_profiles(owner: str, key: str) -> List[Dict[str, Any]]:
  return db.fetch_all(
    f"""
    SELECT {_profile_select()}, m.collection_key AS "sourceKey"
    FROM profile_members m JOIN scanned_profiles p ON p.owner_key = m.owner_key AND p.uid = m.uid
    WHERE m.owner_key = %s AND m.collection_key = %s ORDER BY p.scanned_at DESC, p.id DESC
    """,
    (owner, key),
  )
def categories(owner: str) -> List[Dict[str, Any]]:
  return db.fetch_all(
    """
        SELECT c.id, c.name, c.color, COUNT(m.uid)::int AS profile_count
        FROM profile_categories c
        LEFT JOIN profile_members m ON m.owner_key = c.owner_key AND m.collection_key = 'category:' || c.id
        WHERE c.owner_key = %s GROUP BY c.id, c.name, c.color ORDER BY c.id
        """,
    (owner,),
  )
def category_memberships(owner: str, uids: List[str]) -> List[Dict[str, Any]]:
  if not uids:
    return []
  if db.is_sqlite:
    ph = ", ".join("?" for _ in uids)
    rows = db.fetch_all(
      f"""
      SELECT c.id, c.name, c.color, m.uid
      FROM profile_members m
      JOIN profile_categories c ON c.owner_key = m.owner_key AND m.collection_key = 'category:' || c.id
      WHERE m.owner_key = ? AND m.uid IN ({ph})
      ORDER BY c.id, m.uid
      """,
      (owner, *uids),
    )
    grouped: Dict[int, Dict[str, Any]] = {}
    for r in rows:
      cid = int(r["id"])
      entry = grouped.setdefault(cid, {"id": cid, "name": r["name"], "color": r["color"], "uids": []})
      entry["uids"].append(r["uid"])
    return list(grouped.values())
  return db.fetch_all(
    """
        SELECT c.id, c.name, c.color, ARRAY_AGG(m.uid ORDER BY m.uid) AS uids
        FROM profile_members m
        JOIN profile_categories c ON c.owner_key = m.owner_key AND m.collection_key = 'category:' || c.id
        WHERE m.owner_key = %s AND m.uid = ANY(%s)
        GROUP BY c.id, c.name, c.color ORDER BY c.id
        """,
    (owner, uids),
  )
def remove_from_categories(owner: str, uids: List[str], keep: List[str]) -> int:
  if not uids:
    return 0
  if db.is_sqlite:
    ph_u = ", ".join("?" for _ in uids)
    params: List[Any] = [owner, *uids]
    keep_clause = ""
    if keep:
      ph_k = ", ".join("?" for _ in keep)
      keep_clause = f" AND collection_key NOT IN ({ph_k})"
      params.extend(keep)
    with db.session() as cur:
      cur.execute(
        f"""
        DELETE FROM profile_members
        WHERE owner_key = ? AND uid IN ({ph_u}) AND collection_key LIKE 'category:%%'{keep_clause}
        RETURNING uid
        """,
        tuple(params),
      )
      return len(cur.fetchall())
  with db.session() as cur:
    cur.execute(
      """
            DELETE FROM profile_members
            WHERE owner_key = %s AND uid = ANY(%s) AND collection_key LIKE 'category:%%' AND NOT (collection_key = ANY(%s))
            RETURNING uid
            """,
      (owner, uids, keep),
    )
    return len(cur.fetchall())
def category_exists(owner: str, key: str) -> bool:
  if key == UNCATEGORIZED:
    return True
  cid = key[len("category:"):] if key.startswith("category:") else ""
  if not (cid.isascii() and cid.isdigit() and len(cid) < 10):
    return False
  return bool(db.fetch_one("SELECT 1 AS x FROM profile_categories WHERE owner_key = %s AND id = %s", (owner, int(cid))))
def create_category(owner: str, name: str, color: str) -> int:
  return db.fetch_one("INSERT INTO profile_categories (owner_key, name, color) VALUES (%s, %s, %s) RETURNING id", (owner, name, color))["id"]
def update_category(owner: str, category_id: int, name: str, color: str) -> bool:
  return bool(db.fetch_one(
    "UPDATE profile_categories SET name = %s, color = %s WHERE owner_key = %s AND id = %s RETURNING id", (name, color, owner, category_id)
  ))
def delete_category(owner: str, category_id: int) -> bool:
  key = f"category:{category_id}"
  with db.session() as cur:
    cur.execute("DELETE FROM profile_categories WHERE owner_key = %s AND id = %s RETURNING id", (owner, category_id))
    if not cur.fetchone():
      return False
    cur.execute(
      """
            INSERT INTO profile_members (owner_key, collection_key, uid)
            SELECT m.owner_key, %s, m.uid FROM profile_members m
            WHERE m.owner_key = %s AND m.collection_key = %s AND NOT EXISTS (
                SELECT 1 FROM profile_members o WHERE o.owner_key = m.owner_key AND o.uid = m.uid
                  AND o.collection_key LIKE 'category:%%' AND o.collection_key <> m.collection_key)
            ON CONFLICT DO NOTHING
            """,
      (UNCATEGORIZED, owner, key),
    )
    cur.execute("DELETE FROM profile_members WHERE owner_key = %s AND collection_key = %s", (owner, key))
  return True
def add_to_category(owner: str, category_id: int, uids: List[str]) -> int:
  if not uids:
    return 0
  if db.is_sqlite:
    ph = ", ".join("?" for _ in uids)
    with db.session() as cur:
      cur.execute(
        f"""
        INSERT INTO profile_members (owner_key, collection_key, uid)
        SELECT owner_key, ?, uid FROM scanned_profiles WHERE owner_key = ? AND uid IN ({ph})
        ON CONFLICT DO NOTHING RETURNING uid
        """,
        (f"category:{category_id}", owner, *uids),
      )
      added = len(cur.fetchall())
      cur.execute(
        f"DELETE FROM profile_members WHERE owner_key = ? AND collection_key = ? AND uid IN ({ph})",
        (owner, UNCATEGORIZED, *uids),
      )
    return added
  with db.session() as cur:
    cur.execute(
      """
            INSERT INTO profile_members (owner_key, collection_key, uid)
            SELECT owner_key, %s, uid FROM scanned_profiles WHERE owner_key = %s AND uid = ANY(%s)
            ON CONFLICT DO NOTHING RETURNING uid
            """,
      (f"category:{category_id}", owner, uids),
    )
    added = len(cur.fetchall())
    cur.execute(
      "DELETE FROM profile_members WHERE owner_key = %s AND collection_key = %s AND uid = ANY(%s)", (owner, UNCATEGORIZED, uids)
    )
  return added
def copy_to_collection(owner: str, to_key: str, uids: List[str]) -> int:
  if not uids:
    return 0
  if to_key != UNCATEGORIZED:
    return add_to_category(owner, int(to_key[len("category:"):]), uids)
  if db.is_sqlite:
    ph = ", ".join("?" for _ in uids)
    with db.session() as cur:
      cur.execute(
        f"""
        INSERT INTO profile_members (owner_key, collection_key, uid)
        SELECT p.owner_key, ?, p.uid FROM scanned_profiles p
        WHERE p.owner_key = ? AND p.uid IN ({ph})
          AND NOT EXISTS (SELECT 1 FROM profile_members m WHERE m.owner_key = p.owner_key AND m.uid = p.uid AND m.collection_key LIKE 'category:%%')
        ON CONFLICT DO NOTHING RETURNING uid
        """,
        (UNCATEGORIZED, owner, *uids),
      )
      return len(cur.fetchall())
  with db.session() as cur:
    cur.execute(
      """
            INSERT INTO profile_members (owner_key, collection_key, uid)
            SELECT p.owner_key, %s, p.uid FROM scanned_profiles p
            WHERE p.owner_key = %s AND p.uid = ANY(%s)
              AND NOT EXISTS (SELECT 1 FROM profile_members m WHERE m.owner_key = p.owner_key AND m.uid = p.uid AND m.collection_key LIKE 'category:%%')
            ON CONFLICT DO NOTHING RETURNING uid
            """,
      (UNCATEGORIZED, owner, uids),
    )
    return len(cur.fetchall())
def move_profiles(owner: str, from_key: str, to_key: str, uids: List[str]) -> None:
  if from_key == to_key or not uids:
    return
  if db.is_sqlite:
    ph = ", ".join("?" for _ in uids)
    with db.session() as cur:
      cur.execute(
        f"DELETE FROM profile_members WHERE owner_key = ? AND collection_key = ? AND uid IN ({ph}) RETURNING uid",
        (owner, from_key, *uids),
      )
      moved_uids = [r["uid"] for r in cur.fetchall()]
      if moved_uids:
        cur.executemany(
          "INSERT INTO profile_members (owner_key, collection_key, uid) VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
          [(owner, to_key, u) for u in moved_uids],
        )
    return
  with db.session() as cur:
    cur.execute(
      """
            WITH moved AS (
                DELETE FROM profile_members WHERE owner_key = %s AND collection_key = %s AND uid = ANY(%s) RETURNING uid
            )
            INSERT INTO profile_members (owner_key, collection_key, uid) SELECT %s, %s, uid FROM moved ON CONFLICT DO NOTHING
            """,
      (owner, from_key, uids, owner, to_key),
    )
def delete_members(owner: str, key: str, uids: List[str]) -> int:
  if not uids:
    return 0
  if db.is_sqlite:
    ph = ", ".join("?" for _ in uids)
    with db.session() as cur:
      cur.execute(
        f"DELETE FROM profile_members WHERE owner_key = ? AND collection_key = ? AND uid IN ({ph}) RETURNING uid",
        (owner, key, *uids),
      )
      gone = [r["uid"] for r in cur.fetchall()]
      if gone:
        g_ph = ", ".join("?" for _ in gone)
        cur.execute(
          f"""
          DELETE FROM scanned_profiles WHERE owner_key = ? AND uid IN ({g_ph})
            AND NOT EXISTS (SELECT 1 FROM profile_members m WHERE m.owner_key = scanned_profiles.owner_key AND m.uid = scanned_profiles.uid)
          """,
          (owner, *gone),
        )
    return len(gone)
  with db.session() as cur:
    cur.execute(
      "DELETE FROM profile_members WHERE owner_key = %s AND collection_key = %s AND uid = ANY(%s) RETURNING uid", (owner, key, uids)
    )
    gone = [r["uid"] for r in cur.fetchall()]
    cur.execute(
      """
            DELETE FROM scanned_profiles p WHERE p.owner_key = %s AND p.uid = ANY(%s::text[])
              AND NOT EXISTS (SELECT 1 FROM profile_members m WHERE m.owner_key = p.owner_key AND m.uid = p.uid)
            """,
      (owner, gone),
    )
  return len(gone)