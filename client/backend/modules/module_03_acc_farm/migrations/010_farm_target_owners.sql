BEGIN;
CREATE TABLE IF NOT EXISTS public.farm_target_owners (
  id SERIAL PRIMARY KEY,
  scope VARCHAR(120) NOT NULL,
  kind VARCHAR(10) NOT NULL,
  target_key VARCHAR(255) NOT NULL,
  fb_uid VARCHAR(50) NOT NULL,
  status VARCHAR(20) NOT NULL,
  name VARCHAR(150),
  url VARCHAR(500),
  created_at TIMESTAMP NOT NULL,
  updated_at TIMESTAMP NOT NULL,
  UNIQUE (scope, target_key)
);
ALTER TABLE public.farm_target_owners ENABLE ROW LEVEL SECURITY;
COMMIT;