from __future__ import annotations
import csv
import io
import logging
import re
import zipfile
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import parse_qs, urlparse
from xml.etree import ElementTree as ET
logger = logging.getLogger(__name__)
SYSTEM_SLUGS = {
  "search", "watch", "marketplace", "gaming", "events", "help",
  "login", "messages", "friends", "groups", "reel", "reels",
  "stories", "story", "share", "settings", "photo", "photos",
  "video", "videos", "permalink", "hashtag", "bookmarks",
  "notifications", "saved", "pages",
  "l.php", "ls.php", "sharer.php", "dialog",
}
EXTERNAL_REDIRECT_MARKERS = (
  "l.php",
  "lm.facebook.com",
  "l.facebook.com",
  "/l.php?",
  "facebook.com/l.php",
)
ALLOWED_FACEBOOK_HOSTS = frozenset(
  {
    "facebook.com",
    "www.facebook.com",
    "m.facebook.com",
    "web.facebook.com",
    "mbasic.facebook.com",
    "touch.facebook.com",
    "fb.com",
    "www.fb.com",
  }
)
_AUTHOR_NAME_URL_RE = re.compile(
  r"(?i)(?:https?://|www\.)|"
  r"(?:^|[\s/])[\w\-]+(?:\.[\w\-]+)+(?:/[\w\-./?=&%]*)?$|"
  r"\b[\w\-]+\.(?:com|vn|net|org|ly|me|shop|store|io|co|info|biz)\b"
)
MEDIA_PATH_MARKERS = (
  "/reel/",
  "/reels/",
  "/stories/",
  "/story/",
  "story.php",
  "/watch/",
  "/videos/",
  "/photos/",
  "/posts/",
  "/permalink/",
  "/share/",
)
SUB_PATHS = {
  "about", "photos", "videos", "reviews", "followers", "posts",
  "community", "events", "reels", "services", "shop", "offers",
  "mentions", "subscribers",
}
def clean_page_url(raw_url: str) -> str:
  if not raw_url:
    return ""
  text = raw_url.strip()
  text = text.strip("\"' ")
  if re.match(r"^\d{6,25}$", text):
    return f"https://www.facebook.com/profile.php?id={text}"
  text = text.split("#")[0].strip()
  if not re.match(r"^https?://", text, flags=re.IGNORECASE):
    if text.startswith(
      ("facebook.com", "fb.com", "m.facebook.com", "web.facebook.com", "www.facebook.com")
    ):
      text = "https://" + text
    else:
      text = "https://www.facebook.com/" + text.lstrip("/")
  parsed = urlparse(text)
  host = parsed.netloc.lower()
  if any(host == d or host.endswith("." + d) for d in ["facebook.com", "fb.com"]):
    norm_host = "www.facebook.com"
  else:
    norm_host = host
  path = parsed.path.strip()
  if "profile.php" in path:
    q = parse_qs(parsed.query)
    profile_ids = q.get("id") or []
    if profile_ids and profile_ids[0].strip().isdigit():
      return f"https://{norm_host}/profile.php?id={profile_ids[0].strip()}"
    return f"https://{norm_host}/profile.php"
  pages_match = re.search(r"^/pages/(?:[^/?#]+/)?(\d{6,25})(?:/.*)?$", path, flags=re.IGNORECASE)
  if pages_match:
    page_id = pages_match.group(1)
    return f"https://{norm_host}/pages/{page_id}"
  people_match = re.search(r"^/people/[^/]+/(\d{6,25})/?$", path, flags=re.IGNORECASE)
  if people_match:
    return f"https://{norm_host}/profile.php?id={people_match.group(1)}"
  parts = [p for p in path.split("/") if p]
  if not parts:
    return f"https://{norm_host}"
  first_segment = parts[0]
  first_lower = first_segment.lower()
  if first_lower in SYSTEM_SLUGS:
    if first_lower == "pages" and len(parts) >= 2:
      last_part = parts[-1]
      if last_part.isdigit():
        return f"https://{norm_host}/pages/{last_part}"
      return f"https://{norm_host}/pages/{parts[1]}"
    return f"https://{norm_host}/{first_segment}"
  if len(parts) >= 2 and parts[1].lower() in SUB_PATHS:
    return f"https://{norm_host}/{first_segment}"
  return f"https://{norm_host}/{first_segment}"
def is_media_facebook_url(url: str) -> bool:
  if not url:
    return False
  lower = str(url).lower()
  if any(m in lower for m in MEDIA_PATH_MARKERS):
    return True
  try:
    parts = [p for p in urlparse(lower if "://" in lower else f"https://x/{lower}").path.split("/") if p]
  except Exception:
    parts = []
  if parts and parts[0] in (
    "reel", "reels", "stories", "story", "watch", "share",
    "photo", "photos", "video", "videos", "permalink",
  ):
    return True
  return False
def is_external_or_redirect_url(url: str) -> bool:
  if not url or not str(url).strip():
    return False
  lower = str(url).strip().lower()
  if any(m in lower for m in EXTERNAL_REDIRECT_MARKERS):
    return True
  try:
    text = lower if "://" in lower else f"https://{lower.lstrip('/')}"
    host = (urlparse(text).netloc or "").lower()
  except Exception:
    return False
  if not host:
    return False
  if host in ALLOWED_FACEBOOK_HOSTS:
    return False
  if host.endswith(".facebook.com") or host.endswith(".fb.com"):
    return True
  return True
def author_name_looks_like_url(name: str) -> bool:
  n = (name or "").strip()
  if not n or len(n) < 3:
    return False
  if " " in n and "://" not in n and not re.search(r"\.\w{2,6}(?:/|$)", n):
    return False
  return bool(_AUTHOR_NAME_URL_RE.search(n))
def is_valid_author_candidate_url(url: str) -> Tuple[bool, str, str]:
  if not url or not str(url).strip():
    return (False, "weak", "empty_url")
  if is_external_or_redirect_url(url):
    return (False, "weak", "external_or_lphp")
  if is_media_facebook_url(url):
    return (False, "weak", "media_url")
  cleaned = clean_page_url(url)
  if not cleaned:
    return (False, "weak", "clean_failed")
  if is_external_or_redirect_url(cleaned):
    return (False, "weak", "external_after_clean")
  if is_media_facebook_url(cleaned):
    return (False, "weak", "media_after_clean")
  if re.search(r"facebook\.com/l\.php\b", cleaned, re.I) or cleaned.rstrip("/").endswith("/l.php"):
    return (False, "weak", "lphp_after_clean")
  page_key, quality = extract_page_identifier(cleaned)
  if not page_key:
    return (False, "weak", "no_page_key")
  if quality == "weak":
    return (False, "weak", "weak_identifier")
  if page_key.startswith("user:"):
    slug = page_key.split(":", 1)[-1]
    if slug in SYSTEM_SLUGS or slug in ("l.php", "ls.php"):
      return (False, "weak", f"system_slug:{page_key}")
  return (True, quality, "ok")
def author_verify_cache_key(raw_url: str) -> str:
  raw = (raw_url or "").strip()
  if not raw:
    return ""
  if is_external_or_redirect_url(raw):
    return ""
  ok, _q, _reason = is_valid_author_candidate_url(raw)
  if not ok:
    return ""
  cleaned = clean_page_url(raw) or raw
  page_key, quality = extract_page_identifier(cleaned)
  if page_key and quality != "weak" and "l.php" not in page_key.lower():
    return page_key
  if "l.php" in raw.lower():
    return ""
  return raw
def purge_invalid_author_cache_keys(cache: Optional[Dict[str, Any]]) -> int:
  if not cache:
    return 0
  removed = 0
  for k in list(cache.keys()):
    kl = str(k).lower()
    if "l.php" in kl or kl.startswith("user:l.php") or kl.endswith("/l.php"):
      del cache[k]
      removed += 1
      continue
    if ("http://" in kl or "https://" in kl) and not is_valid_author_candidate_url(str(k))[0]:
      del cache[k]
      removed += 1
  return removed
def extract_page_identifier(url: str) -> Tuple[str, str]:
  if is_media_facebook_url(url or ""):
    return ("", "weak")
  cleaned = clean_page_url(url)
  if not cleaned:
    return ("", "weak")
  if is_media_facebook_url(cleaned):
    return ("", "weak")
  match_id = re.search(r"profile\.php\?id=(\d+)", cleaned)
  if match_id:
    return (f"id:{match_id.group(1)}", "high")
  match_pages = re.search(r"/pages/(\d+)", cleaned)
  if match_pages:
    return (f"id:{match_pages.group(1)}", "high")
  match_people = re.search(r"/people/[^/]+/(\d{6,25})", cleaned, flags=re.IGNORECASE)
  if match_people:
    return (f"id:{match_people.group(1)}", "high")
  match_pure_id = re.search(r"facebook\.com/(\d{6,25})$", cleaned)
  if match_pure_id:
    return (f"id:{match_pure_id.group(1)}", "high")
  parsed = urlparse(cleaned)
  parts = [p for p in parsed.path.split("/") if p]
  if parts:
    slug = parts[0]
    slug_lower = slug.lower()
    if slug_lower in SYSTEM_SLUGS:
      return ("", "weak")
    if re.match(r"^[a-zA-Z0-9._\-]+$", slug):
      return (f"user:{slug_lower}", "high")
  return (f"url:{cleaned.replace('https://', '').replace('http://', '').lower()}", "weak")
def is_valid_page_entry(line: str) -> bool:
  if not line:
    return False
  lower = line.lower().strip()
  if any(bad in lower for bad in [
    "/search", "/groups/", "/groups", "/reel/", "/reels/",
    "/stories/", "/story/", "/watch/",
    "/events/", "/marketplace/", "/login", "/messages/",
  ]):
    return False
  if is_media_facebook_url(lower):
    return False
  if re.match(r"^\d{6,25}$", lower):
    return True
  if "facebook.com" in lower or "fb.com" in lower:
    return True
  if re.match(r"^[a-zA-Z0-9._\-]{3,50}$", lower) and lower not in SYSTEM_SLUGS:
    return True
  return False
def parse_follower_count(text: Optional[str]) -> Tuple[Optional[int], str]:
  if not text:
    return (None, "")
  clean_text = str(text).strip()
  if not clean_text:
    return (None, "")
  lower = clean_text.lower()
  if re.search(r"(?:lượt\s*thích|\blikes?\b)", lower) and not re.search(
    r"(?:người\s*theo\s*dõi|\bfollowers?\b)", lower
  ):
    return (None, clean_text)
  match = re.search(
    r"([\d]+(?:[.,][\d]+)*)\s*"
    r"(nghìn|ngàn|triệu|n|k|tr|m)?\s*"
    r"(?:người\s*theo\s*dõi|followers?)\b",
    lower,
    flags=re.IGNORECASE,
  )
  if not match:
    return (None, clean_text)
  num_str = match.group(1).strip()
  unit_str = (match.group(2) or "").strip().lower()
  try:
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", num_str):
      val = float(num_str.replace(".", ""))
    elif re.fullmatch(r"\d{1,3}(?:,\d{3})+", num_str):
      val = float(num_str.replace(",", ""))
    elif "," in num_str and "." not in num_str:
      val = float(num_str.replace(",", "."))
    elif re.fullmatch(r"\d+\.\d{1,2}", num_str) and unit_str:
      val = float(num_str)
    else:
      val = float(num_str.replace(",", "."))
    if unit_str in ("triệu", "m", "tr"):
      val *= 1_000_000
    elif unit_str in ("nghìn", "ngàn", "n", "k"):
      val *= 1_000
    return (int(val), clean_text[:100])
  except (ValueError, TypeError):
    return (None, clean_text[:100])
def parse_compact_count(text: Optional[str]) -> Optional[int]:
  if not text:
    return None
  clean_text = str(text).strip()
  if not clean_text:
    return None
  lower = clean_text.lower().replace("\u00a0", " ")
  match = re.search(
    r"([\d]+(?:[.,][\d]+)*)\s*(nghìn|ngàn|triệu|n|k|tr|m)?\b",
    lower,
    flags=re.IGNORECASE,
  )
  if not match:
    return None
  num_str = match.group(1).strip()
  unit_str = (match.group(2) or "").strip().lower()
  try:
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", num_str):
      val = float(num_str.replace(".", ""))
    elif re.fullmatch(r"\d{1,3}(?:,\d{3})+", num_str):
      val = float(num_str.replace(",", ""))
    elif "," in num_str and "." not in num_str:
      val = float(num_str.replace(",", "."))
    elif re.fullmatch(r"\d+\.\d{1,2}", num_str) and unit_str:
      val = float(num_str)
    else:
      val = float(num_str.replace(",", "."))
    if unit_str in ("triệu", "m", "tr"):
      val *= 1_000_000
    elif unit_str in ("nghìn", "ngàn", "n", "k"):
      val *= 1_000
    return int(val)
  except (ValueError, TypeError):
    return None
def normalize_post_key(url_or_key: str) -> str:
  raw = (url_or_key or "").strip()
  if not raw:
    return ""
  if raw.startswith("post:"):
    return raw.lower()
  lower = raw.lower()
  for param in ("story_fbid", "fbid", "v", "video_id", "multi_permalinks"):
    m = re.search(rf"[?&]{param}=(\d{{6,30}})", lower)
    if m:
      return f"post:{m.group(1)}"
  m = re.search(
    r"/(?:posts|permalink|videos?|reels?|watch|photo\.php)/(?:[^/?#]+/)?(\d{6,30})",
    lower,
  )
  if m:
    return f"post:{m.group(1)}"
  m = re.search(r"permalink\.php\?[^#]*?(?:story_fbid|fbid)=(\d{6,30})", lower)
  if m:
    return f"post:{m.group(1)}"
  m = re.search(r"story\.php\?[^#]*?story_fbid=(\d{6,30})", lower)
  if m:
    return f"post:{m.group(1)}"
  cleaned = re.sub(r"^https?://(www\.|m\.)?facebook\.com", "", lower)
  cleaned = cleaned.split("?")[0].split("#")[0].rstrip("/")
  if cleaned:
    return f"url:{cleaned}"
  return f"url:{lower[:200]}"
_XLSX_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
XLSX_MAX_UNCOMPRESSED_BYTES = 30 * 1024 * 1024
def _xlsx_col_index(ref: str, fallback: int) -> int:
  letters = re.match(r"[A-Z]+", ref or "")
  if not letters:
    return fallback
  idx = 0
  for ch in letters.group(0):
    idx = idx * 26 + (ord(ch) - 64)
  return idx - 1
def _xlsx_number_text(text: str) -> str:
  try:
    num = Decimal(text)
  except InvalidOperation:
    return text
  if num == num.to_integral_value():
    return str(int(num))
  return text
def xlsx_to_csv_text(data: bytes) -> str:
  try:
    zf = zipfile.ZipFile(io.BytesIO(data))
  except zipfile.BadZipFile as exc:
    raise ValueError("File Excel không hợp lệ hoặc bị hỏng") from exc
  with zf:
    if sum(info.file_size for info in zf.infolist()) > XLSX_MAX_UNCOMPRESSED_BYTES:
      raise ValueError("File Excel quá lớn (tối đa 30MB sau giải nén)")
    names = set(zf.namelist())
    shared: List[str] = []
    if "xl/sharedStrings.xml" in names:
      root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
      for si in root.iter(f"{_XLSX_NS}si"):
        shared.append("".join(t.text or "" for t in si.iter(f"{_XLSX_NS}t")))
    sheets = sorted(
      n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")
    )
    sheet = "xl/worksheets/sheet1.xml" if "xl/worksheets/sheet1.xml" in names else (sheets[0] if sheets else None)
    if not sheet:
      raise ValueError("File Excel không có sheet dữ liệu")
    root = ET.fromstring(zf.read(sheet))
  out = io.StringIO()
  writer = csv.writer(out, lineterminator="\n")
  for row in root.iter(f"{_XLSX_NS}row"):
    cells: Dict[int, str] = {}
    for pos, c in enumerate(row.iter(f"{_XLSX_NS}c")):
      col = _xlsx_col_index(c.get("r", ""), pos)
      kind = c.get("t")
      v = c.find(f"{_XLSX_NS}v")
      if kind == "s" and v is not None and (v.text or "").isdigit():
        i = int(v.text)
        val = shared[i] if i < len(shared) else ""
      elif kind == "inlineStr":
        val = "".join(t.text or "" for t in c.iter(f"{_XLSX_NS}t"))
      elif v is not None and v.text:
        val = v.text if kind in ("str", "b", "e") else _xlsx_number_text(v.text)
      else:
        val = ""
      if val.strip():
        cells[col] = val.strip()
    if cells:
      writer.writerow([cells.get(i, "") for i in range(max(cells) + 1)])
  return out.getvalue()
def decode_page_upload(filename: Optional[str], data: bytes) -> str:
  name = (filename or "").lower()
  if name.endswith(".xls"):
    raise ValueError("Định dạng .xls (Excel 97-2003) chưa hỗ trợ — hãy lưu lại thành .xlsx hoặc .csv")
  if name.endswith(".xlsx") or data[:4] == b"PK\x03\x04":
    return xlsx_to_csv_text(data)
  return data.decode("utf-8-sig", errors="replace")
def parse_page_file_content(
  content: str,
  filter_existing: bool = False,
  owner_key: Optional[str] = None,
) -> Dict[str, Any]:
  if not content:
    return {
      "pages": [],
      "line_items": [],
      "total_lines": 0,
      "valid_count": 0,
      "dedup_count": 0,
      "invalid_count": 0,
      "already_existing_count": 0,
    }
  _HEADER_COL_NAMES = {
    "page_url", "page url", "link", "url", "fanpage", "link fanpage", "link page",
    "url page", "đường dẫn", "link fb", "fb link", "facebook", "facebook_url", "facebook url",
  }
  def _is_header_cell(cell: str) -> bool:
    c = (cell or "").strip().strip('"').strip("'").lower()
    if not c or "http://" in c or "https://" in c or "facebook.com" in c or "fb.com" in c:
      return False
    return c in _HEADER_COL_NAMES
  lines = [line.strip() for line in content.splitlines()]
  non_empty = [l for l in lines if l and not l.startswith("#")]
  raw_candidates: List[str] = []
  is_csv = False
  csv_delim = ","
  if non_empty:
    first_line = non_empty[0]
    for delim in (",", ";", "\t"):
      if delim in first_line:
        first_cells = next(csv.reader([first_line], delimiter=delim), [])
        if len(first_cells) > 1 and any(_is_header_cell(c) for c in first_cells):
          is_csv = True
          csv_delim = delim
          break
  if is_csv:
    reader = csv.DictReader(io.StringIO("\n".join(non_empty)), delimiter=csv_delim)
    for row in reader:
      norm_row = {
        str(k or "").strip().strip('"').strip("'").lower(): (v or "").strip()
        for k, v in row.items()
        if k is not None
      }
      val = ""
      for col in (
        "page_url", "page url", "link fanpage", "link page", "url page",
        "facebook_url", "facebook url", "link fb", "fb link", "link", "url",
        "fanpage", "đường dẫn", "facebook",
      ):
        if norm_row.get(col):
          val = norm_row[col]
          break
      if val:
        raw_candidates.append(val)
    total_lines = len(raw_candidates)
  else:
    if non_empty and _is_header_cell(non_empty[0]):
      non_empty = non_empty[1:]
    total_lines = len(non_empty)
    for line in non_empty:
      parts = [p.strip().strip('"') for p in re.split(r"[\t,]", line) if p.strip().strip('"')]
      if not parts:
        continue
      picked = next((p for p in parts if "facebook.com" in p.lower() or "fb.com" in p.lower() or p.lower().startswith("http")), parts[0])
      raw_candidates.append(picked)
  seen_keys: Set[str] = set()
  pages: List[Dict[str, Any]] = []
  line_items: List[Dict[str, Any]] = []
  dedup_count = 0
  invalid_count = 0
  for idx, raw in enumerate(raw_candidates, start=1):
    if not is_valid_page_entry(raw):
      invalid_count += 1
      line_items.append({
        "line_no": idx,
        "raw_input": raw,
        "page_url": raw,
        "page_key": "",
        "status": "INVALID",
        "is_existing": False,
      })
      continue
    cleaned_url = clean_page_url(raw)
    page_key, quality = extract_page_identifier(cleaned_url)
    if not page_key:
      invalid_count += 1
      line_items.append({
        "line_no": idx,
        "raw_input": raw,
        "page_url": cleaned_url or raw,
        "page_key": "",
        "status": "INVALID",
        "is_existing": False,
      })
      continue
    if page_key in seen_keys:
      dedup_count += 1
      line_items.append({
        "line_no": idx,
        "raw_input": raw,
        "page_url": cleaned_url,
        "page_key": page_key,
        "status": "DUPLICATE",
        "is_existing": False,
      })
      continue
    seen_keys.add(page_key)
    page_obj = {
      "page_key": page_key,
      "page_url": cleaned_url,
      "raw_input": raw,
      "identifier_quality": quality,
      "is_existing": False,
    }
    pages.append(page_obj)
    line_items.append({
      "line_no": idx,
      "raw_input": raw,
      "page_url": cleaned_url,
      "page_key": page_key,
      "status": "VALID",
      "is_existing": False,
    })
  valid_count = len(pages)
  already_existing_count = 0
  if filter_existing and owner_key and pages:
    try:
      from core.database.connection import db
      keys = [p["page_key"] for p in pages]
      placeholders = ",".join(["%s"] * len(keys))
      query = f"SELECT page_key FROM scanned_pages WHERE owner_key = %s AND page_key IN ({placeholders})"
      existing_rows = db.fetch_all(query, (owner_key, *keys))
      existing_set = {r["page_key"] for r in (existing_rows or [])}
      already_existing_count = len(existing_set)
      for p in pages:
        p["is_existing"] = p["page_key"] in existing_set
      for item in line_items:
        if item.get("page_key") and item["page_key"] in existing_set:
          item["is_existing"] = True
    except Exception as exc:
      logger.warning(f"[PageSource] Lỗi kiểm tra trùng DB: {exc}")
  return {
    "pages": pages,
    "line_items": line_items,
    "total_lines": total_lines,
    "valid_count": valid_count,
    "dedup_count": dedup_count,
    "invalid_count": invalid_count,
    "already_existing_count": already_existing_count,
  }
def get_sample_template() -> str:
  return (
    "# DANH SÁCH FANPAGE FACEBOOK MẪU CHO MODULE 11 (PAGE SCANNER)\n"
    "# Mỗi dòng có thể là link Page, link profile.php, hoặc UID số của Page\n"
    "# Các liên kết con như /about, /photos hay tham số theo dõi (?ref=...) sẽ được tự động lọc bỏ\n"
    "https://www.facebook.com/innisfreevietnam\n"
    "https://www.facebook.com/biluxuryvn\n"
    "https://www.facebook.com/profile.php?id=1098642819\n"
    "https://www.facebook.com/pages/Gia-Dung-Thong-Minh/1098642820\n"
    "1098642821\n"
  )
def normalize_hashtag(raw_tag: str) -> str:
  if not raw_tag:
    return ""
  tag = str(raw_tag).strip()
  tag = tag.strip(" \t\r\n,#;:.!?'\"()[]{}<>")
  tag = re.sub(r"\s+", "", tag)
  tag = re.sub(r"^[#]+", "", tag)
  return tag.lower()
def parse_hashtags_input(raw_input: Any) -> List[str]:
  if not raw_input:
    return []
  raw_pieces: List[str] = []
  if isinstance(raw_input, (list, tuple, set)):
    for x in raw_input:
      if x is not None:
        raw_pieces.append(str(x))
  else:
    raw_pieces.append(str(raw_input))
  tokens: List[str] = []
  for piece in raw_pieces:
    parts = re.split(r"[,;\s\n\r]+", piece)
    tokens.extend(parts)
  result: List[str] = []
  seen: Set[str] = set()
  for tok in tokens:
    norm = normalize_hashtag(tok)
    if norm and norm not in seen:
      seen.add(norm)
      result.append(norm)
  return result
def classify_post_author(
  author_name: str,
  author_url: str,
  author_subtitle: str = "",
  post_context: str = "",
) -> Tuple[str, str]:
  auth_url_lower = (author_url or "").lower()
  post_ctx_lower = (post_context or "").lower()
  subtitle_lower = (author_subtitle or "").lower()
  if "/groups/" in auth_url_lower or "trong nhóm" in post_ctx_lower or "in group" in post_ctx_lower:
    return ("GROUP", "Bài viết đăng trong Group hoặc tác giả là Group")
  if any(k in subtitle_lower for k in ["bạn bè", "bạn chung", "mutual friends", "thêm bạn bè", "add friend"]):
    return ("PROFILE", "Tác giả mang dấu hiệu Profile cá nhân")
  if any(k in subtitle_lower for k in [
    "trang", "page", "người theo dõi", "followers", "thích", "likes",
    "doanh nghiệp", "công ty", "bán lẻ", "dịch vụ", "thương mại", "sáng tạo"
  ]):
    return ("PAGE", "Tác giả mang dấu hiệu Fanpage (hạng mục / follower / thích)")
  cleaned = clean_page_url(author_url)
  page_key, _ = extract_page_identifier(cleaned)
  if not page_key:
    return ("PROFILE", "Không trích xuất được page_key hợp lệ")
  return ("PAGE", "Đạt chuẩn liên kết trang Fanpage ứng viên")
def classify_header_action(header_action: str) -> Tuple[str, str]:
  raw = (header_action or "").strip().lower()
  raw = re.sub(r"\s+", " ", raw)
  if not raw:
    return ("PAGE_CANDIDATE", "Không có header action — chuyển tab xác minh")
  join_markers = ("join", "tham gia")
  if any(m == raw or m in raw.split() or raw.startswith(m) for m in join_markers):
    return ("GROUP", f"Header action là Join/Tham gia: {header_action!r}")
  follow_markers = (
    "follow",
    "following",
    "theo dõi",
    "đang theo dõi",
    "dang theo doi",
  )
  for m in follow_markers:
    if raw == m or raw.startswith(m) or m in raw:
      return ("PAGE_CANDIDATE", f"Header action Follow/Theo dõi: {header_action!r}")
  return ("PAGE_CANDIDATE", f"Header action không rõ ({header_action!r}) — chuyển tab xác minh")
def normalize_page_candidate_key(page_name: str, author_url: str) -> str:
  name = re.sub(r"\s+", " ", (page_name or "").strip().lower())
  cleaned = clean_page_url(author_url) or (author_url or "").strip().lower()
  return f"{name}|{cleaned}"
def strip_accents_and_spaces(text: str) -> str:
  if not text:
    return ""
  import unicodedata
  nfkd = unicodedata.normalize('NFKD', text)
  unaccented = "".join([c for c in nfkd if not unicodedata.combining(c)])
  unaccented = unaccented.replace('đ', 'd').replace('Đ', 'D')
  return re.sub(r"[\s\-_]+", "", unaccented.lower())
def calculate_page_relevance_score(
  hashtag_post_count: int,
  matched_hashtags: List[str],
  page_name: str = "",
  category: str = "",
  context_keywords: Optional[List[str]] = None,
  min_posts: int = 2,
  latest_post_at: str = "",
) -> Tuple[int, str, List[str]]:
  score = 0
  reasons: List[str] = []
  page_name_lower = (page_name or "").lower()
  page_name_normalized = strip_accents_and_spaces(page_name)
  cat_lower = (category or "").lower()
  cat_normalized = strip_accents_and_spaces(category)
  context_kws = [k.strip().lower() for k in (context_keywords or []) if k.strip()]
  freq_pts = min(40, hashtag_post_count * 10)
  score += freq_pts
  if freq_pts > 0:
    reasons.append(f"+{freq_pts}đ: {hashtag_post_count} bài viết khớp hashtag")
  if len(set(matched_hashtags)) >= 2:
    score += 15
    reasons.append("+15đ: Xuất hiện ở >= 2 hashtag khác nhau")
  name_matched = False
  for tag in matched_hashtags:
    clean_tag = tag.lower().lstrip("#")
    clean_tag_norm = strip_accents_and_spaces(clean_tag)
    if clean_tag in page_name_lower or (clean_tag_norm and clean_tag_norm in page_name_normalized):
      name_matched = True
      break
  if not name_matched:
    for kw in context_kws:
      kw_norm = strip_accents_and_spaces(kw)
      if kw in page_name_lower or (kw_norm and kw_norm in page_name_normalized):
        name_matched = True
        break
  if name_matched:
    score += 20
    reasons.append("+20đ: Tên Page chứa hashtag hoặc từ khóa ngữ cảnh")
  cat_matched = False
  for kw in context_kws:
    if kw in cat_lower:
      cat_matched = True
      break
  if cat_matched:
    score += 15
    reasons.append("+15đ: Ngành nghề/mô tả chứa từ khóa ngữ cảnh")
  recent_markers = ["giờ", "phút", "hôm qua", "ngày", "vừa xong", "hour", "min", "yesterday", "day"]
  if any(m in (latest_post_at or "").lower() for m in recent_markers) or not latest_post_at:
    score += 10
    reasons.append("+10đ: Có bài đăng hoạt động gần đây")
  score = min(100, score)
  passed_hard_gate = False
  if hashtag_post_count >= min_posts:
    passed_hard_gate = True
  elif name_matched and hashtag_post_count >= 1:
    passed_hard_gate = True
    reasons.append(f"Miễn điều kiện min_posts ({min_posts}) do tên Page khớp ngữ cảnh")
  else:
    reasons.append(f"Không đạt điều kiện cứng (có {hashtag_post_count}/{min_posts} bài)")
  if not passed_hard_gate or score < 20:
    status = "EXCLUDED"
  elif score >= 40:
    status = "RELEVANT"
  else:
    status = "REVIEW"
  return (score, status, reasons)