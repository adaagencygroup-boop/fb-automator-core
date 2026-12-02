"""Lazy database lifecycle owned by the accounts plugin."""
import os
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

Base = declarative_base()
engine = None
SessionLocal = sessionmaker(autoflush=False, expire_on_commit=False)

def initialize(database_url=None, run_migrations=True):
    global engine
    if engine is not None:
        return engine
    url = database_url or os.getenv("SUPABASE_DB_URL") or os.getenv("DATABASE_URL")
    if not url or (not database_url and url.startswith("sqlite")):
        raise RuntimeError("Module tài khoản chỉ dùng PostgreSQL production. Không dùng SQLite local.")
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    # Use the driver declared in requirements, independent of SQLAlchemy defaults.
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg2://" + url[len("postgresql://"):]
    if url.startswith("sqlite"):
        kwargs = {"pool_pre_ping": True, "connect_args": {"check_same_thread": False, "timeout": 30}}
    else:
        # Tăng pool_size và timeout để tránh TimeoutError khi chạy đồng thời nhiều module và tác vụ nền
        kwargs = {
            "pool_pre_ping": True,
            "pool_size": int(os.getenv("DB_SQLA_POOL_SIZE", "10")),
            "max_overflow": int(os.getenv("DB_SQLA_MAX_OVERFLOW", "10")),
            "pool_timeout": 30,
            "pool_recycle": 1800,
        }

    candidate = create_engine(url, **kwargs)
    if run_migrations:
        try:
            from .migrations import migrate
            migrate(candidate)
        except Exception:
            candidate.dispose()
            raise
    engine = candidate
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

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
