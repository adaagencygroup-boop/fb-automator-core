import os
from sqlalchemy import create_engine, event
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from config.constants import DATABASE_URL as GLOBAL_DB_URL
def _resolve_sa_url() -> str:
  url = os.getenv("DATABASE_URL") or GLOBAL_DB_URL
  if not url:
    raise RuntimeError("Thiếu DATABASE_URL cho module chat.")
  if url.startswith("postgres://"):
    url = url.replace("postgres://", "postgresql://", 1)
  if url.startswith("postgresql://"):
    url = "postgresql+psycopg2://" + url[len("postgresql://"):]
  return url
def _build_engine():
  url = _resolve_sa_url()
  if url.startswith("sqlite"):
    eng = create_engine(
      url,
      connect_args={"check_same_thread": False, "timeout": 30},
      pool_pre_ping=True,
    )
    @event.listens_for(eng, "connect")
    def _set_sqlite_pragma(dbapi_conn, _connection_record):
      cur = dbapi_conn.cursor()
      try:
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA busy_timeout=30000")
        cur.execute("PRAGMA foreign_keys=ON")
      finally:
        cur.close()
    return eng
  return create_engine(
    url,
    connect_args={},
    pool_pre_ping=True,
    pool_size=max(1, int(os.getenv("DB_SQLA_POOL_SIZE", "10"))),
    max_overflow=max(0, int(os.getenv("DB_SQLA_MAX_OVERFLOW", "15"))),
    pool_timeout=30,
    pool_recycle=300,
  )
DATABASE_URL = _resolve_sa_url()
engine = _build_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()
def init_models() -> None:
  import modules.module_06_omnichannel_chat.models
  Base.metadata.create_all(bind=engine)
def shutdown() -> None:
  global engine
  if engine is not None:
    engine.dispose()
    SessionLocal.configure(bind=None)
def reopen() -> None:
  global engine, DATABASE_URL
  DATABASE_URL = _resolve_sa_url()
  engine = _build_engine()
  SessionLocal.configure(bind=engine)
def get_db():
  db = SessionLocal()
  try:
    yield db
  finally:
    db.close()