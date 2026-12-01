"""
Lấy thông tin nhóm từ link bằng HTTP (không mở Chrome, không dùng cookie nick).

GET https://www.facebook.com/groups/<id|slug>/about với header giống trình duyệt — Facebook trả HTML
đã nhúng sẵn tên nhóm, loại nhóm (Công khai / Riêng tư) và số thành viên. Nhanh hơn Chrome nhiều lần
(~0.5s/link, chạy song song). Link nào không đọc được (Facebook bắt đăng nhập, lỗi mạng, nhóm lạ)
trả None → luồng quét tự chuyển link đó sang Chrome như cũ.
"""
from __future__ import annotations

import html as html_lib
import json
import re
from typing import Any, Optional

import httpx

HTTP_CONCURRENCY = 10
HTTP_TIMEOUT_SEC = 20.0

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
    "sec-ch-ua": '"Chromium";v="131", "Not_A Brand";v="24", "Google Chrome";v="131"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
}

_PUBLIC_RE = re.compile(r">\s*(Nhóm Công khai|Public group)\s*<", re.I)
_PRIVATE_RE = re.compile(r">\s*(Nhóm Riêng tư|Private group|Nhóm bí mật|Secret group)\s*<", re.I)


def make_client() -> httpx.Client:
    return httpx.Client(headers=BROWSER_HEADERS, follow_redirects=True, timeout=HTTP_TIMEOUT_SEC)


def _json_str(raw: str) -> str:
    """Giải mã chuỗi JSON nhúng trong HTML ("T\\u1ed5ng c\\u1ed9ng" → "Tổng cộng")."""
    try:
        return json.loads(f'"{raw}"')
    except Exception:
        return raw


def parse_group_about_html(text: str) -> Optional[dict[str, Any]]:
    """Trích {name, privacy, members_text, members_count, group_id} từ HTML trang /about.
    None khi trang không phải trang nhóm đọc được (bắt đăng nhập, nhóm không tồn tại…)."""
    if not text:
        return None
    m = re.search(r'<meta property="og:title" content="([^"]*)"', text) or re.search(r"<title>([^<]*)</title>", text)
    name = html_lib.unescape(m.group(1)).strip() if m else ""
    name = re.sub(r"\s*\|\s*Facebook\s*$", "", name, flags=re.I).strip()
    if not name or name.lower() in {"facebook", "log in or sign up to view", "đăng nhập facebook", "log into facebook"}:
        return None

    privacy = "public" if _PUBLIC_RE.search(text) else "private" if _PRIVATE_RE.search(text) else "unknown"

    members_count: Optional[int] = None
    members_text = ""
    m = re.search(r'"group_total_members_info_text":"([^"]+)"', text)
    if m:
        digits = re.sub(r"[^\d]", "", _json_str(m.group(1)))  # "Tổng cộng 45.537 thành viên"
        if digits:
            members_count = int(digits)
    m = re.search(r'"formatted_count_text":"([^"]+)"', text)
    if m:
        members_text = _json_str(m.group(1))  # "45,5K thành viên"

    m = re.search(r'"group":\{"id":"(\d+)"', text)
    group_id = m.group(1) if m else ""

    if privacy == "unknown" and members_count is None and not members_text:
        return None  # không có dấu hiệu nào của trang nhóm → để Chrome xử lý
    return {
        "name": name,
        "privacy": privacy,
        "members_text": members_text,
        "members_count": members_count,
        "group_id": group_id,
    }


def fetch_group_info(client: httpx.Client, url: str) -> Optional[dict[str, Any]]:
    """GET <link nhóm>/about rồi trích thông tin. None = không đọc được (chuyển sang Chrome)."""
    about = url.split("?")[0].rstrip("/") + "/about"
    try:
        res = client.get(about)
    except httpx.HTTPError:
        return None
    final = str(res.url)
    if res.status_code != 200 or "/login" in final or "/checkpoint" in final:
        return None
    return parse_group_about_html(res.text)
