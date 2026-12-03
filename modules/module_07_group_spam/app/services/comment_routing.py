"""Validated routing settings and timestamp parsing for group comments."""
from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Any

COMMENT_ROUTING_MODES = frozenset({"balanced_rotation", "shared_dedupe", "recent_first"})


def comment_routing_settings(settings: dict[str, Any]) -> tuple[str, int]:
    mode = str(settings.get("comment_routing_mode") or "balanced_rotation")
    if mode not in COMMENT_ROUTING_MODES:
        raise ValueError("Chỉ hỗ trợ các luồng bình luận 1, 2 và 3")
    raw = settings.get("recent_post_minutes", 30)
    try:
        minutes = int(raw)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Giới hạn tuổi bài viết phải là số nguyên từ 1 đến 1440 phút") from exc
    if isinstance(raw, bool) or str(raw).strip() != str(minutes) or not 1 <= minutes <= 1440:
        raise ValueError("Giới hạn tuổi bài viết phải là số nguyên từ 1 đến 1440 phút")
    return mode, minutes


def comment_target_count(settings: dict[str, Any]) -> int:
    mode, _ = comment_routing_settings(settings)
    if mode == "recent_first":
        return 1
    try:
        raw_count = settings.get("comments_per_group", 1)
        count = int(raw_count)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Số bài bình luận mỗi nhóm phải từ 1 đến 20") from exc
    if isinstance(raw_count, bool) or str(raw_count).strip() != str(count) or not 1 <= count <= 20:
        raise ValueError("Số bài bình luận mỗi nhóm phải từ 1 đến 20")
    return count


def post_timestamp(value: Any, now: datetime | None = None) -> float | None:
    """Parse explicit DOM timestamps or unambiguous English/Vietnamese ages.

    Unknown labels fail closed: a post with no proven age is never treated as new.
    """
    if value is None or isinstance(value, bool):
        return None
    now = now or datetime.now(timezone.utc)
    text = str(value).strip().lower().replace("\xa0", " ")
    if not text:
        return None
    if re.fullmatch(r"\d{10}(?:\.\d+)?|\d{13}", text):
        number = float(text)
        return number / 1000 if number > 100_000_000_000 else number
    try:
        parsed = datetime.fromisoformat(text.replace("z", "+00:00"))
        # Do not guess a timezone for an unqualified wall-clock timestamp.
        if parsed.tzinfo is not None:
            return parsed.timestamp()
    except ValueError:
        pass
    if text in {"just now", "vừa xong", "vừa đăng", "mới xong", "now"}:
        return now.timestamp()
    cleaned = re.sub(r"^(?:khoảng|about)\s+", "", text)
    cleaned = re.sub(r"[\s·•,|.\-]+$", "", cleaned).strip()
    if cleaned in {"just now", "vừa xong", "vừa đăng", "mới xong", "now"}:
        return now.timestamp()
    match = re.fullmatch(
        r"(\d+)\s*(seconds?|secs?|sec|s|giây|minutes?|mins?|min|m|phút|ph|p|hours?|hrs?|hr|h|giờ|g)(?:\s*(?:ago|trước))?",
        cleaned,
    )
    if match:
        unit = match.group(2)
        if unit in {"h", "g", "giờ"} or unit.startswith(("hour", "hr")):
            multiplier = 3600
        elif unit in {"m", "ph", "p", "phút"} or unit.startswith("min"):
            multiplier = 60
        else:
            multiplier = 1
        return now.timestamp() - int(match.group(1)) * multiplier
    return None
