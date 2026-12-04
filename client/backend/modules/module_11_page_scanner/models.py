import logging
import re
from typing import Any, Dict, List, Optional
from core.database.connection import db
logger = logging.getLogger(__name__)
JOB_TYPES = ["DISCOVERY", "DETAIL", "FOLLOW", "POST_SCAN"]
STOP_REASONS = [
  "TARGET_REACHED",
  "NO_NEW_RESULTS",
  "CYCLE_DETECTED",
  "END_MARKER",
  "MAX_SCROLLS",
  "HASHTAG_UNAVAILABLE",
  "USER_STOPPED",
  "CHECKPOINT",
  "TIMEOUT",
  "ERROR",
]
DETAIL_STATUSES = ["NOT_SCANNED", "SCANNED", "FAILED"]
FOLLOW_STATUSES = ["FOLLOWING", "NOT_FOLLOWED", "FAILED"]
FOLLOW_LOG_STATUSES = ["SUCCESS", "ALREADY_FOLLOWING", "NOT_FOUND", "FAILED"]
LIMITER_ACTIONS = ["PAGE_VISIT", "POST_SCAN", "FOLLOW", "SEARCH_SESSION"]
DDL_STATEMENTS = [
  """
    CREATE TABLE IF NOT EXISTS page_scan_sessions (
        id SERIAL PRIMARY KEY,
        owner_key VARCHAR(100),
        job_type VARCHAR(20) NOT NULL DEFAULT 'DISCOVERY',
        keyword TEXT,
        account_uid VARCHAR(50),
        source_type VARCHAR(20) NOT NULL,
        status VARCHAR(20) NOT NULL,
        stop_reason VARCHAR(50),
        max_results INT NOT NULL DEFAULT 100,
        total_seen INT NOT NULL DEFAULT 0,
        total_unique INT NOT NULL DEFAULT 0,
        total_duplicates INT NOT NULL DEFAULT 0,
        total_sponsored INT NOT NULL DEFAULT 0,
        batches_count INT NOT NULL DEFAULT 0,
        duration_seconds INT NOT NULL DEFAULT 0,
        total_posts_scanned INT NOT NULL DEFAULT 0,
        total_posts_matched INT NOT NULL DEFAULT 0,
        total_authors_seen INT NOT NULL DEFAULT 0,
        total_pages_relevant INT NOT NULL DEFAULT 0,
        total_pages_review INT NOT NULL DEFAULT 0,
        total_pages_excluded INT NOT NULL DEFAULT 0,
        settings TEXT,
        campaign_id VARCHAR(64),
        logs TEXT,
        error_message TEXT,
        heartbeat_at TIMESTAMP,
        started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        finished_at TIMESTAMP,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        CONSTRAINT ck_page_scan_session_job CHECK (
            job_type IN ('DISCOVERY', 'DETAIL', 'FOLLOW', 'POST_SCAN')
        ),
        CONSTRAINT ck_page_scan_session_source CHECK (
            source_type IN ('SEARCH', 'PARSE', 'UPLOAD', 'HASHTAG')
        ),
        CONSTRAINT ck_page_scan_session_status CHECK (
            status IN ('RUNNING', 'PAUSED', 'COMPLETED', 'PARTIAL', 'STOPPED', 'FAILED')
        )
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS scanned_pages (
        id SERIAL PRIMARY KEY,
        owner_key VARCHAR(100),
        page_key VARCHAR(255) NOT NULL,
        page_name VARCHAR(255),
        page_url TEXT NOT NULL,
        avatar_url TEXT,
        category VARCHAR(255),
        follower_count INT,
        follower_text VARCHAR(100),
        is_verified BOOLEAN DEFAULT NULL,
        is_sponsored BOOLEAN NOT NULL DEFAULT FALSE,
        identifier_quality VARCHAR(20) DEFAULT 'high',
        relevance_score INT DEFAULT 0,
        relevance_status VARCHAR(20) DEFAULT 'RELEVANT',
        matched_hashtags TEXT,
        hashtag_post_count INT DEFAULT 0,
        phone TEXT,
        email VARCHAR(255),
        website TEXT,
        address TEXT,
        description TEXT,
        detail_status VARCHAR(20) NOT NULL DEFAULT 'NOT_SCANNED',
        detail_scanned_at TIMESTAMP,
        detail_session_id INT REFERENCES page_scan_sessions(id) ON DELETE SET NULL,
        first_found_by_account_uid VARCHAR(50),
        first_source_type VARCHAR(20),
        first_session_id INT REFERENCES page_scan_sessions(id) ON DELETE SET NULL,
        raw_data TEXT,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        CONSTRAINT uq_scanned_pages_owner_page_key UNIQUE (owner_key, page_key),
        CONSTRAINT ck_scanned_pages_detail_status CHECK (
            detail_status IN ('NOT_SCANNED', 'SCANNED', 'FAILED')
        )
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS page_scan_session_pages (
        id SERIAL PRIMARY KEY,
        session_id INT NOT NULL REFERENCES page_scan_sessions(id) ON DELETE CASCADE,
        page_key VARCHAR(255) NOT NULL,
        batch_index INT NOT NULL DEFAULT 1,
        is_new_globally BOOLEAN NOT NULL DEFAULT TRUE,
        relevance_score INT DEFAULT 0,
        relevance_status VARCHAR(20) DEFAULT 'RELEVANT',
        hashtag_post_count INT DEFAULT 0,
        matched_hashtags TEXT,
        evidence_posts TEXT,
        latest_post_at VARCHAR(100),
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        CONSTRAINT uq_session_page_key UNIQUE (session_id, page_key)
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS page_follows (
        id SERIAL PRIMARY KEY,
        owner_key VARCHAR(100),
        page_key VARCHAR(255) NOT NULL,
        account_uid VARCHAR(50) NOT NULL,
        status VARCHAR(20) NOT NULL DEFAULT 'NOT_FOLLOWED',
        followed_at TIMESTAMP,
        last_checked_at TIMESTAMP,
        last_session_id INT REFERENCES page_scan_sessions(id) ON DELETE SET NULL,
        error_message TEXT,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        CONSTRAINT uq_page_follows_owner_acc UNIQUE (owner_key, page_key, account_uid),
        CONSTRAINT ck_page_follows_status CHECK (
            status IN ('FOLLOWING', 'NOT_FOLLOWED', 'FAILED')
        )
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS page_follow_logs (
        id SERIAL PRIMARY KEY,
        session_id INT NOT NULL REFERENCES page_scan_sessions(id) ON DELETE CASCADE,
        page_key VARCHAR(255) NOT NULL,
        account_uid VARCHAR(50) NOT NULL,
        status VARCHAR(20) NOT NULL,
        error_message TEXT,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        CONSTRAINT uq_session_follow_log UNIQUE (session_id, page_key, account_uid),
        CONSTRAINT ck_page_follow_logs_status CHECK (
            status IN ('SUCCESS', 'ALREADY_FOLLOWING', 'NOT_FOUND', 'FAILED')
        )
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS scanned_posts (
        id SERIAL PRIMARY KEY,
        owner_key VARCHAR(100),
        page_key VARCHAR(255) NOT NULL,
        post_key VARCHAR(255) NOT NULL,
        post_url TEXT NOT NULL,
        published_at TIMESTAMP,
        published_text VARCHAR(100),
        content TEXT,
        post_type VARCHAR(50),
        reaction_count INT DEFAULT 0,
        comment_count INT DEFAULT 0,
        share_count INT DEFAULT 0,
        is_pinned BOOLEAN NOT NULL DEFAULT FALSE,
        first_session_id INT REFERENCES page_scan_sessions(id) ON DELETE SET NULL,
        last_session_id INT REFERENCES page_scan_sessions(id) ON DELETE SET NULL,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        CONSTRAINT uq_scanned_posts_owner_post UNIQUE (owner_key, page_key, post_key)
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS scanned_page_followers (
        id SERIAL PRIMARY KEY,
        owner_key VARCHAR(100),
        page_key VARCHAR(255) NOT NULL,
        follower_key VARCHAR(255) NOT NULL,
        follower_name VARCHAR(255),
        profile_url TEXT,
        avatar_url TEXT,
        gender VARCHAR(50),
        location TEXT,
        friend_count INT,
        first_session_id INT REFERENCES page_scan_sessions(id) ON DELETE SET NULL,
        last_session_id INT REFERENCES page_scan_sessions(id) ON DELETE SET NULL,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        CONSTRAINT uq_scanned_page_followers_owner UNIQUE (owner_key, page_key, follower_key)
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS page_scanner_account_usage (
        account_uid VARCHAR(50) NOT NULL,
        usage_date DATE NOT NULL DEFAULT CURRENT_DATE,
        action VARCHAR(30) NOT NULL,
        used_count INT NOT NULL DEFAULT 0,
        warning_count INT NOT NULL DEFAULT 0,
        cooldown_until TIMESTAMP,
        tier VARCHAR(5) DEFAULT 'B',
        PRIMARY KEY (account_uid, usage_date, action)
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS page_key_aliases (
        id SERIAL PRIMARY KEY,
        owner_key VARCHAR(100),
        alias_key VARCHAR(255) NOT NULL,
        canonical_key VARCHAR(255) NOT NULL,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        CONSTRAINT uq_page_key_aliases UNIQUE (owner_key, alias_key)
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS page_list_categories (
        id SERIAL PRIMARY KEY,
        owner_key VARCHAR(100),
        name VARCHAR(255) NOT NULL,
        color VARCHAR(7),
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS page_scanner_verify_cache (
        cache_key VARCHAR(255) PRIMARY KEY,
        kind VARCHAR(20) NOT NULL,
        result TEXT NOT NULL,
        checked_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS page_list_category_pages (
        id SERIAL PRIMARY KEY,
        category_id INT NOT NULL REFERENCES page_list_categories(id) ON DELETE CASCADE,
        owner_key VARCHAR(100),
        page_key VARCHAR(255) NOT NULL,
        added_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        CONSTRAINT uq_page_list_category_pages UNIQUE (category_id, page_key)
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS follower_list_categories (
        id SERIAL PRIMARY KEY,
        owner_key VARCHAR(100),
        name VARCHAR(255) NOT NULL,
        color VARCHAR(7),
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS follower_list_category_items (
        id SERIAL PRIMARY KEY,
        category_id INT NOT NULL REFERENCES follower_list_categories(id) ON DELETE CASCADE,
        owner_key VARCHAR(100),
        follower_id INT NOT NULL REFERENCES scanned_page_followers(id) ON DELETE CASCADE,
        added_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        CONSTRAINT uq_follower_list_category_items UNIQUE (category_id, follower_id)
    );
    """,
]
INDEX_STATEMENTS = [
  "CREATE INDEX IF NOT EXISTS idx_page_scan_sessions_owner ON page_scan_sessions (owner_key, created_at DESC);",
  "CREATE INDEX IF NOT EXISTS idx_page_scan_sessions_status ON page_scan_sessions (owner_key, status);",
  "CREATE INDEX IF NOT EXISTS idx_page_scan_sessions_job ON page_scan_sessions (owner_key, job_type);",
  "CREATE INDEX IF NOT EXISTS idx_page_scan_sessions_campaign ON page_scan_sessions (owner_key, campaign_id);",
  "CREATE INDEX IF NOT EXISTS idx_scanned_pages_owner_key ON scanned_pages (owner_key, page_key);",
  "CREATE INDEX IF NOT EXISTS idx_scanned_pages_follower ON scanned_pages (owner_key, follower_count);",
  "CREATE INDEX IF NOT EXISTS idx_scanned_pages_relevance ON scanned_pages (owner_key, relevance_score DESC);",
  "CREATE INDEX IF NOT EXISTS idx_scanned_pages_detail_status ON scanned_pages (owner_key, detail_status);",
  "CREATE INDEX IF NOT EXISTS idx_page_scan_session_pages_lookup ON page_scan_session_pages (session_id, page_key);",
  "CREATE INDEX IF NOT EXISTS idx_page_scan_session_pages_rel ON page_scan_session_pages (session_id, relevance_status);",
  "CREATE INDEX IF NOT EXISTS idx_page_follows_acc ON page_follows (owner_key, account_uid, status);",
  "CREATE INDEX IF NOT EXISTS idx_page_follow_logs_session ON page_follow_logs (session_id);",
  "CREATE INDEX IF NOT EXISTS idx_scanned_posts_page_published ON scanned_posts (owner_key, page_key, published_at DESC);",
  "CREATE INDEX IF NOT EXISTS idx_scanned_page_followers_page ON scanned_page_followers (owner_key, page_key);",
  "CREATE INDEX IF NOT EXISTS idx_scanned_page_followers_session ON scanned_page_followers (first_session_id);",
  "CREATE INDEX IF NOT EXISTS idx_scanned_page_followers_last_session ON scanned_page_followers (last_session_id);",
  "CREATE INDEX IF NOT EXISTS idx_scanned_posts_last_session ON scanned_posts (last_session_id);",
  "CREATE INDEX IF NOT EXISTS idx_account_usage_lookup ON page_scanner_account_usage (account_uid, usage_date);",
  "CREATE INDEX IF NOT EXISTS idx_page_key_aliases_canon ON page_key_aliases (owner_key, canonical_key);",
  "CREATE UNIQUE INDEX IF NOT EXISTS uq_page_list_categories_owner_name ON page_list_categories (owner_key, LOWER(name));",
  "CREATE INDEX IF NOT EXISTS idx_page_list_category_pages_page ON page_list_category_pages (owner_key, page_key);",
  "CREATE UNIQUE INDEX IF NOT EXISTS uq_follower_list_categories_owner_name ON follower_list_categories (owner_key, LOWER(name));",
  "CREATE INDEX IF NOT EXISTS idx_follower_list_category_items_follower ON follower_list_category_items (follower_id);",
]
MIGRATION_STATEMENTS = [
  "ALTER TABLE page_scan_sessions DROP CONSTRAINT IF EXISTS ck_page_scan_session_source;",
  "ALTER TABLE page_scan_sessions ADD CONSTRAINT ck_page_scan_session_source CHECK (source_type IN ('SEARCH', 'PARSE', 'UPLOAD', 'HASHTAG'));",
  "ALTER TABLE page_scan_sessions ADD COLUMN IF NOT EXISTS total_posts_scanned INT DEFAULT 0;",
  "ALTER TABLE page_scan_sessions ADD COLUMN IF NOT EXISTS total_posts_matched INT DEFAULT 0;",
  "ALTER TABLE page_scan_sessions ADD COLUMN IF NOT EXISTS total_authors_seen INT DEFAULT 0;",
  "ALTER TABLE page_scan_sessions ADD COLUMN IF NOT EXISTS total_pages_relevant INT DEFAULT 0;",
  "ALTER TABLE page_scan_sessions ADD COLUMN IF NOT EXISTS total_pages_review INT DEFAULT 0;",
  "ALTER TABLE page_scan_sessions ADD COLUMN IF NOT EXISTS total_pages_excluded INT DEFAULT 0;",
  "ALTER TABLE page_scan_sessions ADD COLUMN IF NOT EXISTS total_skipped_existing INT DEFAULT 0;",
  "ALTER TABLE page_scan_sessions ADD COLUMN IF NOT EXISTS job_type VARCHAR(20) DEFAULT 'DISCOVERY';",
  "ALTER TABLE page_scan_sessions ALTER COLUMN keyword TYPE TEXT;",
  "ALTER TABLE page_scan_session_pages ADD COLUMN IF NOT EXISTS relevance_score INT DEFAULT 0;",
  "ALTER TABLE page_scan_session_pages ADD COLUMN IF NOT EXISTS relevance_status VARCHAR(20) DEFAULT 'RELEVANT';",
  "ALTER TABLE page_scan_session_pages ADD COLUMN IF NOT EXISTS hashtag_post_count INT DEFAULT 0;",
  "ALTER TABLE page_scan_session_pages ADD COLUMN IF NOT EXISTS matched_hashtags TEXT;",
  "ALTER TABLE page_scan_session_pages ADD COLUMN IF NOT EXISTS evidence_posts TEXT;",
  "ALTER TABLE page_scan_session_pages ADD COLUMN IF NOT EXISTS latest_post_at VARCHAR(100);",
  "ALTER TABLE scanned_pages ADD COLUMN IF NOT EXISTS relevance_score INT DEFAULT 0;",
  "ALTER TABLE scanned_pages ADD COLUMN IF NOT EXISTS relevance_status VARCHAR(20) DEFAULT 'RELEVANT';",
  "ALTER TABLE scanned_pages ADD COLUMN IF NOT EXISTS matched_hashtags TEXT;",
  "ALTER TABLE page_list_categories ADD COLUMN IF NOT EXISTS color VARCHAR(7);",
  "ALTER TABLE scanned_pages ADD COLUMN IF NOT EXISTS hashtag_post_count INT DEFAULT 0;",
  "ALTER TABLE scanned_pages ADD COLUMN IF NOT EXISTS phone TEXT;",
  "ALTER TABLE scanned_pages ADD COLUMN IF NOT EXISTS email VARCHAR(255);",
  "ALTER TABLE scanned_pages ADD COLUMN IF NOT EXISTS website TEXT;",
  "ALTER TABLE scanned_pages ADD COLUMN IF NOT EXISTS address TEXT;",
  "ALTER TABLE scanned_pages ADD COLUMN IF NOT EXISTS description TEXT;",
  "ALTER TABLE scanned_pages ADD COLUMN IF NOT EXISTS detail_status VARCHAR(20) DEFAULT 'NOT_SCANNED';",
  "ALTER TABLE scanned_pages ADD COLUMN IF NOT EXISTS detail_scanned_at TIMESTAMP;",
  "ALTER TABLE scanned_pages ADD COLUMN IF NOT EXISTS detail_session_id INT;",
  "ALTER TABLE page_scan_sessions ADD COLUMN IF NOT EXISTS campaign_id VARCHAR(64);",
  "ALTER TABLE page_scan_sessions ADD COLUMN IF NOT EXISTS logs TEXT;",
  "ALTER TABLE page_scan_sessions ADD COLUMN IF NOT EXISTS heartbeat_at TIMESTAMP;",
  "ALTER TABLE page_scan_sessions DROP CONSTRAINT IF EXISTS ck_page_scan_session_status;",
  "ALTER TABLE page_scan_sessions ADD CONSTRAINT ck_page_scan_session_status CHECK (status IN ('RUNNING', 'PAUSED', 'COMPLETED', 'PARTIAL', 'STOPPED', 'FAILED'));",
  """
    CREATE TABLE IF NOT EXISTS scanned_page_followers (
        id SERIAL PRIMARY KEY,
        owner_key VARCHAR(100),
        page_key VARCHAR(255) NOT NULL,
        follower_key VARCHAR(255) NOT NULL,
        follower_name VARCHAR(255),
        profile_url TEXT,
        avatar_url TEXT,
        gender VARCHAR(50),
        location TEXT,
        first_session_id INT,
        last_session_id INT,
        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        CONSTRAINT uq_scanned_page_followers_owner UNIQUE (owner_key, page_key, follower_key)
    );
    """,
  "ALTER TABLE scanned_page_followers ADD COLUMN IF NOT EXISTS last_session_id INT;",
  "ALTER TABLE scanned_page_followers ADD COLUMN IF NOT EXISTS friend_count INT;",
  "ALTER TABLE scanned_posts ADD COLUMN IF NOT EXISTS last_session_id INT;",
]
DDL_LOCK_TIMEOUT = "3s"
_RE_ADD_COLUMN = re.compile(r"ALTER TABLE (\w+) ADD COLUMN IF NOT EXISTS (\w+)", re.I)
_RE_ALTER_TYPE = re.compile(r"ALTER TABLE (\w+) ALTER COLUMN (\w+) TYPE (\w+)", re.I)
_RE_DROP_CONSTRAINT = re.compile(r"ALTER TABLE (\w+) DROP CONSTRAINT IF EXISTS (\w+)", re.I)
_RE_ADD_CHECK = re.compile(r"ALTER TABLE (\w+) ADD CONSTRAINT (\w+) CHECK", re.I)
_RE_CREATE_INDEX = re.compile(r"CREATE (?:UNIQUE )?INDEX IF NOT EXISTS (\w+)", re.I)
def _load_schema_snapshot() -> Dict[str, Any]:
  cols = db.fetch_all(
    "SELECT table_name, column_name, data_type FROM information_schema.columns "
    "WHERE table_schema = current_schema()"
  )
  idx = db.fetch_all("SELECT indexname FROM pg_indexes WHERE schemaname = current_schema()")
  cons = db.fetch_all(
    "SELECT conname, pg_get_constraintdef(c.oid) AS def FROM pg_constraint c "
    "JOIN pg_namespace n ON n.oid = c.connamespace WHERE n.nspname = current_schema()"
  )
  return {
    "columns": {(r["table_name"], r["column_name"]): r["data_type"] for r in cols},
    "indexes": {r["indexname"] for r in idx},
    "constraints": {r["conname"]: r["def"] for r in cons},
  }
def _check_values(text: str) -> set:
  return set(re.findall(r"'([A-Za-z_]+)'", text or ""))
def _pending_statements(statements: List[str], schema: Dict[str, Any]) -> List[str]:
  cols, idx, cons = schema["columns"], schema["indexes"], schema["constraints"]
  satisfied_checks = set()
  for s in statements:
    m = _RE_ADD_CHECK.search(s)
    if m and m.group(2) in cons and _check_values(cons[m.group(2)]) == _check_values(s):
      satisfied_checks.add(m.group(2))
  pending = []
  for s in statements:
    m = _RE_ADD_COLUMN.search(s)
    if m and (m.group(1), m.group(2)) in cols:
      continue
    m = _RE_ALTER_TYPE.search(s)
    if m and cols.get((m.group(1), m.group(2)), "").lower() == m.group(3).lower():
      continue
    m = _RE_DROP_CONSTRAINT.search(s) or _RE_ADD_CHECK.search(s)
    if m and m.group(2) in satisfied_checks:
      continue
    m = _RE_CREATE_INDEX.search(s)
    if m and m.group(1) in idx:
      continue
    pending.append(s)
  return pending
def _execute_ddl(statement: str) -> None:
  if not getattr(db, "_is_postgres", False):
    db.execute(statement)
    return
  with db.session() as cur:
    cur.execute(f"SET LOCAL lock_timeout = '{DDL_LOCK_TIMEOUT}'")
    cur.execute(statement)
def _mark_stale_on_init():
  try:
    from .browser_session import mark_stale_running_sessions
    ids = mark_stale_running_sessions()
    if ids:
      logger.warning(f"[Module 11 DB] Marked {len(ids)} stale RUNNING/PAUSED session(s): {ids}")
  except Exception as exc:
    logger.debug(f"[Module 11 DB] stale session cleanup: {exc}")
def init_models():
  for statement in DDL_STATEMENTS:
    try:
      if getattr(db, "_is_postgres", False):
        clean_statement = statement
      else:
        clean_statement = statement.replace(
          "SERIAL PRIMARY KEY", "INTEGER PRIMARY KEY AUTOINCREMENT"
        )
        clean_statement = clean_statement.replace(
          "BOOLEAN NOT NULL DEFAULT FALSE", "INTEGER NOT NULL DEFAULT 0"
        )
        clean_statement = clean_statement.replace(
          "BOOLEAN NOT NULL DEFAULT TRUE", "INTEGER NOT NULL DEFAULT 1"
        )
        clean_statement = clean_statement.replace(
          "BOOLEAN DEFAULT NULL", "INTEGER DEFAULT NULL"
        )
      db.execute(clean_statement)
    except Exception as exc:
      logger.warning(f"[Module 11 DB] DDL warning: {exc}")
  if getattr(db, "_is_postgres", False):
    schema = _load_schema_snapshot()
    pending = _pending_statements(MIGRATION_STATEMENTS + INDEX_STATEMENTS, schema)
    for stmt in pending:
      try:
        _execute_ddl(stmt)
      except Exception as exc:
        logger.warning(f"[Module 11 DB] Migration skipped: {exc}")
  else:
    for stmt in MIGRATION_STATEMENTS:
      stripped = stmt.strip()
      if stripped.upper().startswith("CREATE TABLE"):
        clean = stripped.replace("SERIAL PRIMARY KEY", "INTEGER PRIMARY KEY AUTOINCREMENT")
        try:
          db.execute(clean)
        except Exception as exc:
          logger.warning(f"[Module 11 DB] SQLite table skipped: {exc}")
        continue
      m = re.match(r"ALTER TABLE (\w+) ADD COLUMN IF NOT EXISTS (\w+)\s+(.+?);?$", stripped, re.I)
      if m:
        try:
          db.ensure_columns(m.group(1), [(m.group(2), m.group(3))])
        except Exception as exc:
          logger.warning(f"[Module 11 DB] SQLite column skipped: {exc}")
    for stmt in INDEX_STATEMENTS:
      try:
        db.execute(stmt)
      except Exception as exc:
        logger.warning(f"[Module 11 DB] SQLite index skipped: {exc}")
  _mark_stale_on_init()