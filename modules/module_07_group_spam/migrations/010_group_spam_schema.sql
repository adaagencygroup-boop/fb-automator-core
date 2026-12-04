-- Module 7: Clean, planner-optimized PostgreSQL schema for Group Spam.
-- Idempotent bootstrap DDL (safe to run on every backend startup).

CREATE TABLE IF NOT EXISTS public.group_spam_campaigns (
    campaign_id  VARCHAR(36)  PRIMARY KEY,
    owner_key    VARCHAR(100) NOT NULL,
    name         VARCHAR(255) NOT NULL,
    description  TEXT,
    action_type  VARCHAR(20)  NOT NULL,
    status       VARCHAR(20)  NOT NULL DEFAULT 'DRAFT',
    draft_config_json JSONB,
    created_at   TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at   TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT ck_group_spam_campaigns_action_type
        CHECK (action_type IN ('POST', 'COMMENT'))
);

ALTER TABLE public.group_spam_campaigns
    ADD COLUMN IF NOT EXISTS status VARCHAR(20) NOT NULL DEFAULT 'DRAFT';

ALTER TABLE public.group_spam_campaigns
    ADD COLUMN IF NOT EXISTS draft_config_json JSONB;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'ck_group_spam_campaigns_status'
    ) THEN
        ALTER TABLE public.group_spam_campaigns
            ADD CONSTRAINT ck_group_spam_campaigns_status
            CHECK (status IN ('DRAFT', 'QUEUED', 'RUNNING', 'PAUSED', 'STOPPING', 'STOPPED', 'SCHEDULED', 'COMPLETED', 'FAILED'));
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_group_spam_campaigns_owner_created
    ON public.group_spam_campaigns (owner_key, created_at DESC);

ALTER TABLE public.group_spam_campaigns DISABLE ROW LEVEL SECURITY;


CREATE TABLE IF NOT EXISTS public.group_spam_runs (
    run_id         VARCHAR(36)  PRIMARY KEY,
    campaign_id    VARCHAR(36)  NOT NULL
        REFERENCES public.group_spam_campaigns(campaign_id) ON DELETE CASCADE,
    run_number     INTEGER      NOT NULL DEFAULT 1,
    owner_key      VARCHAR(100) NOT NULL,
    campaign_name  VARCHAR(255) NOT NULL,
    action_type    VARCHAR(20)  NOT NULL,
    config_json    JSONB        NOT NULL DEFAULT '{}'::jsonb,
    status         VARCHAR(20)  NOT NULL DEFAULT 'FAILED',
    total_planned  INTEGER      NOT NULL DEFAULT 0,
    total_success  INTEGER      NOT NULL DEFAULT 0,
    total_failed   INTEGER      NOT NULL DEFAULT 0,
    total_skipped  INTEGER      NOT NULL DEFAULT 0,
    started_at     TIMESTAMPTZ,
    finished_at    TIMESTAMPTZ,
    synced_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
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
) WITH (fillfactor = 85);

CREATE INDEX IF NOT EXISTS idx_group_spam_runs_owner_type
    ON public.group_spam_runs (owner_key, action_type, campaign_id);

UPDATE public.group_spam_campaigns c
SET status = COALESCE((
    SELECT r.status
    FROM public.group_spam_runs r
    WHERE r.campaign_id = c.campaign_id
    ORDER BY r.run_number DESC
    LIMIT 1
), 'DRAFT')
WHERE c.status = 'DRAFT'
  AND EXISTS (
      SELECT 1 FROM public.group_spam_runs r WHERE r.campaign_id = c.campaign_id
  );

ALTER TABLE public.group_spam_runs DISABLE ROW LEVEL SECURITY;


CREATE TABLE IF NOT EXISTS public.group_spam_logs (
    log_id          VARCHAR(36)  PRIMARY KEY,
    run_id          VARCHAR(36)  NOT NULL
        REFERENCES public.group_spam_runs(run_id) ON DELETE CASCADE,
    campaign_id     VARCHAR(36)  NOT NULL
        REFERENCES public.group_spam_campaigns(campaign_id) ON DELETE CASCADE,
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
    finished_at     TIMESTAMPTZ  NOT NULL DEFAULT now(),
    synced_at       TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT ck_group_spam_logs_action_type
        CHECK (action_type IN ('POST', 'COMMENT')),
    CONSTRAINT ck_group_spam_logs_status
        CHECK (status IN ('SUCCESS', 'PENDING_APPROVAL', 'FAILED', 'SKIPPED', 'CANCELLED'))
);

CREATE INDEX IF NOT EXISTS idx_group_spam_logs_owner_finished
    ON public.group_spam_logs (owner_key, finished_at DESC);

CREATE INDEX IF NOT EXISTS idx_group_spam_logs_campaign_account
    ON public.group_spam_logs (campaign_id, account_uid, finished_at DESC);

CREATE INDEX IF NOT EXISTS idx_group_spam_logs_run_status
    ON public.group_spam_logs (run_id, status);

CREATE INDEX IF NOT EXISTS idx_group_spam_logs_owner_group_active
    ON public.group_spam_logs (owner_key, group_key, finished_at DESC)
    WHERE status IN ('SUCCESS', 'PENDING_APPROVAL');

ALTER TABLE public.group_spam_logs DISABLE ROW LEVEL SECURITY;


CREATE TABLE IF NOT EXISTS public.group_spam_account_groups (
    id              BIGINT       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner_key       VARCHAR(100) NOT NULL,
    account_uid     VARCHAR(50)  NOT NULL,
    group_key       VARCHAR(255) NOT NULL,
    group_name      VARCHAR(255),
    group_url       TEXT         NOT NULL,
    status          VARCHAR(30)  NOT NULL,
    search_keyword  TEXT,
    campaign_id     VARCHAR(36)
        REFERENCES public.group_spam_campaigns(campaign_id) ON DELETE SET NULL,
    requested_at    TIMESTAMPTZ,
    joined_at       TIMESTAMPTZ,
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    CONSTRAINT uq_group_spam_account_groups_owner_acc_grp
        UNIQUE (owner_key, account_uid, group_key),
    CONSTRAINT ck_group_spam_account_groups_status
        CHECK (status IN ('JOINED', 'PENDING_APPROVAL', 'LEFT', 'FAILED'))
);

CREATE INDEX IF NOT EXISTS idx_group_spam_account_groups_owner_acc_status
    ON public.group_spam_account_groups (owner_key, account_uid, status);

ALTER TABLE public.group_spam_account_groups DISABLE ROW LEVEL SECURITY;
