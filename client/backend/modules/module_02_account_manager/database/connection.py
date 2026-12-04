import os
from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker
from config.constants import DATABASE_URL as GLOBAL_DB_URL
Base = declarative_base()
engine = None
SessionLocal = sessionmaker(autoflush=False, expire_on_commit=False)
_last_init_args = (None, True)
def _attach_sqlite_pragmas(sa_engine) -> None:
  @event.listens_for(sa_engine, "connect")
  def _set_sqlite_pragma(dbapi_conn, _connection_record):
    cur = dbapi_conn.cursor()
    try:
      cur.execute("PRAGMA journal_mode=WAL")
      cur.execute("PRAGMA synchronous=NORMAL")
      cur.execute("PRAGMA busy_timeout=30000")
      cur.execute("PRAGMA foreign_keys=ON")
    finally:
      cur.close()
def initialize(database_url=None, run_migrations=True):
  global engine, _last_init_args
  if engine is not None:
    return engine
  url = database_url or os.getenv("SUPABASE_DB_URL") or os.getenv("DATABASE_URL") or GLOBAL_DB_URL
  if not url:
    raise RuntimeError("Thiếu DATABASE_URL cho module tài khoản.")
  if url.startswith("postgres://"):
    url = "postgresql://" + url[len("postgres://"):]
  if url.startswith("postgresql://"):
    url = "postgresql+psycopg2://" + url[len("postgresql://"):]
  if url.startswith("sqlite"):
    kwargs = {"pool_pre_ping": True, "connect_args": {"check_same_thread": False, "timeout": 30}}
  else:
    kwargs = {
      "pool_pre_ping": True,
      "pool_size": max(1, int(os.getenv("DB_SQLA_POOL_SIZE", "10"))),
      "max_overflow": max(0, int(os.getenv("DB_SQLA_MAX_OVERFLOW", "10"))),
      "pool_timeout": 30,
      "pool_recycle": 1800,
    }
  candidate = create_engine(url, **kwargs)
  if url.startswith("sqlite"):
    _attach_sqlite_pragmas(candidate)
  if run_migrations:
    try:
      from .migrations import migrate
      migrate(candidate)
    except Exception:
      candidate.dispose()
      raise
  engine = candidate
  _last_init_args = (database_url, run_migrations)
  SessionLocal.configure(bind=engine)
  return engine
def init_db():
  return initialize()
def shutdown():
  global engine
  if engine is not None:
    engine.dispose()
    engine = None
    SessionLocal.configure(bind=None)
def reopen():
  database_url, run_migrations = _last_init_args
  return initialize(database_url=database_url, run_migrations=run_migrations)
def get_db():
  db = SessionLocal()
  try:
    yield db
  finally:
    db.close()