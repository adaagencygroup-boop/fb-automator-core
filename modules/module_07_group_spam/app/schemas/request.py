"""Request models for the Module 7 HTTP API."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from ..core.constants import (
    ActionType,
    MAX_MAX_POSTS,
    MAX_REST_MINUTES,
    MAX_THREADS,
    MIN_MAX_POSTS,
    MIN_REST_MINUTES,
    MIN_THREADS,
)
from ..core.settings import model_spec


class SettingsInput(BaseModel):
    credential_id: str | None = Field(default=None, max_length=100)
    model: str
    api_key: str | None = Field(default=None, max_length=512)
    threads: int = Field(ge=MIN_THREADS, le=MAX_THREADS)
    headless: bool = False
    rest_minutes: int = Field(ge=MIN_REST_MINUTES, le=MAX_REST_MINUTES)
    max_posts: int = Field(ge=MIN_MAX_POSTS, le=MAX_MAX_POSTS)

    @field_validator("model")
    @classmethod
    def supported_model(cls, value: str) -> str:
        model_spec(value)
        return value

    @field_validator("api_key")
    @classmethod
    def clean_api_key(cls, value: str | None) -> str | None:
        return value.strip() if value and value.strip() else None


class ConnectionTestInput(BaseModel):
    credential_id: str | None = Field(default=None, max_length=100)
    model: str
    api_key: str | None = Field(default=None, max_length=512)

    @field_validator("model")
    @classmethod
    def supported_model(cls, value: str) -> str:
        model_spec(value)
        return value


class GeneratePostsInput(ConnectionTestInput):
    prompt: str = Field(min_length=3, max_length=2000)
    count: int = Field(ge=1, le=20)


class GenerateCommentsInput(GeneratePostsInput):
    pass


class ModelListInput(BaseModel):
    credential_id: str | None = Field(default=None, max_length=100)
    api_key: str | None = Field(default=None, max_length=512)


class CredentialInput(ConnectionTestInput):
    name: str | None = Field(default=None, min_length=1, max_length=100)

    @field_validator("name")
    @classmethod
    def nonblank_name(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("Tên API không được để trống")
        return value.strip() if value is not None else None


class ParseFileInput(BaseModel):
    content: str
    filter_posted: bool = False
    account_uid: str | None = None
    account_uids: list[str] = Field(default_factory=list)


class SearchGroupInput(BaseModel):
    keyword: str = Field(min_length=1, max_length=200)
    max_results: int = Field(default=10, ge=1, le=200)
    member_filter: str = Field(default="all")
    group_type: str = Field(default="all")
    frequency_filter: str = Field(default="all")
    membership_filter: str = Field(default="all")
    account_uid: str | None = None
    account_uids: list[str] | None = None


class AccountDTO(BaseModel):
    uid: str # Unique identifier for the account (e.g., Facebook UID).
    id: int | str | None = None # Optional account ID (could be numeric or string) saved in the database.
    profile_name: str | None = None
    password: str | None = None
    two_fa: str | None = None
    cookie: str | None = None
    proxy: str | None = None

    model_config = {"extra": "allow"}

    def get(self, key: str, default: Any = None) -> Any:
        val = getattr(self, key, None)
        return default if val is None else val

    def __getitem__(self, item: str) -> Any:
        val = getattr(self, item, None)
        if val is None:
            raise KeyError(item)
        return val


class GroupDTO(BaseModel):
    id: str | None = None
    key: str | None = None
    name: str | None = None
    url: str | None = None
    link: str | None = None
    uid: str | None = None

    model_config = {"extra": "allow"}

    def get(self, key: str, default: Any = None) -> Any:
        val = getattr(self, key, None)
        return default if val is None else val


def _parse_bool(value: Any, default: bool = False) -> bool:
    """Strictly normalize boolean flags from API payloads without truthy string traps."""
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off", ""}:
            return False
    raise ValueError("Cấu hình bật/tắt bảo vệ tài khoản không hợp lệ")


class CampaignInput(BaseModel):
    campaign_id: str | None = Field(default=None, max_length=100)
    search_keyword: str | None = Field(default=None, max_length=200)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    action_type: str = ActionType.POST.value
    account_ids: list[Any] = Field(default_factory=list)
    account_uids: list[str] = Field(default_factory=list)
    groups: list[GroupDTO | dict[str, Any]] = Field(default_factory=list)
    posts: list[str] = Field(default_factory=list)
    media: list[str] = Field(default_factory=list)
    settings: dict[str, Any] = Field(default_factory=dict)

    @field_validator("action_type")
    @classmethod
    def post_or_comment(cls, value: str) -> str:
        value = value.strip().upper()
        if value not in {ActionType.POST.value, ActionType.COMMENT.value}:
            raise ValueError("Chỉ hỗ trợ chiến dịch Đăng bài (POST) hoặc Bình luận (COMMENT)")
        return value

    @field_validator("account_uids")
    @classmethod
    def requires_accounts(cls, value: list[str]) -> list[str]:
        cleaned = list(dict.fromkeys(str(uid).strip() for uid in value if str(uid).strip()))
        if not cleaned:
            raise ValueError("Chưa chọn tài khoản Facebook nào")
        return cleaned

    @field_validator("groups")
    @classmethod
    def unique_valid_groups(cls, value: list[Any]) -> list[Any]:
        unique: list[Any] = []
        seen: set[str] = set()
        for group in value:
            if isinstance(group, dict):
                url = str(group.get("url") or "").strip()
                key = str(group.get("key") or group.get("uid") or url).strip().lower()
            else:
                url = str(getattr(group, "url", None) or "").strip()
                key = str(getattr(group, "key", None) or getattr(group, "uid", None) or url).strip().lower()
            if not url or not key or key in seen:
                continue
            seen.add(key)
            unique.append(group)
        if not unique:
            raise ValueError("Chưa chọn nhóm Facebook hợp lệ")
        return unique

    @field_validator("media")
    @classmethod
    def unique_media(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(str(path).strip() for path in value if str(path).strip()))

    @model_validator(mode="after")
    def requires_content_or_media(self):
        if not any(str(post).strip() for post in self.posts) and not self.media:
            raise ValueError("Cần có nội dung hoặc ảnh/video để đăng bài hoặc bình luận")
        if self.action_type == ActionType.COMMENT.value:
            from ..services.comment_routing import comment_routing_settings, comment_target_count

            mode, minutes = comment_routing_settings(self.settings)
            count = comment_target_count(self.settings)
            phase_min = self.settings.get("comment_phase_min", 0)
            phase_max = self.settings.get("comment_phase_max", phase_min)
            failure_limit = self.settings.get("comment_failure_limit", 3)
            try:
                phase_min, phase_max, failure_limit = int(phase_min), int(phase_max), int(failure_limit)
            except (TypeError, ValueError) as exc:
                raise ValueError("Cấu hình bảo vệ bình luận phải là số nguyên") from exc
            if not 0 <= phase_min <= phase_max <= 3600 or not 1 <= failure_limit <= 20:
                raise ValueError("Cấu hình giãn cách hoặc ngưỡng lỗi bình luận nằm ngoài giới hạn")
            self.settings = {
                **self.settings,
                "comment_routing_mode": mode,
                "recent_post_minutes": minutes,
                "comments_per_group": count,
                "comment_phase_min": phase_min,
                "comment_phase_max": phase_max,
                "comment_failure_limit": failure_limit,
                "comment_warm_interaction": _parse_bool(self.settings.get("comment_warm_interaction"), False),
                "comment_transform_content": _parse_bool(self.settings.get("comment_transform_content"), False),
            }
        else:
            mode = str(self.settings.get("post_routing_mode") or "balanced_rotation")
            if mode not in {"balanced_rotation", "shared_dedupe"}:
                raise ValueError("Chế độ điều phối đăng bài không hợp lệ")
            phase_min = self.settings.get("post_phase_min", 0)
            phase_max = self.settings.get("post_phase_max", phase_min)
            failure_limit = self.settings.get("post_failure_limit", 3)
            try:
                phase_min, phase_max, failure_limit = int(phase_min), int(phase_max), int(failure_limit)
            except (TypeError, ValueError) as exc:
                raise ValueError("Cấu hình bảo vệ đăng bài phải là số nguyên") from exc
            if not 0 <= phase_min <= phase_max <= 3600 or not 1 <= failure_limit <= 20:
                raise ValueError("Cấu hình lệch pha hoặc ngưỡng cầu dao nằm ngoài giới hạn")
            self.settings = {
                **self.settings,
                "post_routing_mode": mode,
                "post_phase_min": phase_min,
                "post_phase_max": phase_max,
                "post_failure_limit": failure_limit,
                "post_warm_interaction": _parse_bool(self.settings.get("post_warm_interaction"), False),
                "post_transform_content": _parse_bool(self.settings.get("post_transform_content"), False),
            }
        return self


__all__ = [
    "CampaignInput",
    "ConnectionTestInput",
    "GeneratePostsInput",
    "GenerateCommentsInput",
    "AccountDTO",
    "GroupDTO",
    "ModelListInput",
    "ParseFileInput",
    "SearchGroupInput",
    "SettingsInput",
]
