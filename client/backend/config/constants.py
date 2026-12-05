import os
from enum import Enum
from pathlib import Path
from dotenv import dotenv_values, load_dotenv
from config.paths import runtime_root
import sys
if getattr(sys, "frozen", False):
  BASE_DIR = runtime_root()
  BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR))
  _USER_ROOT = (
    Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "FBAutomator"
    if sys.platform == "win32"
    else BASE_DIR
  )
else:
  BASE_DIR = Path(__file__).resolve().parent.parent
  BUNDLE_DIR = BASE_DIR
  _USER_ROOT = BASE_DIR
DATA_DIR = _USER_ROOT / "data"
LOGS_DIR = _USER_ROOT / "logs"
DOWNLOADS_DIR = _USER_ROOT / "downloads"
UPLOADS_DIR = _USER_ROOT / "uploads"
TIKTOK_CONFIG_PATH = DATA_DIR / "tiktok_config.json"
TIKTOK_CONFIG_INI_PATH = DATA_DIR / "tiktok_config.ini"
TIKTOK_SESSION_PATH = DATA_DIR / "tiktok_session.json"
YOUTUBE_CONFIG_PATH = DATA_DIR / "youtube_config.json"
YOUTUBE_CONFIG_INI_PATH = DATA_DIR / "youtube_config.ini"
_ENV_CANDIDATES = [
  BASE_DIR / ".env",
  BASE_DIR / ".env.desktop",
  BASE_DIR.parent / ".env",
  BUNDLE_DIR / ".env",
  BUNDLE_DIR / ".env.desktop",
  BUNDLE_DIR / ".env" / ".env.desktop",
]
ENV_PATH = next((p for p in _ENV_CANDIDATES if p.is_file()), BASE_DIR / ".env")
if ENV_PATH.is_file():
  load_dotenv(ENV_PATH)
DATA_DIR.mkdir(parents=True, exist_ok=True)
LOGS_DIR.mkdir(parents=True, exist_ok=True)
DOWNLOADS_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "fb_automator.db"
CONFIG_PATH = DATA_DIR / "config.json"
KEYS_PATH = DATA_DIR / "keys.txt"
PROXIES_PATH = DATA_DIR / "proxies.txt"
def _env_flag(name: str, default: bool) -> bool:
  raw = (os.environ.get(name) or "").strip().lower()
  if not raw:
    return default
  return raw in {"1", "true", "yes", "on"}
IS_DESKTOP_BUILD = bool(getattr(sys, "frozen", False))
_RUNTIME_MODE = (os.environ.get("FB_RUNTIME_MODE") or "").strip().lower()
def _parse_database_url(value):
  value = (value or "").strip().strip('"').strip("'")
  if value.startswith("postgres://"):
    value = "postgresql://" + value[len("postgres://"):]
  if value.startswith("postgresql://") or value.startswith("sqlite:///"):
    return value
  return ""
_file_database_url = _parse_database_url(
  dotenv_values(ENV_PATH).get("DATABASE_URL") if ENV_PATH.is_file() else ""
)
_raw_database_url = _parse_database_url(os.environ.get("DATABASE_URL")) or _file_database_url
if (IS_DESKTOP_BUILD and _RUNTIME_MODE != "server" and not _env_flag("FB_ALLOW_REMOTE_DB", False)) or _RUNTIME_MODE == "local":
  DATABASE_URL = _raw_database_url if _raw_database_url.startswith("sqlite:///") else f"sqlite:///{DB_PATH.as_posix()}"
else:
  DATABASE_URL = _raw_database_url
if DATABASE_URL:
  os.environ["DATABASE_URL"] = DATABASE_URL
IS_SQLITE = DATABASE_URL.startswith("sqlite:///")
IS_POSTGRES = DATABASE_URL.startswith("postgresql://")
IS_LOCAL_MODE = IS_DESKTOP_BUILD or IS_SQLITE or _RUNTIME_MODE == "local"
IS_SERVER_MODE = not IS_LOCAL_MODE
RUN_SCHEMA_MIGRATIONS = _env_flag("RUN_SCHEMA_MIGRATIONS", True if IS_SQLITE else IS_SERVER_MODE)
RUN_SERVER_WORKERS = _env_flag("RUN_SERVER_WORKERS", IS_SERVER_MODE)
AUTH_SERVER_URL = (os.environ.get("AUTH_SERVER_URL") or "https://admin.adagroupservice.com").strip().rstrip("/")
REDIS_URL = (os.environ.get("REDIS_URL") or "").strip()
ENGINE_HOST = os.environ.get("ENGINE_HOST", "127.0.0.1").strip()
ENGINE_PORT = int(os.environ.get("ENGINE_PORT", 28129))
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