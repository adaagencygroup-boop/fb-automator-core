import json
from core.database.connection import db
from config.constants import BASE_DIR
DDL_STATEMENTS = [
  """
    CREATE TABLE IF NOT EXISTS pages (
        id SERIAL PRIMARY KEY,
        account_uid VARCHAR(100),
        page_id VARCHAR(100) NOT NULL UNIQUE,
        page_name VARCHAR(255) NOT NULL,
        access_token TEXT NOT NULL,
        category VARCHAR(100),
        status VARCHAR(50) DEFAULT 'ACTIVE',
        ai_keyword TEXT,
        tiktok_keyword TEXT,
        youtube_keyword TEXT,
        youtube_url TEXT,
        prompt_template TEXT,
        reels_folder TEXT,
        video_folder TEXT,
        auto_ai_enabled BOOLEAN DEFAULT TRUE,
        auto_reels_enabled BOOLEAN DEFAULT TRUE,
        auto_video_enabled BOOLEAN DEFAULT FALSE,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS posting_history (
        id SERIAL PRIMARY KEY,
        page_id VARCHAR(100),
        account_uid VARCHAR(100),
        group_id VARCHAR(100),
        post_id VARCHAR(100),
        post_type VARCHAR(50) NOT NULL,
        title TEXT,
        caption TEXT,
        post_url TEXT,
        media_path TEXT,
        status VARCHAR(50) DEFAULT 'SUCCESS',
        error_message TEXT,
        posted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS posting_progress (
        id SERIAL PRIMARY KEY,
        page_id VARCHAR(100) NOT NULL,
        post_type VARCHAR(50) NOT NULL,
        last_folder_index INT DEFAULT 0,
        last_video_id VARCHAR(255),
        last_object_path TEXT,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        CONSTRAINT unique_page_post_type UNIQUE (page_id, post_type)
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS downloaded_videos (
        id SERIAL PRIMARY KEY,
        page_id VARCHAR(100) NOT NULL,
        video_id VARCHAR(255) NOT NULL,
        source VARCHAR(50) NOT NULL DEFAULT 'TIKTOK',
        title TEXT,
        caption TEXT,
        object_path TEXT,
        link TEXT,
        downloaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        CONSTRAINT unique_page_source_video UNIQUE (page_id, source, video_id)
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS download_logs (
        id SERIAL PRIMARY KEY,
        page_id VARCHAR(100) NOT NULL,
        source VARCHAR(20) NOT NULL,
        video_id VARCHAR(255),
        title TEXT,
        object_path TEXT,
        status VARCHAR(20) NOT NULL,
        error_message TEXT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS page_jobs (
        id SERIAL PRIMARY KEY,
        job_type VARCHAR(20) NOT NULL,
        account_uid VARCHAR(100),
        status VARCHAR(20) NOT NULL DEFAULT 'PENDING',
        config JSONB NOT NULL DEFAULT '{}'::jsonb,
        started_at TIMESTAMP,
        finished_at TIMESTAMP,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS page_job_items (
        id SERIAL PRIMARY KEY,
        job_id INTEGER NOT NULL REFERENCES page_jobs(id) ON DELETE CASCADE,
        page_id VARCHAR(100) NOT NULL,
        status VARCHAR(20) NOT NULL DEFAULT 'PENDING',
        message TEXT,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        CONSTRAINT unique_job_page UNIQUE (job_id, page_id)
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS ai_page_scans (
        owner_username VARCHAR(100) NOT NULL DEFAULT '',
        account_uid VARCHAR(100) NOT NULL,
        page_count INT NOT NULL DEFAULT 0,
        scanned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (owner_username, account_uid)
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS ai_managed_pages (
        id SERIAL PRIMARY KEY,
        owner_username VARCHAR(100) NOT NULL DEFAULT '',
        account_uid VARCHAR(100) NOT NULL,
        page_key VARCHAR(200) NOT NULL,
        page_name VARCHAR(255) NOT NULL,
        page_url TEXT,
        category VARCHAR(200) DEFAULT '',
        avatar_url TEXT DEFAULT '',
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        CONSTRAINT uq_ai_managed_page UNIQUE (owner_username, account_uid, page_key)
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS ai_post_settings (
        owner_username VARCHAR(100) PRIMARY KEY,
        gemini_key TEXT NOT NULL DEFAULT '',
        pixabay_key TEXT NOT NULL DEFAULT '',
        model_name VARCHAR(100) NOT NULL DEFAULT 'gemini-3-flash-preview',
        prompt TEXT NOT NULL DEFAULT '',
        schedule_enabled BOOLEAN NOT NULL DEFAULT FALSE,
        schedule_times TEXT NOT NULL DEFAULT '',
        sleep_min INT NOT NULL DEFAULT 600,
        sleep_max INT NOT NULL DEFAULT 900,
        keywords_json TEXT NOT NULL DEFAULT '{}',
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS ai_page_avatars (
        owner_username VARCHAR(100) NOT NULL,
        page_key VARCHAR(200) NOT NULL,
        avatar_url TEXT NOT NULL,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (owner_username, page_key)
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS posting_schedules (
        id SERIAL PRIMARY KEY,
        page_id VARCHAR(100),
        schedule_type VARCHAR(50),
        scheduled_times VARCHAR(255),
        is_active BOOLEAN DEFAULT TRUE,
        last_run_date VARCHAR(50),
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """,
]
COLUMN_MIGRATIONS = [
  "ALTER TABLE ai_managed_pages ADD COLUMN IF NOT EXISTS avatar_url TEXT DEFAULT ''",
  "ALTER TABLE pages ADD COLUMN IF NOT EXISTS account_uid VARCHAR(100)",
  "ALTER TABLE pages ADD COLUMN IF NOT EXISTS ai_keyword TEXT",
  "ALTER TABLE pages ADD COLUMN IF NOT EXISTS tiktok_keyword TEXT",
  "ALTER TABLE pages ADD COLUMN IF NOT EXISTS tiktok_url TEXT",
  "ALTER TABLE pages ADD COLUMN IF NOT EXISTS youtube_keyword TEXT",
  "ALTER TABLE pages ADD COLUMN IF NOT EXISTS youtube_url TEXT",
  "ALTER TABLE posting_history ADD COLUMN IF NOT EXISTS account_uid VARCHAR(100)",
  "ALTER TABLE posting_history ADD COLUMN IF NOT EXISTS group_id VARCHAR(100)",
  "ALTER TABLE posting_history ADD COLUMN IF NOT EXISTS error_message TEXT",
  "ALTER TABLE posting_progress ADD COLUMN IF NOT EXISTS last_video_id VARCHAR(255)",
  "ALTER TABLE posting_progress ADD COLUMN IF NOT EXISTS last_object_path TEXT",
  "ALTER TABLE downloaded_videos ADD COLUMN IF NOT EXISTS object_path TEXT",
  "ALTER TABLE downloaded_videos ALTER COLUMN source SET DEFAULT 'TIKTOK'",
]
INDEX_STATEMENTS = [
  "CREATE INDEX IF NOT EXISTS idx_pages_account_uid ON pages (account_uid)",
  "CREATE INDEX IF NOT EXISTS idx_pages_status ON pages (status)",
  "CREATE INDEX IF NOT EXISTS idx_pages_name_lower ON pages (lower(page_name))",
  "CREATE INDEX IF NOT EXISTS idx_posting_history_posted_at ON posting_history (posted_at)",
  "CREATE INDEX IF NOT EXISTS idx_posting_history_page_type ON posting_history (page_id, post_type)",
  "CREATE INDEX IF NOT EXISTS idx_download_logs_created ON download_logs (created_at)",
  "CREATE INDEX IF NOT EXISTS idx_download_logs_source_page ON download_logs (source, page_id)",
  "CREATE INDEX IF NOT EXISTS idx_page_jobs_type_status ON page_jobs (job_type, status)",
  "CREATE INDEX IF NOT EXISTS idx_page_job_items_job ON page_job_items (job_id)",
  "CREATE INDEX IF NOT EXISTS idx_ai_managed_pages_owner_uid ON ai_managed_pages (owner_username, account_uid)",
]
def _init_sqlite_models():
  for stmt in DDL_STATEMENTS:
    db.execute(stmt)
  db.ensure_columns(
    "pages",
    [
      ("account_uid", "VARCHAR(100)"),
      ("user_id", "VARCHAR(100)"),
      ("ai_keyword", "TEXT"),
      ("tiktok_keyword", "TEXT"),
      ("tiktok_url", "TEXT"),
      ("youtube_keyword", "TEXT"),
      ("youtube_url", "TEXT"),
      ("token_metadata", "TEXT"),
      ("web_connection_id", "INTEGER"),
    ],
  )
  db.ensure_columns("ai_managed_pages", [("avatar_url", "TEXT DEFAULT ''")])
  db.ensure_columns(
    "posting_history",
    [("account_uid", "VARCHAR(100)"), ("group_id", "VARCHAR(100)"), ("error_message", "TEXT"), ("user_id", "VARCHAR(100)")],
  )
  db.ensure_columns(
    "posting_progress",
    [("last_video_id", "VARCHAR(255)"), ("last_object_path", "TEXT"), ("user_id", "VARCHAR(100)")],
  )
  db.ensure_columns("downloaded_videos", [("object_path", "TEXT"), ("user_id", "VARCHAR(100)")])
  db.ensure_columns("download_logs", [("user_id", "VARCHAR(100)")])
  db.ensure_columns("posting_schedules", [("user_id", "VARCHAR(100)")])
  db.ensure_columns("page_jobs", [("user_id", "VARCHAR(100)")])
  db.ensure_columns("page_job_items", [("user_id", "VARCHAR(100)")])
  db.execute("""CREATE TABLE IF NOT EXISTS meta_account_connections (
        user_id VARCHAR(100) NOT NULL, account_uid VARCHAR(100) NOT NULL,
        app_id VARCHAR(100) NOT NULL, app_scoped_user_id VARCHAR(100) NOT NULL,
        facebook_name TEXT NOT NULL, token_metadata TEXT NOT NULL,
        updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        PRIMARY KEY (user_id, account_uid, app_id),
        UNIQUE (user_id, app_id, app_scoped_user_id)
    )""")
  db.execute("""CREATE TABLE IF NOT EXISTS meta_oauth_states (
        state_hash TEXT PRIMARY KEY, user_id VARCHAR(100) NOT NULL,
        account_uid VARCHAR(100), app_id VARCHAR(100) NOT NULL,
        flow VARCHAR(20) NOT NULL, job_id TEXT,
        expires_at TIMESTAMP NOT NULL, consumed_at TIMESTAMP
    )""")
  db.execute("""CREATE TABLE IF NOT EXISTS meta_web_connections (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id VARCHAR(100) NOT NULL,
        app_id VARCHAR(100) NOT NULL, app_scoped_user_id VARCHAR(100) NOT NULL,
        facebook_name TEXT NOT NULL, user_access_token TEXT NOT NULL,
        token_metadata TEXT NOT NULL, created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE (user_id, app_id, app_scoped_user_id), UNIQUE (user_id, id)
    )""")
  for stmt in INDEX_STATEMENTS:
    db.execute(stmt)
  db.execute("CREATE INDEX IF NOT EXISTS idx_pages_web_connection ON pages (user_id, web_connection_id)")
  db.execute("CREATE TABLE IF NOT EXISTS module5_migrations (version TEXT PRIMARY KEY)")
  db.execute("INSERT INTO module5_migrations VALUES ('meta_owner_v1') ON CONFLICT DO NOTHING")
  db.execute("INSERT INTO module5_migrations VALUES ('meta_web_v2') ON CONFLICT DO NOTHING")
def init_models():
  if not db.is_postgres:
    _init_sqlite_models()
    return
  for stmt in DDL_STATEMENTS + COLUMN_MIGRATIONS + INDEX_STATEMENTS:
    db.execute(stmt)
  db.execute("UPDATE downloaded_videos SET source = 'TIKTOK' WHERE source IS NULL")
  db.execute("ALTER TABLE downloaded_videos ALTER COLUMN source SET NOT NULL")
  db.execute("UPDATE downloaded_videos SET object_path = link WHERE object_path IS NULL AND link IS NOT NULL")
  db.execute("""
      DO $$
      BEGIN
        IF NOT EXISTS (
          SELECT 1 FROM pg_constraint WHERE conname = 'unique_page_source_video'
        ) THEN
          ALTER TABLE downloaded_videos DROP CONSTRAINT IF EXISTS unique_page_video;
          ALTER TABLE downloaded_videos ADD CONSTRAINT unique_page_source_video UNIQUE (page_id, source, video_id);
        END IF;
      END $$;
    """)
  db.execute("CREATE TABLE IF NOT EXISTS module5_migrations (version TEXT PRIMARY KEY)")
  migrated = db.fetch_one("SELECT version FROM module5_migrations WHERE version = 'meta_owner_v1'")
  if not migrated:
    _migrate_pages_data()
    _migrate_posting_progress()
  from .meta_migration import migrate_meta_owners
  migrate_meta_owners()
  from .meta_web_migration import migrate_meta_web
  migrate_meta_web()
def _migrate_pages_data():
  count_res = db.fetch_one("SELECT COUNT(*) AS c FROM pages")
  if count_res and count_res.get("c", 0) > 0:
    return
  json_file = BASE_DIR / "modules" / "module_05_page_manager" / "pages_data.json"
  if not json_file.exists():
    return
  with open(json_file, "r", encoding="utf-8") as handle:
    pages_list = json.load(handle)
  if not isinstance(pages_list, list):
    return
  inserted = 0
  for page in pages_list:
    page_id = str(page.get("id") or "").strip()
    if not page_id:
      continue
    db.execute(
      """
            INSERT INTO pages (
                page_id, page_name, access_token, reels_folder, video_folder, prompt_template, status
            )
            VALUES (?, ?, ?, ?, ?, ?, 'ACTIVE')
            ON CONFLICT (page_id) DO NOTHING
            """,
      (
        page_id,
        str(page.get("name") or page_id).strip(),
        str(page.get("access_token") or "").strip(),
        str(page.get("reels_folder") or "").strip() or None,
        str(page.get("video_folder") or "").strip() or None,
        str(page.get("prompt") or "").strip() or None,
      ),
    )
    inserted += 1
  print(f"[Module 5] Migrated {inserted} pages from pages_data.json.")
def _migrate_posting_progress():
  count_res = db.fetch_one("SELECT COUNT(*) AS c FROM posting_progress")
  if count_res and count_res.get("c", 0) > 0:
    return
  json_file = BASE_DIR / "modules" / "module_05_page_manager" / "posting_progress.json"
  if not json_file.exists():
    return
  with open(json_file, "r", encoding="utf-8") as handle:
    progress_data = json.load(handle)
  if not isinstance(progress_data, dict):
    return
  valid_pages = {row["page_id"] for row in db.fetch_all("SELECT page_id FROM pages")}
  count = 0
  for key, value in progress_data.items():
    if "_video" in key:
      page_id = key.replace("_video", "").strip()
      post_type = "VIDEO"
    elif "_reel" in key:
      page_id = key.replace("_reel", "").strip()
      post_type = "REEL"
    else:
      page_id = key
      post_type = "REEL"
    if page_id not in valid_pages:
      continue
    folder_index = int(value.get("last_posted_folder", 0)) if isinstance(value, dict) else int(value)
    db.execute(
      """
            INSERT INTO posting_progress (page_id, post_type, last_folder_index)
            VALUES (?, ?, ?)
            ON CONFLICT (page_id, post_type) DO UPDATE SET last_folder_index = EXCLUDED.last_folder_index
            """,
      (page_id, post_type, folder_index),
    )
    count += 1
  print(f"[Module 5] Migrated {count} posting_progress rows from JSON.")