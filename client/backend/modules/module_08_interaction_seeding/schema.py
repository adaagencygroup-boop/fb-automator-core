from core.database.connection import db
DDL_STATEMENTS = [
  """
    CREATE TABLE IF NOT EXISTS seeding_targets (
        id SERIAL PRIMARY KEY,
        target_type VARCHAR(20) NOT NULL,
        fb_id VARCHAR(100) NOT NULL,
        url TEXT NOT NULL,
        display_name VARCHAR(255),
        created_by INT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """,
  "DROP INDEX IF EXISTS uq_seeding_targets_user;",
  """
    CREATE TABLE IF NOT EXISTS seeding_campaigns (
        id SERIAL PRIMARY KEY,
        campaign_type VARCHAR(20) NOT NULL,
        actions VARCHAR(100) NOT NULL,
        reactions VARCHAR(100),
        account_count INT NOT NULL,
        delay_seconds_min INT DEFAULT 30,
        delay_seconds_max INT DEFAULT 60,
        status VARCHAR(20) DEFAULT 'PENDING',
        total_planned INT DEFAULT 0,
        total_success INT DEFAULT 0,
        total_failed INT DEFAULT 0,
        created_by INT,
        started_at TIMESTAMP,
        finished_at TIMESTAMP,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS seeding_campaign_targets (
        id SERIAL PRIMARY KEY,
        campaign_id INT NOT NULL REFERENCES seeding_campaigns(id) ON DELETE CASCADE,
        target_id INT NOT NULL REFERENCES seeding_targets(id),
        note TEXT,
        source VARCHAR(10) DEFAULT 'MANUAL',
        planned_count INT DEFAULT 0,
        success_count INT DEFAULT 0,
        failed_count INT DEFAULT 0,
        CONSTRAINT unique_campaign_target UNIQUE (campaign_id, target_id)
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS seeding_comments (
        id SERIAL PRIMARY KEY,
        campaign_id INT REFERENCES seeding_campaigns(id) ON DELETE CASCADE,
        created_by INT,
        content TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """,
  """
    CREATE TABLE IF NOT EXISTS seeding_tasks (
        id SERIAL PRIMARY KEY,
        campaign_id INT NOT NULL REFERENCES seeding_campaigns(id) ON DELETE CASCADE,
        campaign_target_id INT NOT NULL REFERENCES seeding_campaign_targets(id) ON DELETE CASCADE,
        target_id INT NOT NULL REFERENCES seeding_targets(id),
        account_uid VARCHAR(100) NOT NULL,
        action VARCHAR(20) NOT NULL,
        reaction VARCHAR(10),
        comment_id INT REFERENCES seeding_comments(id) ON DELETE SET NULL,
        status VARCHAR(20) DEFAULT 'PENDING',
        error_message TEXT,
        scheduled_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        started_at TIMESTAMP,
        finished_at TIMESTAMP,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    );
    """,
  "CREATE INDEX IF NOT EXISTS idx_seeding_tasks_queue ON seeding_tasks (status, scheduled_at);",
  "CREATE INDEX IF NOT EXISTS idx_seeding_tasks_campaign ON seeding_tasks (campaign_id, status);",
  "CREATE INDEX IF NOT EXISTS idx_seeding_tasks_account ON seeding_tasks (account_uid, finished_at);",
  """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_seeding_tasks_once
    ON seeding_tasks (account_uid, target_id, action)
    WHERE status IN ('PENDING', 'RUNNING', 'SUCCESS');
    """,
  "CREATE INDEX IF NOT EXISTS idx_seeding_campaigns_history ON seeding_campaigns (campaign_type, created_at);",
  "CREATE INDEX IF NOT EXISTS idx_seeding_campaign_targets_target ON seeding_campaign_targets (target_id);",
]
def init_models():
  for stmt in DDL_STATEMENTS:
    try:
      if not db._is_postgres:
        clean_stmt = stmt.replace("SERIAL PRIMARY KEY", "INTEGER PRIMARY KEY AUTOINCREMENT")
      else:
        clean_stmt = stmt
      db.execute(clean_stmt)
    except Exception as e:
      raise RuntimeError(f"Không khởi tạo được schema Module 8: {e}") from e