-- Module 7 per-account Facebook group membership history.

BEGIN;

CREATE TABLE IF NOT EXISTS public.module7_account_groups (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner_key VARCHAR(100) NOT NULL,
    account_uid VARCHAR(50) NOT NULL,
    group_key VARCHAR(255) NOT NULL,
    group_name VARCHAR(255),
    group_url TEXT NOT NULL,
    status VARCHAR(30) NOT NULL,
    search_keyword TEXT,
    campaign_id VARCHAR(36),
    requested_at TIMESTAMP WITHOUT TIME ZONE,
    joined_at TIMESTAMP WITHOUT TIME ZONE,
    updated_at TIMESTAMP WITHOUT TIME ZONE NOT NULL
        DEFAULT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'),

    CONSTRAINT uq_module7_account_groups_owner_account_group
        UNIQUE (owner_key, account_uid, group_key),
    CONSTRAINT ck_module7_account_groups_status
        CHECK (status IN ('JOINED', 'PENDING_APPROVAL', 'LEFT', 'FAILED'))
);

DO $$
DECLARE
    col_default TEXT;
    col_identity TEXT;
    col_nullable TEXT;
    next_id BIGINT;
BEGIN
    SELECT column_default, is_identity, is_nullable
    INTO col_default, col_identity, col_nullable
    FROM information_schema.columns
    WHERE table_schema = 'public'
      AND table_name = 'module7_account_groups'
      AND column_name = 'id';

    IF FOUND AND col_default IS NULL AND COALESCE(col_identity, 'NO') <> 'YES' THEN
        IF col_nullable = 'YES' THEN
            ALTER TABLE public.module7_account_groups ALTER COLUMN id SET NOT NULL;
        END IF;
        SELECT COALESCE(MAX(id), 0) + 1 INTO next_id FROM public.module7_account_groups;
        EXECUTE 'ALTER TABLE public.module7_account_groups ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (RESTART WITH ' || next_id || ')';
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_module7_account_groups_account_status
    ON public.module7_account_groups (owner_key, account_uid, status);
CREATE INDEX IF NOT EXISTS idx_module7_account_groups_group
    ON public.module7_account_groups (owner_key, group_key);

ALTER TABLE public.module7_account_groups ENABLE ROW LEVEL SECURITY;

COMMENT ON TABLE public.module7_account_groups IS
    'Module 7 Facebook group membership state per account, including the search keyword when available.';

COMMIT;
