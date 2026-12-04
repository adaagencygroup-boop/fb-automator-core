from __future__ import annotations
import os
import re
import threading
from collections.abc import Generator, Iterable, Mapping
from contextlib import contextmanager
from typing import Any, Dict, List, Optional, Tuple
import psycopg2
from psycopg2 import pool
from psycopg2.extras import RealDictCursor
from config.constants import DATABASE_URL
def _replace_placeholders(sql: str) -> str:
  return re.sub(r"('(?:''|[^'])*')|\?", lambda m: m.group(1) if m.group(1) else "%s", sql)
class DatabaseManager:
  _instance = None
  _lock = threading.Lock()
  def __new__(cls):
    with cls._lock:
      if cls._instance is None:
        cls._instance = super(DatabaseManager, cls).__new__(cls)
        cls._instance._pg_pool = None
        cls._instance._slots = None
        cls._instance._init_database()
    return cls._instance
  def _init_database(self) -> None:
    if not DATABASE_URL:
      raise RuntimeError("Thiếu DATABASE_URL (cần postgresql:// cho server).")
    pool_min = max(1, int(os.environ.get("DB_POOL_MIN", "2")))
    pool_max = max(pool_min, int(os.environ.get("DB_POOL_MAX", "60")))
    self._slots = threading.BoundedSemaphore(pool_max)
    try:
      self._pg_pool = pool.ThreadedConnectionPool(
        minconn=pool_min,
        maxconn=pool_max,
        dsn=DATABASE_URL,
        connect_timeout=10,
        options="-c tcp_keepalives_idle=60 -c tcp_keepalives_interval=10 -c tcp_keepalives_count=3",
      )
      print("[Database] Connected successfully to PostgreSQL!")
    except Exception as e:
      raise RuntimeError(f"Không kết nối được PostgreSQL: {e}") from e
  def _normalize_query(self, query: str) -> str:
    q = re.sub(r"^\s*BEGIN\s*;\s*(?:\r?\n|$)", "", query, flags=re.IGNORECASE | re.MULTILINE)
    q = re.sub(r"^\s*COMMIT\s*;\s*(?:\r?\n|$)", "", q, flags=re.IGNORECASE | re.MULTILINE)
    q = _replace_placeholders(q)
    q = re.sub(r"date\('now'\)", "CURRENT_DATE", q, flags=re.IGNORECASE)
    q = re.sub(r"datetime\('now',\s*'localtime'\)", "NOW()", q, flags=re.IGNORECASE)
    q = re.sub(r"datetime\('now'\)", "NOW()", q, flags=re.IGNORECASE)
    return q
  @contextmanager
  def session(self) -> Generator[Any, None, None]:
    if not self._pg_pool:
      raise RuntimeError("Chưa có kết nối PostgreSQL.")
    if not self._slots.acquire(timeout=30):
      raise RuntimeError("Hết kết nối DB: đã chờ 30 giây")
    try:
      conn = self._pg_pool.getconn()
      cursor = None
      try:
        cursor = conn.cursor(cursor_factory=RealDictCursor)
        yield cursor
        conn.commit()
      except Exception:
        conn.rollback()
        raise
      finally:
        try:
          if cursor is not None:
            cursor.close()
        finally:
          self._pg_pool.putconn(conn, close=bool(conn.closed))
    finally:
      self._slots.release()
  def execute(self, query: str, params: tuple = ()) -> Any:
    norm_q = self._normalize_query(query)
    if not norm_q.strip():
      return None
    with self.session() as cursor:
      cursor.execute(norm_q, params)
      return cursor
  def fetch_all(self, query: str, params: tuple = ()) -> List[Dict[str, Any]]:
    norm_q = self._normalize_query(query)
    with self.session() as cursor:
      cursor.execute(norm_q, params)
      return [dict(r) for r in cursor.fetchall()]
  def fetch_one(self, query: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
    norm_q = self._normalize_query(query)
    with self.session() as cursor:
      cursor.execute(norm_q, params)
      row = cursor.fetchone()
      return dict(row) if row else None
  def ensure_columns(
    self,
    table_name: str,
    columns: Mapping[str, str] | Iterable[Tuple[str, str]],
  ) -> None:
    clean_table = re.sub(r"[^a-zA-Z0-9_]", "", table_name)
    if not clean_table:
      return
    col_items = list(columns.items()) if isinstance(columns, Mapping) else list(columns)
    for col_name, col_def in col_items:
      self.execute(f"ALTER TABLE {clean_table} ADD COLUMN IF NOT EXISTS {col_name} {col_def}")
db = DatabaseManager()