BEGIN;
ALTER TABLE public.farm_run_history ADD COLUMN IF NOT EXISTS groups_source VARCHAR(20);
COMMIT;