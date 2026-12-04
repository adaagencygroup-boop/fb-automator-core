import os
from pathlib import Path
from dotenv import dotenv_values, load_dotenv
BASE_DIR = Path(__file__).resolve().parent.parent
BACKUP_DIR = Path(
  (os.environ.get("BACKUP_DIR") or "").strip()
  or (
    str(BASE_DIR.parent.parent / "backup")
    if BASE_DIR.parent.name == "server"
    else str(BASE_DIR / "backup")
  )
)
_ENV_CANDIDATES = [
  BASE_DIR / ".env",
  BASE_DIR.parent / ".env",
]
ENV_PATH = next((p for p in _ENV_CANDIDATES if p.exists()), BASE_DIR / ".env")
if ENV_PATH.exists():
  load_dotenv(ENV_PATH)
def _env_flag(name: str, default: bool) -> bool:
  raw = (os.environ.get(name) or "").strip().lower()
  if not raw:
    return default
  return raw in {"1", "true", "yes", "on"}
def _parse_database_url(value):
  value = (value or "").strip().strip('"').strip("'")
  if value.startswith("postgres://"):
    value = "postgresql://" + value[len("postgres://"):]
  return value if value.startswith("postgresql://") else ""
_file_database_url = _parse_database_url(
  dotenv_values(ENV_PATH).get("DATABASE_URL") if ENV_PATH.exists() else ""
)
DATABASE_URL = _parse_database_url(os.environ.get("DATABASE_URL")) or _file_database_url
if DATABASE_URL:
  os.environ["DATABASE_URL"] = DATABASE_URL
RUN_SCHEMA_MIGRATIONS = _env_flag("RUN_SCHEMA_MIGRATIONS", True)
ENGINE_HOST = os.environ.get("ENGINE_HOST", "0.0.0.0").strip()
ENGINE_PORT = int(os.environ.get("ENGINE_PORT", 28129))