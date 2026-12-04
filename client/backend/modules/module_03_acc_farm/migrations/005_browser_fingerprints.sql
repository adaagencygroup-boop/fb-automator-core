BEGIN;
CREATE TABLE IF NOT EXISTS public.browser_fingerprints (
  uid VARCHAR(50) PRIMARY KEY,
  mode VARCHAR(10) NOT NULL,
  canvas_seed INT,
  created_at TIMESTAMP NOT NULL
);
INSERT INTO public.browser_fingerprints (uid, mode, canvas_seed, created_at)
SELECT uid, mode, canvas_seed, created_at FROM public.farm_browser_fingerprints
ON CONFLICT (uid) DO NOTHING;
ALTER TABLE public.browser_fingerprints ENABLE ROW LEVEL SECURITY;
COMMIT;