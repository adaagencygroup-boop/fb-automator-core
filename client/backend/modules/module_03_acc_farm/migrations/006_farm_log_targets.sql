BEGIN;
ALTER TABLE public.farm_interaction_logs ADD COLUMN IF NOT EXISTS targets TEXT;
COMMIT;