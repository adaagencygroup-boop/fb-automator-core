import os
from enum import Enum
from pathlib import Path
from dotenv import dotenv_values, load_dotenv
from config.paths import runtime_root
import sys
if getattr(sys, "frozen", False):
  BASE_DIR = runtime_root()
  BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR))
else:
  BASE_DIR = Path(__file__).resolve().parent.parent
  BUNDLE_DIR = BASE_DIR
DATA_DIR = BASE_DIR / "data"
LOGS_DIR = BASE_DIR / "logs"
DOWNLOADS_DIR = BASE_DIR / "downloads"
UPLOADS_DIR = BASE_DIR / "uploads"
TIKTOK_CONFIG_PATH = DATA_DIR / "tiktok_config.json"
TIKTOK_CONFIG_INI_PATH = DATA_DIR / "tiktok_config.ini"
TIKTOK_SESSION_PATH = DATA_DIR / "tiktok_session.json"
YOUTUBE_CONFIG_PATH = DATA_DIR / "youtube_config.json"
YOUTUBE_CONFIG_INI_PATH = DATA_DIR / "youtube_config.ini"
_ENV_CANDIDATES = [
  BASE_DIR / ".env",
  BUNDLE_DIR / ".env",
  Path.cwd() / ".env",
]
ENV_PATH = next((p for p in _ENV_CANDIDATES if p.exists()), BASE_DIR / ".env")
if ENV_PATH.exists():
  load_dotenv(ENV_PATH)
else:
  load_dotenv()
DATA_DIR.mkdir(parents=True, exist_ok=True)
LOGS_DIR.mkdir(parents=True, exist_ok=True)
DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "fb_automator.db"
CONFIG_PATH = DATA_DIR / "config.json"
KEYS_PATH = DATA_DIR / "keys.txt"
PROXIES_PATH = DATA_DIR / "proxies.txt"
def _postgres_url(value):
  """Chỉ nhận DSN libpq. URL prisma+postgres của IDE không dùng được với psycopg2."""
  value = (value or "").strip().strip('"').strip("'")
  if value.startswith("postgres://"):
    value = "postgresql://" + value[len("postgres://"):]
  return value if value.startswith("postgresql://") else ""
_file_database_url = _postgres_url(
  dotenv_values(ENV_PATH).get("DATABASE_URL") if ENV_PATH.exists() else ""
)
DATABASE_URL = _postgres_url(os.environ.get("DATABASE_URL")) or _file_database_url
if DATABASE_URL:
  os.environ["DATABASE_URL"] = DATABASE_URL
ENGINE_HOST = os.environ.get("ENGINE_HOST", "127.0.0.1").strip()
ENGINE_PORT = int(os.environ.get("ENGINE_PORT", 28129))
IS_DESKTOP_BUILD = bool(getattr(sys, "frozen", False))
def _env_flag(name: str, default: bool) -> bool:
  raw = (os.environ.get(name) or "").strip().lower()
  if not raw:
    return default
  return raw in {"1", "true", "yes", "on"}
# Server (Docker) mặc định bật; bản .exe mặc định tắt: chỉ server được đổi schema
# và chạy việc nền dùng secret của Meta (đồng bộ webhook).
RUN_SCHEMA_MIGRATIONS = _env_flag("RUN_SCHEMA_MIGRATIONS", not IS_DESKTOP_BUILD)
RUN_SERVER_WORKERS = _env_flag("RUN_SERVER_WORKERS", not IS_DESKTOP_BUILD)
class AccountStatus(str, Enum):
  NEW = "NEW"
  LIVE = "LIVE"
  DIE = "DIE"
  CHECKPOINT = "CHECKPOINT"
  RESTRICTED = "RESTRICTED"
class ProxyStatus(str, Enum):
  ACTIVE = "ACTIVE"
  DEAD = "DEAD"
  SLOW = "SLOW"
  UNCHECKED = "UNCHECKED"
class TaskStatus(str, Enum):
  IDLE = "IDLE"
  RUNNING = "RUNNING"
  PAUSED = "PAUSED"
  COMPLETED = "COMPLETED"
  FAILED = "FAILED"
class LogLevel(str, Enum):
  INFO = "INFO"
  SUCCESS = "SUCCESS"
  WARNING = "WARNING"
  ERROR = "ERROR"
  DEBUG = "DEBUG"