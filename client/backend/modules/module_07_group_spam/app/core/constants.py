from __future__ import annotations
from enum import Enum
from typing import Any, Dict, Set
MODULE_ID = "module_07_group_spam"
MODULE_TITLE = "Spam & Đăng Bài Group Facebook"
MODULE_API_PREFIX = "/api/groups"
OPENAI_RESPONSES_URL = "https://api.openai.com/v1/responses"
OPENAI_CHAT_URL = "https://api.openai.com/v1/chat/completions"
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
DEEPSEEK_API_URL = "https://api.deepseek.com/chat/completions"
DEFAULT_MODEL = "gpt-4o"
MODEL_SPECS: Dict[str, Dict[str, str]] = {
  "gpt-4o": {"provider": "openai", "api_model": "gpt-4o"},
  "gpt-4o-mini": {"provider": "openai", "api_model": "gpt-4o-mini"},
  "gemini-3.8-flash": {"provider": "gemini", "api_model": "gemini-3.8-flash"},
  "gemini-3.7-flash": {"provider": "gemini", "api_model": "gemini-3.7-flash"},
  "gemini-3.6-flash": {"provider": "gemini", "api_model": "gemini-3.6-flash"},
  "gemini-3.5-flash": {"provider": "gemini", "api_model": "gemini-3.5-flash"},
  "gemini-3.5-flash-lite": {"provider": "gemini", "api_model": "gemini-3.5-flash-lite"},
  "gemini-3.1-pro-preview": {"provider": "gemini", "api_model": "gemini-3.1-pro-preview"},
  "gemini-2.5-flash": {"provider": "gemini", "api_model": "gemini-2.5-flash"},
  "gemini-2.5-flash-lite": {"provider": "gemini", "api_model": "gemini-2.5-flash-lite"},
  "gemini-2.5-pro": {"provider": "gemini", "api_model": "gemini-2.5-pro"},
  "deepseek-v4-flash": {"provider": "deepseek", "api_model": "deepseek-flash"},
  "deepseek-flash": {"provider": "deepseek", "api_model": "deepseek-flash"},
  "gemini": {"provider": "gemini", "api_model": "gemini-2.5-flash"},
}
DEFAULT_THREADS = 1
MIN_THREADS = 1
MAX_THREADS = 10
DEFAULT_REST_MINUTES = 10
MIN_REST_MINUTES = 0
MAX_REST_MINUTES = 1440
DEFAULT_MAX_POSTS = 10
MIN_MAX_POSTS = 1
MAX_MAX_POSTS = 1000
DEFAULT_DELAY_MIN = 15
DEFAULT_DELAY_MAX = 30
DEFAULT_SETTINGS: Dict[str, Any] = {
  "model": DEFAULT_MODEL,
  "threads": DEFAULT_THREADS,
  "headless": False,
  "rest_minutes": DEFAULT_REST_MINUTES,
  "max_posts": DEFAULT_MAX_POSTS,
  "api_keys": {},
}
class ActionType(str, Enum):
  POST = "POST"
  COMMENT = "COMMENT"
class CampaignStatus(str, Enum):
  COMPLETED = "COMPLETED"
  STOPPED = "STOPPED"
  FAILED = "FAILED"
TERMINAL_STATES: Set[str] = {
  CampaignStatus.COMPLETED.value,
  CampaignStatus.STOPPED.value,
  CampaignStatus.FAILED.value,
}
class StepStatus(str, Enum):
  SUCCESS = "SUCCESS"
  PENDING_APPROVAL = "PENDING_APPROVAL"
  FAILED = "FAILED"
  SKIPPED = "SKIPPED"
  JOINED = "JOINED"
  ALREADY_MEMBER = "ALREADY_MEMBER"
FB_BASE_URL = "https://www.facebook.com"
FB_GROUPS_BASE_URL = "https://www.facebook.com/groups/"
FB_GROUP_SEARCH_URL = "https://www.facebook.com/search/groups/?q={search_term}"
BLOCK_TAGS: Set[str] = {"p", "div", "h1", "h2", "h3", "blockquote", "li", "br", "hr"}
TABLE_GROUP_SPAM_CAMPAIGNS = "group_spam_campaigns"
TABLE_GROUP_SPAM_RUNS = "group_spam_runs"
TABLE_GROUP_SPAM_LOGS = "group_spam_logs"
TABLE_GROUP_SPAM_ACCOUNT_GROUPS = "group_spam_account_groups"
class LogLevel(str, Enum):
  INFO = "INFO"
  WARNING = "WARNING"
  SUCCESS = "SUCCESS"
  ERROR = "ERROR"