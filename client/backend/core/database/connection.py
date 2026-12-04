from __future__ import annotations
import os
import re
import sqlite3
import threading
import unicodedata
from collections.abc import Iterable, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Generator, List, Optional, Tuple
from config.constants import DATABASE_URL, DB_PATH
try:
  import psycopg2
  from psycopg2 import pool
  from psycopg2.extras import RealDictCursor
except ImportError:
  psycopg2 = None
  pool = None
  RealDictCursor = None
def _sqlite_dict_factory(cursor: sqlite3.Cursor, row: tuple) -> Dict[str, Any]:
  return {col[0]: row[idx] for idx, col in enumerate(cursor.description)}
def _sqlite_regexp(pattern: Optional[str], value: Optional[str]) -> int:
  if pattern is None or value is None:
    return 0
  try:
    return 1 if re.search(str(pattern), str(value)) else 0
  except re.error:
    return 0
def _sqlite_regexp_i(pattern: Optional[str], value: Optional[str]) -> int:
  if pattern is None or value is None:
    return 0
  try:
    return 1 if re.search(str(pattern), str(value), re.IGNORECASE) else 0
  except re.error:
    return 0
def _sqlite_regexp_replace(value: Optional[str], pattern: Optional[str], repl: Optional[str], flags: str = "") -> str:
  if value is None:
    return ""
  if not pattern:
    return str(value)
  re_flags = re.IGNORECASE if "i" in str(flags or "").lower() else 0
  count = 0 if "g" in str(flags or "").lower() else 1
  return re.sub(str(pattern), "" if repl is None else str(repl), str(value), count=count, flags=re_flags)
def _sqlite_vi_fold(value: Optional[str]) -> str:
  raw = str(value or "").lower().replace("đ", "d")
  folded = "".join(ch for ch in unicodedata.normalize("NFD", raw) if unicodedata.category(ch) != "Mn")
  return folded
def _sqlite_path_from_url(url: str) -> Path:
  raw = url[len("sqlite:///"):] if url.startswith("sqlite:///") else str(DB_PATH)
  if raw == ":memory:":
    return Path(":memory:")
  return Path(raw)
def _strip_pg_casts(sql: str) -> str:
  return re.sub(
    r"('(?:''|[^'])*')|::\s*(?:jsonb|json|text|varchar(?:\(\d+\))?|int|integer|bigint|smallint|boolean|bool|timestamptz|timestamp|date|uuid|numeric|float|real|bytea)\b",
    lambda m: m.group(1) if m.group(1) else "",
    sql,
    flags=re.IGNORECASE,
  )
def _replace_placeholders(sql: str, target: str) -> str:
  if target == "%s":
    return re.sub(r"('(?:''|[^'])*')|\?", lambda m: m.group(1) if m.group(1) else "%s", sql)
  return re.sub(r"('(?:''|[^'])*')|%s", lambda m: m.group(1) if m.group(1) else "?", sql)
def _has_multiple_statements(sql: str) -> bool:
  stripped = re.sub(r"('(?:''|[^'])*')|--[^\r\n]*", lambda m: m.group(1) or "", sql)
  parts = [p.strip() for p in stripped.split(";") if p.strip()]
  return len(parts) > 1
class _SQLiteCursorWrapper:
  def __init__(self, cursor: sqlite3.Cursor, normalize_fn):
    self._cursor = cursor
    self._normalize = normalize_fn
  def execute(self, query: str, params: Any = ()) -> "_SQLiteCursorWrapper":
    norm_q = self._normalize(query)
    if not norm_q.strip():
      return self
    if not params and _has_multiple_statements(norm_q):
      self._cursor.executescript(norm_q)
      return self
    self._cursor.execute(norm_q, params if params is not None else ())
    return self
  def executemany(self, query: str, seq_of_params: Iterable[Any]) -> "_SQLiteCursorWrapper":
    norm_q = self._normalize(query)
    self._cursor.executemany(norm_q, seq_of_params)
    return self
  def fetchone(self) -> Optional[Dict[str, Any]]:
    return self._cursor.fetchone()
  def fetchall(self) -> List[Dict[str, Any]]:
    return self._cursor.fetchall()
  def close(self) -> None:
    self._cursor.close()
  def __getattr__(self, name: str) -> Any:
    return getattr(self._cursor, name)
class DatabaseManager:
  _instance = None
  _lock = threading.Lock()
  def __new__(cls):
    with cls._lock:
      if cls._instance is None:
        cls._instance = super(DatabaseManager, cls).__new__(cls)
        cls._instance._pg_pool = None
        cls._instance._slots = None
        cls._instance._sqlite_conn = None
        cls._instance._sqlite_path = None
        cls._instance._sqlite_lock = threading.RLock()
        cls._instance._is_postgres = False
        cls._instance._is_sqlite = False
        cls._instance._init_database()
    return cls._instance
  def _init_database(self) -> None:
    if not DATABASE_URL:
      raise RuntimeError("Thiếu DATABASE_URL (cần postgresql:// cho server hoặc sqlite:/// cho local).")
    if DATABASE_URL.startswith("sqlite"):
      self._init_sqlite(DATABASE_URL)
      return
    if psycopg2 is None or pool is None:
      raise RuntimeError("Thiếu psycopg2 để kết nối PostgreSQL.")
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
      self._is_postgres = True
      self._is_sqlite = False
      print("[Database] Connected successfully to PostgreSQL!")
    except Exception as e:
      raise RuntimeError(f"Không kết nối được PostgreSQL production: {e}") from e
  def _init_sqlite(self, url: str) -> None:
    path = _sqlite_path_from_url(url)
    if str(path) != ":memory:":
      path.parent.mkdir(parents=True, exist_ok=True)
    self._sqlite_path = path
    self._sqlite_conn = self._open_sqlite_conn(path)
    self._is_sqlite = True
    self._is_postgres = False
    print(f"[Database] Connected successfully to local SQLite ({path})!")
  @staticmethod
  def _open_sqlite_conn(path: Path) -> sqlite3.Connection:
    target = ":memory:" if str(path) == ":memory:" else str(path)
    conn = sqlite3.connect(target, timeout=30.0, check_same_thread=False)
    conn.row_factory = _sqlite_dict_factory
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA temp_store=MEMORY")
    conn.create_function("REGEXP", 2, _sqlite_regexp)
    conn.create_function("REGEXP_I", 2, _sqlite_regexp_i)
    conn.create_function("REGEXP_REPLACE", 3, lambda v, p, r: _sqlite_regexp_replace(v, p, r, ""))
    conn.create_function("REGEXP_REPLACE", 4, _sqlite_regexp_replace)
    conn.create_function("VI_FOLD", 1, _sqlite_vi_fold)
    return conn
  def _normalize_query(self, query: str) -> str:
    q = re.sub(r"^\s*BEGIN\s*;\s*(?:\r?\n|$)", "", query, flags=re.IGNORECASE | re.MULTILINE)
    q = re.sub(r"^\s*COMMIT\s*;\s*(?:\r?\n|$)", "", q, flags=re.IGNORECASE | re.MULTILINE)
    if self._is_postgres:
      q = _replace_placeholders(q, "%s")
      q = re.sub(r"date\('now'\)", "CURRENT_DATE", q, flags=re.IGNORECASE)
      q = re.sub(r"datetime\('now',\s*'localtime'\)", "NOW()", q, flags=re.IGNORECASE)
      q = re.sub(r"datetime\('now'\)", "NOW()", q, flags=re.IGNORECASE)
      return q
    if self._is_sqlite:
      q = _replace_placeholders(q, "?")
      q = re.sub(r"\bpublic\.", "", q, flags=re.IGNORECASE)
      q = re.sub(r"(DROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?[^\s;]+)\s+CASCADE\b", r"\1", q, flags=re.IGNORECASE)
      q = re.sub(r"\bBIGSERIAL\s+PRIMARY\s+KEY\b", "INTEGER PRIMARY KEY AUTOINCREMENT", q, flags=re.IGNORECASE)
      q = re.sub(r"\bSERIAL\s+PRIMARY\s+KEY\b", "INTEGER PRIMARY KEY AUTOINCREMENT", q, flags=re.IGNORECASE)
      q = re.sub(
        r"\bBIGINT\s+GENERATED\s+(?:ALWAYS|BY\s+DEFAULT)\s+AS\s+IDENTITY\s+PRIMARY\s+KEY\b",
        "INTEGER PRIMARY KEY AUTOINCREMENT",
        q,
        flags=re.IGNORECASE,
      )
      q = re.sub(r"CURRENT_TIMESTAMP\s+AT\s+TIME\s+ZONE\s+'UTC'", "CURRENT_TIMESTAMP", q, flags=re.IGNORECASE)
      q = re.sub(r"\bNOW\(\)", "CURRENT_TIMESTAMP", q, flags=re.IGNORECASE)
      q = re.sub(r"\bGREATEST\s*\(", "MAX(", q, flags=re.IGNORECASE)
      q = re.sub(r"\bLEAST\s*\(", "MIN(", q, flags=re.IGNORECASE)
      q = re.sub(r"\bJSONB\b", "TEXT", q, flags=re.IGNORECASE)
      q = re.sub(r"\bBYTEA\b", "BLOB", q, flags=re.IGNORECASE)
      q = re.sub(r"\bTIMESTAMPTZ\b", "TIMESTAMP", q, flags=re.IGNORECASE)
      q = re.sub(r"\bTIMESTAMP\s+WITHOUT\s+TIME\s+ZONE\b", "TIMESTAMP", q, flags=re.IGNORECASE)
      q = re.sub(r"\bDOUBLE\s+PRECISION\b", "REAL", q, flags=re.IGNORECASE)
      q = re.sub(r"\bILIKE\b", "LIKE", q, flags=re.IGNORECASE)
      q = re.sub(r"ALTER\s+TABLE\s+[^\n;]*?(?:ENABLE|DISABLE)\s+ROW\s+LEVEL\s+SECURITY\s*;", "", q, flags=re.IGNORECASE)
      q = re.sub(r"COMMENT\s+ON\s+(?:TABLE|COLUMN)\s+[\s\S]*?;", "", q, flags=re.IGNORECASE)
      q = _strip_pg_casts(q)
      return q
    return q
  @contextmanager
  def session(self) -> Generator[Any, None, None]:
    if self._is_sqlite:
      with self._sqlite_lock:
        if self._sqlite_conn is None:
          if self._sqlite_path is None:
            raise RuntimeError("Kết nối SQLite chưa được khởi tạo.")
          self._sqlite_conn = self._open_sqlite_conn(self._sqlite_path)
        cursor = _SQLiteCursorWrapper(self._sqlite_conn.cursor(), self._normalize_query)
        try:
          yield cursor
          self._sqlite_conn.commit()
        except Exception:
          self._sqlite_conn.rollback()
          raise
        finally:
          cursor.close()
      return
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
      if self._is_sqlite:
        cursor._cursor.execute(norm_q, params) if not (not params and _has_multiple_statements(norm_q)) else cursor._cursor.executescript(norm_q)
      else:
        cursor.execute(norm_q, params)
      return cursor
  def fetch_all(self, query: str, params: tuple = ()) -> List[Dict[str, Any]]:
    norm_q = self._normalize_query(query)
    with self.session() as cursor:
      if self._is_sqlite:
        cursor._cursor.execute(norm_q, params)
      else:
        cursor.execute(norm_q, params)
      rows = cursor.fetchall()
      return [dict(r) for r in rows]
  def fetch_one(self, query: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
    norm_q = self._normalize_query(query)
    with self.session() as cursor:
      if self._is_sqlite:
        cursor._cursor.execute(norm_q, params)
      else:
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
    if self._is_sqlite:
      existing = {
        str(r["name"]).lower()
        for r in self.fetch_all(f"PRAGMA table_info({clean_table})")
      }
      for col_name, col_def in col_items:
        if col_name.lower() not in existing:
          norm_def = self._normalize_query(col_def)
          self.execute(f"ALTER TABLE {clean_table} ADD COLUMN {col_name} {norm_def}")
      return
    for col_name, col_def in col_items:
      self.execute(f"ALTER TABLE {clean_table} ADD COLUMN IF NOT EXISTS {col_name} {col_def}")
  def backup_sqlite_to(self, dest_path: Path) -> Path:
    if not self._is_sqlite:
      raise RuntimeError("Chỉ hỗ trợ snapshot SQLite ở chế độ local.")
    dest_path = Path(dest_path)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    with self._sqlite_lock:
      if self._sqlite_conn is None:
        self._sqlite_conn = self._open_sqlite_conn(self._sqlite_path)
      dst = sqlite3.connect(str(dest_path))
      try:
        self._sqlite_conn.backup(dst)
      finally:
        dst.close()
    return dest_path
  def close_for_restore(self) -> None:
    if not self._is_sqlite:
      return
    with self._sqlite_lock:
      if self._sqlite_conn is not None:
        try:
          self._sqlite_conn.close()
        finally:
          self._sqlite_conn = None
  def reopen(self) -> None:
    if not self._is_sqlite or self._sqlite_path is None:
      return
    with self._sqlite_lock:
      if self._sqlite_conn is None:
        self._sqlite_conn = self._open_sqlite_conn(self._sqlite_path)
  @property
  def sqlite_path(self) -> Optional[Path]:
    return self._sqlite_path if self._is_sqlite else None
  @property
  def is_postgres(self) -> bool:
    return self._is_postgres
  @property
  def is_sqlite(self) -> bool:
    return self._is_sqlite
db = DatabaseManager()