BEGIN;
ALTER TABLE public.farm_run_history ADD COLUMN IF NOT EXISTS newsfeed_reactions INT DEFAULT 0;
ALTER TABLE public.farm_run_history ADD COLUMN IF NOT EXISTS watch_reactions INT DEFAULT 0;
ALTER TABLE public.farm_run_history ADD COLUMN IF NOT EXISTS story_frames INT DEFAULT 0;
ALTER TABLE public.farm_run_history ADD COLUMN IF NOT EXISTS story_seconds INT DEFAULT 0;
ALTER TABLE public.farm_run_history ADD COLUMN IF NOT EXISTS story_reactions INT DEFAULT 0;
COMMIT;