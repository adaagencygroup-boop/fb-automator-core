from pathlib import Path
from core.database.connection import db
SCHEMA_PATH = (
  Path(__file__).resolve().parents[1]
  / "migrations"
  / "010_group_spam_schema.sql"
)
def _init_sqlite_models() -> None:
  db.execute(
    """
        CREATE TABLE IF NOT EXISTS group_spam_campaigns (
            campaign_id  VARCHAR(36)  PRIMARY KEY,
            owner_key    VARCHAR(100) NOT NULL,
            name         VARCHAR(255) NOT NULL,
            description  TEXT,
            action_type  VARCHAR(20)  NOT NULL,
            status       VARCHAR(20)  NOT NULL DEFAULT 'DRAFT',
            draft_config_json TEXT,
            created_at   TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at   TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT ck_group_spam_campaigns_action_type
                CHECK (action_type IN ('POST', 'COMMENT')),
            CONSTRAINT ck_group_spam_campaigns_status
                CHECK (status IN ('DRAFT', 'QUEUED', 'RUNNING', 'PAUSED', 'STOPPING', 'STOPPED', 'SCHEDULED', 'COMPLETED', 'FAILED'))
        );
        CREATE INDEX IF NOT EXISTS idx_group_spam_campaigns_owner_created
            ON group_spam_campaigns (owner_key, created_at DESC);
        CREATE TABLE IF NOT EXISTS group_spam_runs (
            run_id         VARCHAR(36)  PRIMARY KEY,
            campaign_id    VARCHAR(36)  NOT NULL
                REFERENCES group_spam_campaigns(campaign_id) ON DELETE CASCADE,
            run_number     INTEGER      NOT NULL DEFAULT 1,
            owner_key      VARCHAR(100) NOT NULL,
            campaign_name  VARCHAR(255) NOT NULL,
            action_type    VARCHAR(20)  NOT NULL,
            config_json    TEXT         NOT NULL DEFAULT '{}',
            status         VARCHAR(20)  NOT NULL DEFAULT 'FAILED',
            total_planned  INTEGER      NOT NULL DEFAULT 0,
            total_success  INTEGER      NOT NULL DEFAULT 0,
            total_failed   INTEGER      NOT NULL DEFAULT 0,
            total_skipped  INTEGER      NOT NULL DEFAULT 0,
            started_at     TEXT,
            finished_at    TEXT,
            synced_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT uq_group_spam_runs_campaign_number
                UNIQUE (campaign_id, run_number),
            CONSTRAINT ck_group_spam_runs_action_type
                CHECK (action_type IN ('POST', 'COMMENT')),
            CONSTRAINT ck_group_spam_runs_number
                CHECK (run_number >= 1),
            CONSTRAINT ck_group_spam_runs_status
                CHECK (status IN ('COMPLETED', 'FAILED')),
            CONSTRAINT ck_group_spam_runs_totals
                CHECK (
                    total_planned >= 0 AND total_success >= 0
                    AND total_failed >= 0 AND total_skipped >= 0
                    AND (total_success + total_failed + total_skipped) <= total_planned
                )
        );
        CREATE INDEX IF NOT EXISTS idx_group_spam_runs_owner_type
            ON group_spam_runs (owner_key, action_type, campaign_id);
        CREATE TABLE IF NOT EXISTS group_spam_logs (
            log_id          VARCHAR(36)  PRIMARY KEY,
            run_id          VARCHAR(36)  NOT NULL
                REFERENCES group_spam_runs(run_id) ON DELETE CASCADE,
            campaign_id     VARCHAR(36)  NOT NULL
                REFERENCES group_spam_campaigns(campaign_id) ON DELETE CASCADE,
            owner_key       VARCHAR(100) NOT NULL,
            action_type     VARCHAR(20)  NOT NULL,
            account_uid     VARCHAR(50)  NOT NULL,
            account_name    VARCHAR(255),
            group_key       VARCHAR(255) NOT NULL,
            group_name      VARCHAR(255),
            group_url       TEXT         NOT NULL,
            content         TEXT,
            status          VARCHAR(20)  NOT NULL,
            result_message  TEXT,
            error_code      VARCHAR(64),
            error_detail    TEXT,
            result_url      TEXT,
            finished_at     TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            synced_at       TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT ck_group_spam_logs_action_type
                CHECK (action_type IN ('POST', 'COMMENT')),
            CONSTRAINT ck_group_spam_logs_status
                CHECK (status IN ('SUCCESS', 'PENDING_APPROVAL', 'FAILED', 'SKIPPED', 'CANCELLED'))
        );
        CREATE INDEX IF NOT EXISTS idx_group_spam_logs_owner_finished
            ON group_spam_logs (owner_key, finished_at DESC);
        CREATE INDEX IF NOT EXISTS idx_group_spam_logs_campaign_account
            ON group_spam_logs (campaign_id, account_uid, finished_at DESC);
        CREATE INDEX IF NOT EXISTS idx_group_spam_logs_run_status
            ON group_spam_logs (run_id, status);
        CREATE INDEX IF NOT EXISTS idx_group_spam_logs_owner_group_active
            ON group_spam_logs (owner_key, group_key, finished_at DESC)
            WHERE status IN ('SUCCESS', 'PENDING_APPROVAL');
        CREATE TABLE IF NOT EXISTS group_spam_account_groups (
            id              INTEGER      PRIMARY KEY AUTOINCREMENT,
            owner_key       VARCHAR(100) NOT NULL,
            account_uid     VARCHAR(50)  NOT NULL,
            group_key       VARCHAR(255) NOT NULL,
            group_name      VARCHAR(255),
            group_url       TEXT         NOT NULL,
            status          VARCHAR(30)  NOT NULL,
            search_keyword  TEXT,
            campaign_id     VARCHAR(36)
                REFERENCES group_spam_campaigns(campaign_id) ON DELETE SET NULL,
            requested_at    TEXT,
            joined_at       TEXT,
            updated_at      TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT uq_group_spam_account_groups_owner_acc_grp
                UNIQUE (owner_key, account_uid, group_key),
            CONSTRAINT ck_group_spam_account_groups_status
                CHECK (status IN ('JOINED', 'PENDING_APPROVAL', 'LEFT', 'FAILED'))
        );
        CREATE INDEX IF NOT EXISTS idx_group_spam_account_groups_owner_acc_status
            ON group_spam_account_groups (owner_key, account_uid, status);
        """
  )
  db.ensure_columns(
    "group_spam_campaigns",
    {
      "status": "VARCHAR(20) NOT NULL DEFAULT 'DRAFT'",
      "draft_config_json": "TEXT",
    },
  )
def init_models() -> None:
  try:
    if db.is_sqlite:
      _init_sqlite_models()
    else:
      db.execute(SCHEMA_PATH.read_text(encoding="utf-8"))
  except Exception as exc:
    raise RuntimeError(f"Module 7 database initialization failed: {exc}") from exc
  from .services.campaign import campaign_manager
  campaign_manager.recover_scheduled_runs()