BEGIN;
ALTER TABLE public.post_settings ADD COLUMN IF NOT EXISTS gemini_api_keys_enc BYTEA;
COMMIT;