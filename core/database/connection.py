import os
import re
import threading
import psycopg2
from psycopg2 import pool
from psycopg2.extras import RealDictCursor
from contextlib import contextmanager
from typing import Generator, List, Dict, Any, Optional
from config.constants import DATABASE_URL
class DatabaseManager:
  _instance = None
  _lock = threading.Lock()

  def __new__(cls):
    with cls._lock:
      if cls._instance is None:
        cls._instance = super(DatabaseManager, cls).__new__(cls)
        cls._instance._pg_pool = None
        cls._instance._is_postgres = False
        cls._instance._init_database()
    return cls._instance
  def _init_database(self):
    if not DATABASE_URL or DATABASE_URL.startswith("sqlite"):
      raise RuntimeError("DATABASE_URL phải là PostgreSQL production. Không dùng SQLite local.")
    # Server giữ 60 như cũ; bản desktop đặt DB_POOL_MAX nhỏ để mỗi máy khách không chiếm
    # quá nhiều trong giới hạn kết nối chung của Postgres.
    pool_max = max(1, int(os.environ.get("DB_POOL_MAX", "60")))
    # ThreadedConnectionPool báo lỗi ngay khi hết kết nối; semaphore bắt luồng chờ thay vì lỗi.
    self._slots = threading.BoundedSemaphore(pool_max)
    try:
      self._pg_pool = pool.ThreadedConnectionPool(
        minconn=1,
        maxconn=pool_max,
        dsn=DATABASE_URL,
        connect_timeout=10,
        # Máy dev ngủ/rớt mạng giữa chừng transaction → mặc định server mất ~2 tiếng mới phát hiện
        # và giữ khóa suốt thời gian đó. Keepalive phía server: phát hiện kết nối chết sau ~90s.
        options="-c tcp_keepalives_idle=60 -c tcp_keepalives_interval=10 -c tcp_keepalives_count=3",
      )
      self._is_postgres = True
      print("[Database] Connected successfully to PostgreSQL!")
    except Exception as e:
      raise RuntimeError(f"Không kết nối được PostgreSQL production: {e}") from e
  def _normalize_query(self, query: str) -> str:
    if self._is_postgres:
      q = re.sub(r"('(?:''|[^'])*')|\?", lambda m: m.group(1) if m.group(1) else "%s", query)
      q = re.sub(r"date\('now'\)", "CURRENT_DATE", q, flags=re.IGNORECASE)
      q = re.sub(r"datetime\('now',\s*'localtime'\)", "NOW()", q, flags=re.IGNORECASE)
      q = re.sub(r"datetime\('now'\)", "NOW()", q, flags=re.IGNORECASE)
      q = re.sub(r"^\s*BEGIN\s*;\s*(?:\r?\n|$)", "", q, flags=re.IGNORECASE | re.MULTILINE)
      q = re.sub(r"^\s*COMMIT\s*;\s*(?:\r?\n|$)", "", q, flags=re.IGNORECASE | re.MULTILINE)
      return q
    return query
  @contextmanager
  def session(self) -> Generator[Any, None, None]:
    if not self._is_postgres or not self._pg_pool:
      raise RuntimeError("Chưa có kết nối PostgreSQL production.")
    if not self._slots.acquire(timeout=30):
      raise RuntimeError("Hết kết nối DB: đã chờ 30 giây")
    try:
      conn = self._pg_pool.getconn()
      cursor = None
      try:
        cursor = conn.cursor(cursor_factory=RealDictCursor)
        yield cursor
        conn.commit()
      except Exception as e:
        conn.rollback()
        raise e
      finally:
        try:
          if cursor is not None:
            cursor.close()
        finally:
          # Kết nối đã đứt (vd. Postgres khởi động lại) thì bỏ đi, không trả lại pool cho lần sau dùng lỗi.
          self._pg_pool.putconn(conn, close=bool(conn.closed))
    finally:
      self._slots.release()
  def execute(self, query: str, params: tuple = ()) -> Any:
    norm_q = self._normalize_query(query)
    with self.session() as cursor:
      cursor.execute(norm_q, params)
      return cursor
  def fetch_all(self, query: str, params: tuple = ()) -> List[Dict[str, Any]]:
    norm_q = self._normalize_query(query)
    with self.session() as cursor:
      cursor.execute(norm_q, params)
      rows = cursor.fetchall()
      return [dict(r) for r in rows]
  def fetch_one(self, query: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
    norm_q = self._normalize_query(query)
    with self.session() as cursor:
      cursor.execute(norm_q, params)
      row = cursor.fetchone()
      return dict(row) if row else None
  @property
  def is_postgres(self) -> bool:
    return self._is_postgres
db = DatabaseManager()