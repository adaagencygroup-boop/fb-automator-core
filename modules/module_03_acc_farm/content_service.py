"""
content_service.py
Module 03 - Tab 2: Xử lý nội dung AI & Quét đa phương tiện Video/Ảnh.
Bao gồm:
  1. Gemini AI Service: Sinh nội dung bài viết theo chủ đề & prompt
  2. Pixabay Image Service: Tìm kiếm và tải ảnh minh họa chất lượng cao
  3. Video/Media Scanner: Quét thư mục, tính mã băm MD5, phân bổ clip theo nick, chống trùng lặp.
"""
import os
import hashlib
import logging
import threading
import random
import urllib.request
import urllib.parse
import json
import time
from config.constants import UPLOADS_DIR
from typing import List, Dict, Any, Optional, Tuple, Set

logger = logging.getLogger(__name__)

GEMINI_TEXT_TIMEOUT = 25  # giây / lượt gọi viết bài; model treo thì sớm chuyển key/model khác
GEMINI_RETRY_WAIT = 5  # giây nghỉ trước khi thử lại khi mọi key/model đều 429/503
MAX_IMAGE_KEYWORDS = 30

# ==============================================================================
# 1. GEMINI AI GENERATOR
# ==============================================================================

def _looks_like_key_file_path(value: str) -> bool:
    """Chỉ coi là đường dẫn file khi giống path / tồn tại trên đĩa — không nuốt key dán tay."""
    if not value:
        return False
    # Key Gemini thường là 1 token (AIza... / AQ....), không có separator path
    if ("\n" not in value) and ("/" not in value) and ("\\" not in value):
        lower = value.lower()
        if lower.endswith((".txt", ".key", ".keys")):
            return True
        # Không có phần mở rộng file và không tồn tại → coi là raw key
        return os.path.isfile(value)
    # Có path separator hoặc nhiều dòng: thử file trước (path), còn lại parse text
    if os.path.isfile(value):
        return True
    joined = os.path.join(os.getcwd(), value)
    return os.path.isfile(joined)


def _read_keys_from_file(path: str) -> List[str]:
    keys: List[str] = []
    try:
        if not path or not os.path.isfile(path):
            return keys
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                k = line.strip()
                if k and not k.startswith("#") and len(k) >= 15:
                    keys.append(k)
    except Exception:
        return []
    return keys


def _parse_keys_from_text(text: str) -> List[str]:
    keys: List[str] = []
    normalized = (text or "").replace("\r\n", "\n").replace(",", "\n")
    for k in normalized.split("\n"):
        k_clean = k.strip()
        if (
            k_clean
            and not k_clean.startswith("#")
            and len(k_clean) >= 15
            and not k_clean.lower().endswith((".txt", ".key", ".keys"))
        ):
            keys.append(k_clean)
    return keys


def load_gemini_keys(key_source: Optional[str] = None) -> List[str]:
    """Đọc danh sách API key từ file text, đường dẫn file, hoặc chuỗi key dán trực tiếp.

    Quan trọng: khi user dán key thô, KHÔNG được ưu tiên/ghi đè bằng keys.txt cứng trên máy.
    """
    keys: List[str] = []
    fallback_paths = [
        r"D:\ADA\fb-automator-core\keys.txt",
        r"D:\ADA\post_page_facebook_tool_api\keys.txt",
        r"D:\ADA\keys.txt",
    ]

    if key_source:
        clean_source = key_source.strip()

        # 1) Đường dẫn file tường minh (tồn tại / có \\ / kết thúc .txt)
        if _looks_like_key_file_path(clean_source):
            candidate_files = [clean_source, os.path.join(os.getcwd(), clean_source)]
            for path in candidate_files:
                keys = _read_keys_from_file(path)
                if keys:
                    logger.info(f"Đã nạp {len(keys)} Gemini keys từ {path}")
                    break

        # 2) Chuỗi key dán trực tiếp (1 key hoặc nhiều dòng/phẩy)
        if not keys:
            keys = _parse_keys_from_text(clean_source)
            if keys:
                logger.info(f"Đã nạp {len(keys)} Gemini keys từ chuỗi dán trực tiếp")

    # 3) Fallback file mặc định / env — chỉ khi chưa có key nào
    if not keys:
        for fp in fallback_paths:
            keys = _read_keys_from_file(fp)
            if keys:
                logger.info(f"Đã nạp {len(keys)} Gemini keys từ fallback {fp}")
                break

    if not keys:
        env_key = os.environ.get("GEMINI_API_KEY")
        if env_key:
            keys = _parse_keys_from_text(env_key)

    # Dedup giữ thứ tự
    seen = set()
    unique: List[str] = []
    for k in keys:
        if k not in seen:
            seen.add(k)
            unique.append(k)
    return unique


def list_available_gemini_models(api_key: Optional[str] = None, key_source: Optional[str] = None) -> List[Dict[str, str]]:
    """
    Truy vấn trực tiếp Google Gemini API để lấy danh sách model thực tế hỗ trợ generateContent.
    """
    keys = []
    if api_key:
        keys.append(api_key.strip())
    if key_source:
        keys.extend(load_gemini_keys(key_source))
    if not keys:
        keys = load_gemini_keys()

    if not keys:
        return []

    excluded = (
        "embedding", "imagen", "veo", "lyria", "tts", "live", "robotics",
        "computer-use", "image", "transcribe", "customtools", "banana"
    )

    import requests
    for key in keys:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models?key={key}"
            resp = requests.get(url, timeout=10)
            if resp.status_code == 200:
                body = resp.json()
                models = []
                for item in body.get("models", []):
                    methods = item.get("supportedGenerationMethods") or []
                    raw_name = str(item.get("name") or "")
                    model_id = raw_name.replace("models/", "")
                    lowered = model_id.lower()
                    if (
                        model_id.startswith("gemini-")
                        and "generateContent" in methods
                        and not any(x in lowered for x in excluded)
                    ):
                        display_name = str(item.get("displayName") or model_id)
                        models.append({
                            "id": model_id,
                            "name": display_name
                        })
                if models:
                    def sort_key(m):
                        mid = m["id"].lower()
                        score = 0
                        if "3.8" in mid: score += 100
                        elif "3.7" in mid: score += 90
                        elif "3.6" in mid: score += 80
                        elif "3.5" in mid: score += 70
                        elif "4" in mid: score += 65
                        elif "3.1" in mid: score += 60
                        elif "3" in mid: score += 55
                        elif "2.5" in mid: score += 50
                        elif "latest" in mid: score += 40
                        if "flash" in mid: score += 10
                        if "pro" in mid: score += 5
                        return -score

                    models.sort(key=sort_key)
                    return models
        except Exception as e:
            logger.warning(f"Lỗi khi truy vấn danh sách model từ Google với key: {e}")
            continue

    return []


def parse_user_gemini_keys(key_source: Optional[str]) -> List[str]:
    """Chỉ đọc key người dùng nhập/chọn — KHÔNG fallback sang keys.txt trên máy (dùng cho kiểm tra key)."""
    clean = (key_source or "").strip()
    if not clean:
        return []
    keys: List[str] = []
    if _looks_like_key_file_path(clean):
        for path in (clean, os.path.join(os.getcwd(), clean)):
            keys = _read_keys_from_file(path)
            if keys:
                break
    if not keys:
        keys = _parse_keys_from_text(clean)
    return list(dict.fromkeys(keys))


def check_gemini_key(key: str) -> Dict[str, str]:
    """Gọi endpoint liệt kê model (không tốn quota sinh nội dung) để biết key còn sống hay đã chết."""
    import requests
    result = {"key": (key or "").strip(), "service": "gemini"}
    try:
        resp = requests.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            params={"key": key, "pageSize": 1},
            timeout=10,
        )
    except Exception as e:
        logger.warning(f"Kiểm tra Gemini key lỗi mạng: {e}")
        return {**result, "status": "UNKNOWN", "message": "Không kết nối được tới Google, thử lại sau."}

    if resp.status_code == 200:
        return {**result, "status": "LIVE", "message": "Key còn sống"}
    if resp.status_code == 429:
        return {**result, "status": "LIMITED", "message": "Key sống nhưng đang bị giới hạn tốc độ / hết quota tạm thời (429)."}

    detail = ""
    try:
        detail = str((resp.json().get("error") or {}).get("message") or "")
    except Exception:
        detail = resp.text[:200]
    lower = detail.lower()
    if resp.status_code in (400, 401, 403):
        if "expired" in lower:
            msg = "Key đã hết hạn."
        elif "leaked" in lower:
            msg = "Key bị Google khóa do bị lộ."
        elif "not valid" in lower or "invalid" in lower or resp.status_code == 401:
            msg = "Key không hợp lệ."
        elif "has not been used" in lower or "disabled" in lower:
            msg = "Project của key chưa bật Generative Language API."
        else:
            msg = detail or f"Key bị từ chối (HTTP {resp.status_code})."
        return {**result, "status": "DEAD", "message": msg}
    return {**result, "status": "UNKNOWN", "message": detail or f"Google trả về HTTP {resp.status_code}."}


def check_pixabay_key(key: str) -> Dict[str, str]:
    import requests
    result = {"key": (key or "").strip(), "service": "pixabay"}
    try:
        resp = requests.get(
            "https://pixabay.com/api/",
            params={"key": key, "q": "nature", "per_page": 3},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=10,
        )
    except Exception as e:
        logger.warning(f"Kiểm tra Pixabay key lỗi mạng: {e}")
        return {**result, "status": "UNKNOWN", "message": "Không kết nối được tới Pixabay, thử lại sau."}
    if resp.status_code == 200:
        return {**result, "status": "LIVE", "message": "Key còn sống"}
    if resp.status_code == 429:
        return {**result, "status": "LIMITED", "message": "Key sống nhưng đang vượt giới hạn request (429)."}
    if resp.status_code in (400, 401, 403):
        return {**result, "status": "DEAD", "message": "Key không hợp lệ hoặc đã bị thu hồi."}
    return {**result, "status": "UNKNOWN", "message": f"Pixabay trả về HTTP {resp.status_code}."}


def generate_status_content(
    prompt: str,
    api_key: Optional[str] = None,
    model: str = "gemini-3.8-flash",
    fallback_keys: Optional[List[str]] = None,
    key_source: Optional[str] = None,
    want_image: bool = False,
) -> Tuple[str, Optional[str]]:
    """
    Gọi Gemini REST API trực tiếp không phụ thuộc thư viện nặng.
    want_image=True: người dùng đã bật cào ảnh → luôn yêu cầu từ khoá ảnh (không để AI tự đoán có cần ảnh hay không).
    Tự động xoay vòng fallback key nếu key chính dính lỗi 429 Rate Limit.
    Khắc phục triệt để hiện tượng bài viết bị ngắt cụt giữa chừng do Gemini 2.5 tiêu hao token vào Thinking.
    """
    all_keys = []
    if api_key:
        all_keys.append(api_key.strip())
    if fallback_keys:
        all_keys.extend([k.strip() for k in fallback_keys if k and k.strip()])
    if not all_keys:
        all_keys = load_gemini_keys(key_source)

    if not all_keys:
        raise ValueError("Không có Gemini API Key hợp lệ.")

    image_rules = (
        "QUY TẮC VỀ HÌNH ẢNH MINH HỌA (RẤT QUAN TRỌNG):\n"
        "- Hãy phân tích prompt của người dùng xem có yêu cầu hoặc ngụ ý cần hình ảnh minh họa hay không (ví dụ: prompt có chứa 'kèm ảnh', 'có hình', 'tìm ảnh', 'cào ảnh', 'ảnh minh họa', hoặc chủ đề yêu cầu ảnh).\n"
        "- Nếu prompt KHÔNG yêu cầu ảnh hoặc không cần ảnh: Hãy ghi [IMAGE_KEYWORD: NONE] ở dòng cuối cùng.\n"
        "- Nếu prompt CÓ yêu cầu hoặc cần ảnh: Hãy ghi [IMAGE_KEYWORD: <2-4 từ khóa tiếng Anh miêu tả hình ảnh phù hợp>] ở dòng cuối cùng (ví dụ: [IMAGE_KEYWORD: coffee shop chill], [IMAGE_KEYWORD: dalat travel], [IMAGE_KEYWORD: vietnam economy]).\n\n"
    )
    if want_image:
        image_rules = (
            "QUY TẮC VỀ HÌNH ẢNH MINH HỌA (BẮT BUỘC):\n"
            "- Bài viết này LUÔN đi kèm 1 ảnh minh họa lấy từ kho ảnh Pixabay.\n"
            "- Dòng cuối cùng PHẢI là [IMAGE_KEYWORD: <2-4 từ khóa tiếng Anh miêu tả cảnh/vật trong ảnh hợp với nội dung bài>] "
            "(ví dụ: [IMAGE_KEYWORD: coffee shop chill], [IMAGE_KEYWORD: dalat travel], [IMAGE_KEYWORD: family dinner]). "
            "Không bao giờ ghi NONE.\n\n"
        )

    system_instruction = (
        "Bạn là một người dùng thật trên Facebook đang đăng status chia sẻ lên trang cá nhân. "
        "Hãy viết bằng tiếng Việt tự nhiên, đời thường, cuốn hút, chèn icon cảm xúc phù hợp và kèm 3-5 hashtag ở cuối.\n"
        "ĐẶC BIỆT LƯU Ý (CỰC KỲ QUAN TRỌNG):\n"
        "- BÀI VIẾT PHẢI HOÀN CHỈNH TỪ ĐẦU ĐẾN CUỐI, TUYỆT ĐỐI KHÔNG ĐƯỢC CẮT NGANG HAY BỎ DỞ CÂU GIỮA CHỪNG.\n"
        "- Kết thúc bài viết bằng dấu câu trọn vẹn, icon và hashtag đầy đủ.\n"
        "- Tuyệt đối KHÔNG tự bịa tên mã nick/profile ảo (như Profile FB, bot, UID), không xưng danh tên máy móc.\n\n"
        + image_rules +
        "Chỉ trả về trực tiếp nội dung bài viết và dòng [IMAGE_KEYWORD: ...] ở cuối, không kèm lời chào mở đầu hay ghi chú nào khác của AI."
    )

    clean_model = (model or "gemini-3.8-flash").strip().lower().replace(" ", "-")
    if clean_model.startswith("models/"):
        clean_model = clean_model.replace("models/", "")

    candidate_models = [clean_model]
    if "pro" in clean_model:
        fallbacks = ["gemini-pro-latest", "gemini-3.1-pro-preview", "gemini-3.8-flash", "gemini-flash-latest"]
    elif "lite" in clean_model:
        fallbacks = ["gemini-flash-lite-latest", "gemini-2.5-flash-lite", "gemini-3.8-flash", "gemini-flash-latest"]
    else:
        # Ưu tiên model còn mở cho user mới; tránh 2.5-flash (thường 404)
        fallbacks = [
            "gemini-flash-latest", "gemini-3.8-flash", "gemini-3-flash-preview", "gemini-2.5-flash",
            "gemini-flash-lite-latest",
        ]

    for fb in fallbacks:
        if fb not in candidate_models:
            candidate_models.append(fb)

    import re
    last_error = None

    # 2 vòng: vòng 2 chỉ chạy khi vòng 1 hỏng vì quá tải tạm thời (429/503) — nghỉ vài giây rồi thử lại
    for attempt in range(2):
        if attempt and not str(last_error or "").startswith(("HTTP 429", "HTTP 503", "HTTP 500")):
            break
        if attempt:
            logger.info("Gemini đang quá tải (%s), nghỉ %ss rồi thử lại...", last_error, GEMINI_RETRY_WAIT)
            time.sleep(GEMINI_RETRY_WAIT)
        for key_index, key in enumerate(all_keys):
            # Key hỏng (401/403) → bỏ luôn. 429: hạn mức tính theo từng model, nên còn key khác thì đổi key cho nhanh,
            # còn đây là key cuối thì vẫn thử các model khác của key này.
            has_next_key = key_index < len(all_keys) - 1
            key_exhausted = False
            for endpoint_model in candidate_models:
                if key_exhausted:
                    break
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{endpoint_model}:generateContent?key={key}"

                # Thử gọi với thinkingBudget: 0 trước để tránh Gemini 2.5 nuốt trọn token vào thinking
                configs_to_try = [
                    {"temperature": 0.85, "maxOutputTokens": 2500, "thinkingConfig": {"thinkingBudget": 0}},
                    {"temperature": 0.85, "maxOutputTokens": 3000}
                ]

                for gen_config in configs_to_try:
                    payload = {
                        "contents": [
                            {
                                "parts": [
                                    {"text": f"{system_instruction}\n\nYêu cầu cụ thể:\n{prompt}"}
                                ]
                            }
                        ],
                        "generationConfig": gen_config
                    }

                    try:
                        req = urllib.request.Request(
                            url,
                            data=json.dumps(payload).encode('utf-8'),
                            headers={'Content-Type': 'application/json'}
                        )
                        with urllib.request.urlopen(req, timeout=GEMINI_TEXT_TIMEOUT) as resp:
                            data = json.loads(resp.read().decode('utf-8'))
                            candidates = data.get('candidates', [])
                            if candidates:
                                cand = candidates[0]
                                finish_reason = cand.get('finishReason', '')
                                parts = cand.get('content', {}).get('parts', [])
                                if parts and 'text' in parts[0]:
                                    raw_text = parts[0]['text'].strip()

                                    # Tách IMAGE_KEYWORD nếu có
                                    image_kw = None
                                    match = re.search(r'\[IMAGE_KEYWORD:\s*([^\]]+)\]', raw_text, re.IGNORECASE)
                                    if match:
                                        val = match.group(1).strip()
                                        if val.upper() != "NONE" and len(val) >= 2:
                                            image_kw = val
                                        raw_text = re.sub(r'\[IMAGE_KEYWORD:\s*[^\]]+\]', '', raw_text, flags=re.IGNORECASE).strip()
                                    else:
                                        # Dọn dẹp trường hợp keyword bị cắt dở ở cuối
                                        raw_text = re.sub(r'\[IMAGE_KEYWORD:.*$', '', raw_text, flags=re.IGNORECASE).strip()

                                    # Nếu chẳng may dính MAX_TOKENS và câu bị ngắt lửng mà còn key/model khác, thử lại
                                    if finish_reason == 'MAX_TOKENS' and len(raw_text) < 150:
                                        logger.warning(f"Model {endpoint_model} bị MAX_TOKENS và độ dài chỉ {len(raw_text)} ký tự, thử cấu hình tiếp theo...")
                                        continue

                                    return (raw_text, image_kw)
                    except urllib.error.HTTPError as e:
                        last_error = f"HTTP {e.code}: {e.reason}"
                        # Nếu lỗi do model không hỗ trợ thinkingConfig (HTTP 400), thử cấu hình tiếp theo
                        if e.code == 400 and "thinkingConfig" in gen_config:
                            continue
                        logger.warning(f"Model {endpoint_model} với key ...{key[-4:]} lỗi {last_error}")
                        if e.code in (401, 403) or (e.code == 429 and has_next_key):
                            key_exhausted = True
                        break
                    except Exception as e:
                        last_error = str(e)
                        logger.warning(f"Lỗi gọi Gemini API ({endpoint_model}): {e}")
                        break

    raise RuntimeError(f"Không thể sinh nội dung từ Gemini: {last_error}")


# ==============================================================================
# 2. IMAGE SCRAPER & FETCHER SERVICE
# ==============================================================================

def save_optimized_image(content: bytes, save_dir: str) -> Optional[str]:
    """
    Xác thực dữ liệu tải về thực sự là ảnh hợp lệ bằng Pillow.
    Chuẩn hóa sang RGB (loại bỏ alpha/palette), nén về kích thước hợp lý (tối đa 1920px),
    và lưu thành file JPEG chất lượng cao để hiển thị nhanh trên Web và upload Facebook mượt mà.
    Tuyệt đối chặn các file không phải ảnh (PDF, HTML, tài liệu, file hỏng...).
    """
    if not content or len(content) < 1024:
        return None
    try:
        import io
        import uuid
        from PIL import Image

        img_buffer = io.BytesIO(content)
        with Image.open(img_buffer) as test_img:
            img_format = test_img.format
            if not img_format or img_format.upper() in ["PDF", "MPO", "SVG", "TIFF"]:
                return None
            width, height = test_img.size
            if width < 100 or height < 100:
                return None

            img = test_img
            if img.mode in ("RGBA", "LA", "P"):
                bg = Image.new("RGB", img.size, (255, 255, 255))
                if img.mode == "P":
                    img = img.convert("RGBA")
                bg.paste(img, mask=img.split()[-1] if "A" in img.mode else None)
                img = bg
            elif img.mode != "RGB":
                img = img.convert("RGB")

            # Giới hạn kích thước tối đa 1920px để tránh file dung lượng quá lớn
            max_size = 1920
            if max(width, height) > max_size:
                img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)

            os.makedirs(save_dir, exist_ok=True)
            filename = f"post_img_{uuid.uuid4().hex[:10]}.jpg"
            target_path = os.path.join(save_dir, filename)
            img.save(target_path, format="JPEG", quality=88, optimize=True)
            return os.path.abspath(target_path)
    except Exception as e:
        logger.warning(f"Dữ liệu tải về không phải ảnh hợp lệ hoặc lỗi xử lý: {e}")
        return None


def search_wikimedia_images_direct(keyword: str) -> list[str]:
    """Tìm danh sách URL ảnh thực tế trên Wikimedia Commons (loại trừ tài liệu PDF, audio, video)."""
    try:
        import requests
        import urllib.parse
        url = "https://commons.wikimedia.org/w/api.php"
        headers = {"User-Agent": "FBAutoPostApp/1.0 (dev@fbautomation.local)"}
        params = {
            "action": "query",
            "format": "json",
            "list": "search",
            "srsearch": keyword,
            "srnamespace": 6,
            "srlimit": 10
        }
        res = requests.get(url, params=params, headers=headers, timeout=12)
        if res.status_code != 200:
            return []

        search_items = res.json().get("query", {}).get("search", [])
        if not search_items:
            return []

        valid_urls = []
        for item in search_items:
            title = (item.get("title") or "").strip()
            title_lower = title.lower()
            if any(title_lower.endswith(ext) for ext in [".pdf", ".djvu", ".tif", ".tiff", ".svg", ".webm", ".ogv", ".ogg", ".mp3", ".mid"]):
                continue

            info_params = {
                "action": "query",
                "format": "json",
                "prop": "imageinfo",
                "titles": title,
                "iiprop": "url|mime|mediatype|size"
            }
            res_info = requests.get(url, params=info_params, headers=headers, timeout=10)
            if res_info.status_code == 200:
                pages = res_info.json().get("query", {}).get("pages", {})
                for _, pdata in pages.items():
                    imageinfo = pdata.get("imageinfo", [])
                    if imageinfo:
                        info = imageinfo[0]
                        mediatype = (info.get("mediatype") or "").upper()
                        mime = (info.get("mime") or "").lower()
                        img_url = info.get("url") or ""

                        if mediatype == "BITMAP" and mime in ("image/jpeg", "image/png", "image/webp"):
                            parsed_path = urllib.parse.urlparse(img_url).path.lower()
                            if any(parsed_path.endswith(ext) for ext in [".jpg", ".jpeg", ".png", ".webp"]):
                                valid_urls.append(img_url)

        if valid_urls:
            random.shuffle(valid_urls)
        return valid_urls
    except Exception as e:
        logger.warning(f"Lỗi tìm ảnh Wikimedia: {e}")
        return []


# Map offline VN → EN cho các từ khóa ảnh phổ biến (khi Gemini lỗi / chưa có key)
_VN_PIXABAY_GLOSSARY = {
    "mưa": "rain weather",
    "mua": "rain weather",
    "nắng": "sunny sunshine",
    "nang": "sunny sunshine",
    "biển": "ocean beach sea",
    "bien": "ocean beach sea",
    "núi": "mountain landscape",
    "nui": "mountain landscape",
    "rừng": "forest trees nature",
    "rung": "forest trees nature",
    "hoa": "flowers blossom",
    "cà phê": "coffee cafe",
    "ca phe": "coffee cafe",
    "cafe": "coffee cafe",
    "du lịch": "travel vacation",
    "du lich": "travel vacation",
    "việt nam": "vietnam travel",
    "viet nam": "vietnam travel",
    "đà lạt": "dalat vietnam",
    "da lat": "dalat vietnam",
    "sài gòn": "saigon city",
    "sai gon": "saigon city",
    "hà nội": "hanoi vietnam",
    "ha noi": "hanoi vietnam",
    "thức ăn": "food delicious",
    "thuc an": "food delicious",
    "ăn uống": "food restaurant",
    "an uong": "food restaurant",
    "gia đình": "family happy",
    "gia dinh": "family happy",
    "bạn bè": "friends together",
    "ban be": "friends together",
    "công việc": "office work",
    "cong viec": "office work",
    "deadline": "office stress work",
    "tình yêu": "love couple romantic",
    "tinh yeu": "love couple romantic",
    "xe": "car vehicle",
    "mèo": "cat cute",
    "meo": "cat cute",
    "chó": "dog cute",
    "cho": "dog cute",
    "trời mưa": "rainy weather storm",
    "troi mua": "rainy weather storm",
    "ban đêm": "night city lights",
    "ban dem": "night city lights",
}


def _is_ascii_english_query(text: str) -> bool:
    import re
    return bool(re.fullmatch(r"[A-Za-z0-9 ,\-_/]+", text or ""))


def _normalize_ascii_keywords(text: str, max_words: int = 5) -> str:
    import re
    out = (text or "").strip().strip("\"'`").replace("\n", " ")
    out = re.sub(r"[#\[\]\(\)\{\}]", " ", out)
    out = re.sub(r"[^A-Za-z0-9 \-]", " ", out)
    out = re.sub(r"\s+", " ", out).strip()
    words = [w for w in out.split() if len(w) > 1][:max_words]
    return " ".join(words)


def _offline_vn_to_pixabay_keywords(raw: str) -> str:
    """Dịch offline VN→EN bằng glossary; không khớp thì trả rỗng."""
    import re
    import unicodedata

    def fold(s: str) -> str:
        s = (s or "").lower().strip()
        s = "".join(
            c for c in unicodedata.normalize("NFD", s)
            if unicodedata.category(c) != "Mn"
        )
        return re.sub(r"\s+", " ", s).strip()

    cleaned = re.sub(r"\s+", " ", (raw or "").replace("\n", " ")).strip().lower()
    if not cleaned:
        return ""

    # Khớp cụm dài trước
    folded_full = fold(cleaned)
    for vn, en in sorted(_VN_PIXABAY_GLOSSARY.items(), key=lambda x: -len(x[0])):
        if fold(vn) == folded_full or vn in cleaned or fold(vn) in folded_full:
            return en

    # Ghép từng token đã biết
    tokens = re.findall(r"[\w]+", folded_full, flags=re.UNICODE)
    mapped = []
    for tok in tokens:
        hit = _VN_PIXABAY_GLOSSARY.get(tok)
        if not hit:
            # thử không dấu đã fold sẵn
            for vn, en in _VN_PIXABAY_GLOSSARY.items():
                if fold(vn) == tok:
                    hit = en
                    break
        if hit:
            mapped.extend(hit.split())
    if mapped:
        # unique giữ thứ tự
        seen = set()
        words = []
        for w in mapped:
            if w not in seen:
                seen.add(w)
                words.append(w)
        return " ".join(words[:5])
    return ""


def optimize_pixabay_keyword(
    raw_query: str,
    api_keys: Optional[List[str]] = None,
    model: str = "gemini-2.0-flash",
) -> str:
    """
    Đưa raw_query về 2–5 từ khóa tiếng Anh tối ưu Pixabay.
    Ưu tiên Gemini; nếu lỗi/không key → glossary VN offline; tuyệt đối không trả tiếng Việt.
    """
    import re

    cleaned = (raw_query or "").replace("\n", " ").strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        return ""

    # Đã là English ngắn → dùng luôn
    if len(cleaned) <= 48 and _is_ascii_english_query(cleaned):
        return _normalize_ascii_keywords(cleaned) or cleaned[:80]

    keys = [k.strip() for k in (api_keys or []) if k and str(k).strip()]
    if not keys:
        keys = load_gemini_keys()

    instruction = (
        "Translate and convert the user text into a Pixabay stock-photo search query.\n"
        "CRITICAL RULES:\n"
        "- Output MUST be English only (ASCII letters).\n"
        "- Output ONLY 2 to 5 short English keywords, space-separated.\n"
        "- Translate Vietnamese if needed (e.g. 'mưa' -> 'rain weather').\n"
        "- No quotes, punctuation, hashtags, or explanation.\n"
        "- Focus on visual subjects suitable for photos.\n"
        f"User text:\n{cleaned}"
    )

    candidate_models = [
        (model or "gemini-2.0-flash").strip().lower().replace(" ", "-"),
        "gemini-2.0-flash",
        "gemini-2.5-flash",
        "gemini-flash-latest",
        "gemini-1.5-flash",
        "gemini-3.8-flash",
    ]
    seen = set()
    models = []
    for m in candidate_models:
        if m.startswith("models/"):
            m = m.replace("models/", "")
        if m and m not in seen:
            seen.add(m)
            models.append(m)

    for key in keys:
        for endpoint_model in models:
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{endpoint_model}:generateContent?key={key}"
            )
            configs = [
                {"temperature": 0.1, "maxOutputTokens": 48, "thinkingConfig": {"thinkingBudget": 0}},
                {"temperature": 0.1, "maxOutputTokens": 48},
            ]
            for gen_config in configs:
                payload = {
                    "contents": [{"parts": [{"text": instruction}]}],
                    "generationConfig": gen_config,
                }
                try:
                    req = urllib.request.Request(
                        url,
                        data=json.dumps(payload).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                    )
                    with urllib.request.urlopen(req, timeout=25) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                    parts = (
                        (data.get("candidates") or [{}])[0]
                        .get("content", {})
                        .get("parts")
                        or []
                    )
                    if not parts or "text" not in parts[0]:
                        continue
                    optimized = _normalize_ascii_keywords(parts[0]["text"])
                    if optimized and _is_ascii_english_query(optimized):
                        logger.info(
                            f"Gemini tối ưu từ khóa Pixabay: '{cleaned[:60]}' → '{optimized}'"
                        )
                        return optimized
                except urllib.error.HTTPError as e:
                    # Model không hỗ trợ thinkingConfig → thử config tiếp
                    if e.code == 400 and "thinkingConfig" in gen_config:
                        continue
                    logger.warning(f"Tối ưu từ khóa Gemini ({endpoint_model}) HTTP {e.code}")
                    break
                except Exception as e:
                    logger.warning(f"Tối ưu từ khóa Gemini ({endpoint_model}) lỗi: {e}")
                    continue

    # Fallback offline VN → EN
    offline = _offline_vn_to_pixabay_keywords(cleaned)
    if offline:
        logger.info(f"Offline glossary Pixabay: '{cleaned[:60]}' → '{offline}'")
        return offline

    # Còn lại: chỉ giữ token ASCII nếu có; không trả tiếng Việt cho Pixabay
    ascii_only = _normalize_ascii_keywords(cleaned)
    if ascii_only:
        return ascii_only

    logger.warning(
        f"Không tối ưu được từ khóa tiếng Anh từ '{cleaned[:60]}', dùng fallback 'nature landscape'"
    )
    return "nature landscape"


def generate_image_keywords(
    prompt: str,
    count: int,
    api_keys: Optional[List[str]] = None,
    model: str = "gemini-3.8-flash",
) -> List[str]:
    """1 lượt gọi Gemini: từ prompt tạo tối đa `count` (≤ MAX_IMAGE_KEYWORDS) cụm từ khoá Pixabay tiếng Anh
    KHÁC NHAU (mỗi cụm 2–4 từ, cùng chủ đề nhưng khác cảnh/góc). Lỗi hết → từ điển Việt–Anh offline."""
    import re

    cleaned = re.sub(r"\s+", " ", (prompt or "").replace("\n", " ")).strip()
    if not cleaned:
        return []
    n = max(1, min(MAX_IMAGE_KEYWORDS, int(count or 1)))
    keys = [k.strip() for k in (api_keys or []) if k and str(k).strip()] or load_gemini_keys()

    instruction = (
        f"A user will publish {n} different Facebook posts about this topic:\n{cleaned[:1500]}\n\n"
        f"Write {n} DIFFERENT Pixabay stock-photo search queries to illustrate those posts.\n"
        "Rules: English only (ASCII), 2 to 4 concrete visual words each (objects, scenes, people, places), "
        "same topic but varied subjects/angles, no hashtags, no punctuation.\n"
        'Return ONLY a JSON array of strings, e.g. ["coffee cup morning", "cafe interior", "barista latte art"].'
    )
    clean_model = (model or "gemini-3.8-flash").strip().lower().replace(" ", "-").replace("models/", "")
    # Ưu tiên bản lite (nhanh, hạn mức riêng) để không tranh hạn mức với luồng viết bài
    models = list(dict.fromkeys(["gemini-flash-lite-latest", "gemini-2.5-flash-lite", clean_model, "gemini-flash-latest"]))

    for key_index, key in enumerate(keys):
        has_next_key = key_index < len(keys) - 1
        for endpoint_model in models:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{endpoint_model}:generateContent?key={key}"
            payload = {
                "contents": [{"parts": [{"text": instruction}]}],
                "generationConfig": {
                    "temperature": 0.7,
                    "maxOutputTokens": 64 + 24 * n,
                    "thinkingConfig": {"thinkingBudget": 0},
                },
            }
            try:
                req = urllib.request.Request(
                    url, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"}
                )
                with urllib.request.urlopen(req, timeout=GEMINI_TEXT_TIMEOUT) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                parts = ((data.get("candidates") or [{}])[0].get("content", {}).get("parts") or [])
                text = parts[0].get("text", "") if parts else ""
                match = re.search(r"\[.*\]", text, re.S)
                items = json.loads(match.group(0)) if match else []
                result: List[str] = []
                for item in items if isinstance(items, list) else []:
                    kw = _normalize_ascii_keywords(str(item), max_words=4).lower()
                    if kw and _is_ascii_english_query(kw) and kw not in result:
                        result.append(kw)
                if result:
                    logger.info(f"AI tạo {len(result)} từ khoá ảnh: {result[:6]}")
                    return result[:n]
            except urllib.error.HTTPError as e:
                logger.warning(f"Tạo từ khoá ảnh ({endpoint_model}, key ...{key[-4:]}) HTTP {e.code}")
                if e.code in (401, 403) or (e.code == 429 and has_next_key):
                    break  # key hỏng / hết hạn mức mà còn key khác → đổi key; key cuối thì thử model khác
            except Exception as e:
                logger.warning(f"Tạo từ khoá ảnh ({endpoint_model}) lỗi: {e}")

    fallback = _english_fallback_keyword(cleaned)
    logger.warning(f"AI không tạo được từ khoá ảnh, dùng tạm '{fallback}'")
    return [fallback]


def _english_fallback_keyword(text: str) -> str:
    """Từ khoá Pixabay tiếng Anh khi không có AI: từ điển Việt–Anh; câu vốn tiếng Anh thì giữ nguyên.
    Không bao giờ trả tiếng Việt bỏ dấu (vd 'doi buon') vì Pixabay tìm ra ảnh lạc đề."""
    text = (text or "").strip()
    if _is_ascii_english_query(text):
        kw = _normalize_ascii_keywords(text, max_words=4)
        if kw:
            return kw
    return _offline_vn_to_pixabay_keywords(text) or "lifestyle daily life"


def fetch_pixabay_image(
    keyword: str,
    pixabay_key: Optional[str],
    save_dir: Optional[str] = None,
    exclude_ids: Optional[set] = None,
) -> Optional[str]:
    """Chỉ dùng Pixabay (không gọi Gemini): tải 1 ảnh theo từ khoá, không ra thì nới rộng dần từ khoá.
    exclude_ids dùng chung cả lượt để các bài không trùng ảnh."""
    if not pixabay_key or not str(pixabay_key).strip():
        return None
    query = (keyword or "").strip()
    if not _is_ascii_english_query(query):
        query = _english_fallback_keyword(query)
    words = _normalize_ascii_keywords(query, max_words=4).split()
    if not words:
        return None
    save_dir = save_dir or str(UPLOADS_DIR / "posts")
    candidates = list(dict.fromkeys([" ".join(words), " ".join(words[:2]), words[0]]))
    for q in candidates:
        paths = search_and_download_pixabay_images(q, str(pixabay_key).strip(), save_dir, 1, exclude_ids)
        if paths:
            return paths[0]
    return None


def search_and_download_pixabay_images(
    query: str,
    pixabay_key: str,
    save_dir: str,
    count: int,
    exclude_ids: Optional[set] = None,
) -> List[str]:
    """Tìm Pixabay theo từ khóa, tải tối đa `count` ảnh KHÁC NHAU (bỏ ảnh có id trong exclude_ids).

    exclude_ids được cập nhật thêm id các ảnh vừa tải (để gọi tiếp với từ khóa khác không bị trùng).
    """
    if not pixabay_key or pixabay_key == "ĐIỀN_KEY_PIXABAY_VÀO_ĐÂY" or count <= 0:
        return []
    exclude_ids = exclude_ids if exclude_ids is not None else set()
    try:
        os.makedirs(save_dir, exist_ok=True)
        import requests
        import urllib.parse
        from concurrent.futures import ThreadPoolExecutor

        per_page = max(20, min(200, count * 3))
        url = (
            f"https://pixabay.com/api/?key={pixabay_key}"
            f"&q={urllib.parse.quote_plus(query)}&image_type=photo&per_page={per_page}&safesearch=true&lang=en"
        )
        resp = requests.get(url, headers={'User-Agent': 'Mozilla/5.0'}, timeout=12)
        if resp.status_code != 200:
            logger.info(f"Pixabay trả mã {resp.status_code} cho '{query}'")
            return []
        hits = [h for h in (resp.json().get('hits', []) or []) if h.get('id') not in exclude_ids]
        random.shuffle(hits)

        def _download(hit) -> Optional[str]:
            image_url = hit.get('largeImageURL') or hit.get('webformatURL')
            if not image_url:
                return None
            try:
                img_resp = requests.get(image_url, headers={'User-Agent': 'Mozilla/5.0'}, timeout=15)
                if img_resp.status_code == 200:
                    return save_optimized_image(img_resp.content, save_dir)
            except Exception as e:
                logger.warning(f"Pixabay: lỗi tải ảnh {hit.get('id')}: {e}")
            return None

        saved: List[str] = []
        # Tải song song theo từng đợt; ảnh lỗi thì lấy hit tiếp theo bù vào
        with ThreadPoolExecutor(max_workers=4) as pool:
            pos = 0
            while len(saved) < count and pos < len(hits):
                batch = hits[pos:pos + (count - len(saved))]
                pos += len(batch)
                for hit, path in zip(batch, pool.map(_download, batch)):
                    if path:
                        saved.append(path)
                        exclude_ids.add(hit.get('id'))
        logger.info(f"Pixabay: tải {len(saved)}/{count} ảnh cho '{query}'")
        return saved
    except Exception as e:
        logger.error(f"Lỗi tải ảnh Pixabay: {e}")
        return []


def search_and_download_pixabay_image(query: str, pixabay_key: str, save_dir: str) -> Optional[str]:
    """Tìm ảnh trên Pixabay theo từ khóa và tải đúng 1 ảnh về thư mục máy."""
    if not pixabay_key or pixabay_key == "ĐIỀN_KEY_PIXABAY_VÀO_ĐÂY":
        return None
    try:
        os.makedirs(save_dir, exist_ok=True)
        import requests
        import urllib.parse
        encoded_q = urllib.parse.quote_plus(query)
        # Lấy vài hit rồi tải đúng 1 ảnh thành công đầu tiên
        url = (
            f"https://pixabay.com/api/?key={pixabay_key}"
            f"&q={encoded_q}&image_type=photo&per_page=10&safesearch=true&lang=en"
        )
        resp = requests.get(url, headers={'User-Agent': 'Mozilla/5.0'}, timeout=12)
        if resp.status_code == 200:
            data = resp.json()
            hits = data.get('hits', []) or []
            if hits:
                random.shuffle(hits)
                for chosen in hits:
                    image_url = chosen.get('largeImageURL') or chosen.get('webformatURL')
                    if image_url:
                        img_resp = requests.get(image_url, headers={'User-Agent': 'Mozilla/5.0'}, timeout=15)
                        if img_resp.status_code == 200:
                            saved = save_optimized_image(img_resp.content, save_dir)
                            if saved:
                                logger.info(f"Pixabay: đã tải 1 ảnh cho '{query}' → {saved}")
                                return saved
        logger.info(f"Pixabay: không tìm thấy ảnh cho '{query}'")
        return None
    except Exception as e:
        logger.error(f"Lỗi tải ảnh Pixabay: {e}")
        return None


def generate_and_save_gemini_image(
    query: str,
    api_keys: Optional[List[str]] = None,
    save_dir: Optional[str] = None,
) -> Optional[str]:
    """
    Nhờ Gemini/Imagen tạo đúng 1 ảnh theo từ khóa, lưu về máy.
    Thử lần lượt: Imagen predict → Gemini native image (responseModalities).
    """
    import base64

    keys = [k.strip() for k in (api_keys or []) if k and str(k).strip()]
    if not keys:
        keys = load_gemini_keys()
    if not keys:
        logger.warning("Gemini image: không có API key.")
        return None

    if not save_dir:
        save_dir = str(UPLOADS_DIR / "posts")
    os.makedirs(save_dir, exist_ok=True)

    clean_query = (query or "").strip()
    if not clean_query:
        return None

    image_prompt = (
        f"Create one high-quality photorealistic photo for a Facebook status post about: {clean_query}. "
        "Single image only, natural lighting, no text overlay, no watermark, no logo, no collage."
    )

    def _save_b64(b64_data: str) -> Optional[str]:
        try:
            raw = base64.b64decode(b64_data)
            return save_optimized_image(raw, save_dir)
        except Exception as e:
            logger.warning(f"Gemini image: không decode/lưu được base64: {e}")
            return None

    # ── A) Imagen :predict (sampleCount=1) ──
    imagen_models = [
        "imagen-3.0-generate-002",
        "imagen-3.0-generate-001",
        "imagen-4.0-generate-001",
    ]
    for key in keys:
        for model_id in imagen_models:
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model_id}:predict?key={key}"
            )
            payload = {
                "instances": [{"prompt": image_prompt}],
                "parameters": {"sampleCount": 1},
            }
            try:
                req = urllib.request.Request(
                    url,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=90) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                preds = data.get("predictions") or []
                for pred in preds:
                    b64 = (
                        pred.get("bytesBase64Encoded")
                        or pred.get("image", {}).get("bytesBase64Encoded")
                    )
                    if b64:
                        saved = _save_b64(b64)
                        if saved:
                            logger.info(f"Gemini Imagen ({model_id}): đã tạo 1 ảnh → {saved}")
                            return saved
            except urllib.error.HTTPError as e:
                logger.warning(f"Imagen {model_id} key ...{key[-4:]} HTTP {e.code}")
                if e.code in (401, 403):
                    break
                continue
            except Exception as e:
                logger.warning(f"Imagen {model_id} lỗi: {e}")
                continue

    # ── B) Gemini native image (responseModalities IMAGE) ──
    flash_models = [
        "gemini-2.0-flash-preview-image-generation",
        "gemini-2.0-flash-exp-image-generation",
        "gemini-2.5-flash-image-preview",
    ]
    for key in keys:
        for model_id in flash_models:
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model_id}:generateContent?key={key}"
            )
            payload = {
                "contents": [{"parts": [{"text": image_prompt}]}],
                "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]},
            }
            try:
                req = urllib.request.Request(
                    url,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req, timeout=90) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                for cand in data.get("candidates") or []:
                    for part in (cand.get("content") or {}).get("parts") or []:
                        inline = part.get("inlineData") or part.get("inline_data") or {}
                        b64 = inline.get("data")
                        mime = (inline.get("mimeType") or inline.get("mime_type") or "").lower()
                        if b64 and (not mime or mime.startswith("image/")):
                            saved = _save_b64(b64)
                            if saved:
                                logger.info(f"Gemini flash-image ({model_id}): đã tạo 1 ảnh → {saved}")
                                return saved
            except urllib.error.HTTPError as e:
                logger.warning(f"Gemini image {model_id} key ...{key[-4:]} HTTP {e.code}")
                if e.code in (401, 403):
                    break
                continue
            except Exception as e:
                logger.warning(f"Gemini image {model_id} lỗi: {e}")
                continue

    logger.warning(f"Gemini: không tạo được ảnh cho '{clean_query}'")
    return None


def crawl_or_fetch_image(
    query: str,
    pixabay_key: Optional[str] = None,
    save_dir: Optional[str] = None,
    gemini_keys: Optional[List[str]] = None,
) -> Optional[str]:
    """
    Lấy đúng 1 ảnh minh họa theo từ khóa:
      1) Gemini/glossary tối ưu từ khóa → tiếng Anh
      2) Có Pixabay key → tìm Pixabay (thử vài biến thể)
      3) Không có key / Pixabay không ra ảnh → nhờ Gemini tạo 1 ảnh
    """
    clean_query = (query or "").replace("[", "").replace("]", "").replace('"', '').replace("'", "").strip()
    if not clean_query:
        return None

    if not save_dir:
        save_dir = str(UPLOADS_DIR / "posts")
    os.makedirs(save_dir, exist_ok=True)

    keys = [k for k in (gemini_keys or []) if k]
    if not keys:
        keys = load_gemini_keys()

    optimized = optimize_pixabay_keyword(clean_query, api_keys=keys)
    candidates = []
    for q in (optimized, clean_query if _is_ascii_english_query(clean_query) else ""):
        q = (q or "").strip()
        if q and q not in candidates:
            candidates.append(q)
    # Thêm từ đầu tiên của bản tối ưu (broaden search)
    if optimized:
        first = optimized.split()[0]
        if first and first not in candidates:
            candidates.append(first)

    # 1. Ưu tiên Pixabay nếu có key
    if pixabay_key and str(pixabay_key).strip():
        pk = str(pixabay_key).strip()
        for q in candidates:
            img_path = search_and_download_pixabay_image(q, pk, save_dir)
            if img_path and os.path.isfile(img_path):
                return img_path
        logger.info("Pixabay không có ảnh (hoặc lỗi) → fallback Gemini.")

    # 2. Fallback Gemini — đúng 1 ảnh (dùng từ khóa đã tối ưu)
    if keys:
        prompt_for_image = optimized or clean_query
        img_path = generate_and_save_gemini_image(prompt_for_image, api_keys=keys, save_dir=save_dir)
        if img_path and os.path.isfile(img_path):
            return img_path

    return None


# ==============================================================================
# 3. VIDEO SCANNER & HASH DEDUPLICATION
# ==============================================================================

REELS_EXTENSIONS = {'.mp4', '.mov'}
IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp'}
# Tab Story: Hỗ trợ cả video (.mp4, .mov) và hình ảnh (.jpg, .jpeg, .png, .webp)
# Sử dụng cơ chế Explicit Wait thông minh để đợi Facebook transcoding video xong mới bấm chia sẻ.
STORY_EXTENSIONS = REELS_EXTENSIONS | IMAGE_EXTENSIONS

# Cache hash theo (đường dẫn, kích thước, mtime): quét lại thư mục (Gán thư mục / Đăng ngay / chiến dịch) không phải
# đọc lại file chưa đổi. 300 nick × vài chục video trước đây đọc lại hàng GB mỗi lần bấm "Gán thư mục tự động".
_HASH_CACHE: Dict[str, Any] = {}
_HASH_CACHE_LOCK = threading.Lock()
_HASH_CACHE_MAX = 50000
# Số thư mục nick quét song song khi gán thư mục hàng loạt (đọc đĩa là chính → thread)
MAP_SCAN_WORKERS = 8


def calculate_file_hash(file_path: str, chunk_size: int = 65536) -> str:
    """Tính mã MD5 nhanh của video để kiểm tra trùng lặp (có cache khi file không đổi)."""
    try:
        st = os.stat(file_path)
        sig = (st.st_size, st.st_mtime_ns)
    except OSError:
        sig = None
    if sig is not None:
        with _HASH_CACHE_LOCK:
            hit = _HASH_CACHE.get(file_path)
        if hit and hit[0] == sig:
            return hit[1]
    value = _calculate_file_hash_uncached(file_path, chunk_size)
    if sig is not None and value:
        with _HASH_CACHE_LOCK:
            if len(_HASH_CACHE) >= _HASH_CACHE_MAX:
                _HASH_CACHE.clear()
            _HASH_CACHE[file_path] = (sig, value)
    return value


def _calculate_file_hash_uncached(file_path: str, chunk_size: int = 65536) -> str:
    hasher = hashlib.md5()
    try:
        with open(file_path, 'rb') as f:
            # Băm 2MB đầu, 2MB giữa và 2MB cuối nếu file lớn để tốc độ cực nhanh
            file_size = os.path.getsize(file_path)
            if file_size > 10 * 1024 * 1024:
                # Đọc 2MB đầu
                hasher.update(f.read(2 * 1024 * 1024))
                # Nhảy tới giữa
                f.seek(file_size // 2)
                hasher.update(f.read(2 * 1024 * 1024))
                # Nhảy tới cuối
                f.seek(max(0, file_size - 2 * 1024 * 1024))
                hasher.update(f.read(2 * 1024 * 1024))
            else:
                for chunk in iter(lambda: f.read(chunk_size), b""):
                    hasher.update(chunk)
        return hasher.hexdigest()
    except Exception as e:
        logger.error(f"Lỗi tính hash {file_path}: {e}")
        return ""


def scan_folder_media(folder_path: str, post_type: str = 'reels') -> List[Dict[str, Any]]:
    """
    Quét thư mục lấy danh sách media khả dụng kèm mã băm và kích thước:
    - Tab Reels: chỉ đếm video (.mp4, .mov) theo quy tắc VR-M03-MAP-01
    - Tab Story: chỉ đếm hình ảnh (.jpg, .jpeg, .png, .webp), loại trừ video để chống treo web
    - Tự động bỏ qua hoàn toàn các file rác (.txt, .ini, .db...)
    """
    if not os.path.isdir(folder_path):
        return []

    valid_extensions = STORY_EXTENSIONS if post_type.lower() == 'story' else REELS_EXTENSIONS

    results = []
    for root, _, files in os.walk(folder_path):
        for f in files:
            ext = os.path.splitext(f)[1].lower()
            if ext in valid_extensions:
                full_path = os.path.join(root, f)
                try:
                    file_size = os.path.getsize(full_path)
                    # File ảnh tối thiểu 5KB, video tối thiểu 100KB, tối đa 500MB
                    min_size = 5120 if ext in IMAGE_EXTENSIONS else 102400
                    if min_size < file_size < 524288000:
                        file_hash = calculate_file_hash(full_path)
                        results.append({
                            'filename': f,
                            'path': full_path,
                            'size': file_size,
                            'hash': file_hash,
                            'type': 'image' if ext in IMAGE_EXTENSIONS else 'video',
                        })
                except Exception:
                    pass
    return results


def normalize_string_key(s: str) -> str:
    """Loại bỏ toàn bộ khoảng trắng thừa và ký tự đặc biệt, đưa về chữ thường để so khớp thông minh."""
    if not s:
        return ""
    return "".join(s.lower().replace("-", "").replace("_", "").split())


def auto_map_accounts_to_subfolders(
    master_folder: str,
    accounts: List[Dict[str, Any]],
    post_type: str = 'reels',
    check_duplicate: bool = True,
    posted_hashes_map: Optional[Dict[str, Set[str]]] = None
) -> List[Dict[str, Any]]:
    """
    Cơ chế ánh xạ thông minh (Smart Name Matching - BR-M03-PUB-01):
    1. So khớp [Tên tài khoản FB] với [Tên thư mục con]:
       - Không phân biệt chữ hoa/chữ thường (Case-insensitive)
       - Bỏ qua khoảng trắng thừa (Ví dụ: "Nguyen Van A" -> "nguyen van a" hoặc "NguyenVanA")
    2. Hoặc so khớp chính xác UID tài khoản với tên thư mục con.
    3. Nếu không tìm thấy thư mục con nào trùng tên, hệ thống BẮT BUỘC bỏ qua tài khoản đó,
       để trống ô đường dẫn và giữ nguyên trạng thái chưa gán ('--').
       TUYỆT ĐỐI KHÔNG gán nhầm hoặc gán xoay vòng round-robin.
    4. Kiểm tra mã hash để tính đúng số media CHƯA ĐĂNG (khả dụng thực tế) nếu bật check_duplicate.
    """
    if not os.path.isdir(master_folder):
        return []

    # Chuẩn hoá tên thư mục con 1 lần (trước đây chuẩn hoá lại cho từng nick: 300 nick × 300 thư mục)
    subdirs = []
    with os.scandir(master_folder) as it:
        for entry in it:
            try:
                if entry.is_dir():
                    subdirs.append((entry.path, normalize_string_key(entry.name)))
            except OSError:
                continue

    def _match(uid: str, name: str) -> Optional[str]:
        norm_name = normalize_string_key(name)
        norm_uid = normalize_string_key(uid)
        # BR-M03-PUB-01: Tìm thư mục con khớp tên hoặc UID (giữ đúng thứ tự ưu tiên cũ)
        for path, norm_base in subdirs:
            if norm_name and norm_name == norm_base:
                return path
            if norm_uid and (norm_uid == norm_base or norm_uid in norm_base):
                return path
        return None

    matched = []
    for acc in accounts:
        uid = str(acc.get('uid', '')).strip()
        name = str(acc.get('name', '')).strip()
        matched.append((uid, name, _match(uid, name)))

    # Quét các thư mục đã khớp song song (mỗi thư mục chỉ quét 1 lần dù nhiều nick trùng thư mục)
    unique_dirs = list(dict.fromkeys(d for _, _, d in matched if d))
    scanned: Dict[str, List[Dict[str, Any]]] = {}
    if unique_dirs:
        from concurrent.futures import ThreadPoolExecutor

        workers = max(1, min(MAP_SCAN_WORKERS, len(unique_dirs)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for d, files in zip(unique_dirs, pool.map(lambda p: scan_folder_media(p, post_type=post_type), unique_dirs)):
                scanned[d] = files

    posted_map = posted_hashes_map or {}
    mappings = []
    for uid, name, matched_dir in matched:
        if matched_dir:
            media_files = scanned.get(matched_dir, [])
            total_count = len(media_files)

            # Lọc theo anti-duplicate
            nick_hashes = posted_map.get(uid, set())
            unposted = [
                f for f in media_files
                if not (check_duplicate and f.get('hash') and f['hash'] in nick_hashes)
            ]
            available_count = len(unposted)
            all_posted = bool(total_count > 0 and available_count == 0 and check_duplicate)

            mappings.append({
                'account_uid': uid,
                'account_name': name,
                'post_type': post_type,
                'subfolder_path': matched_dir,
                'available_media_count': available_count,
                'total_media_count': total_count,
                'already_posted_count': total_count - available_count,
                'all_posted': all_posted,
                'mapping_status': 'MAPPED' if total_count > 0 else 'SOURCE_ERROR'
            })
        else:
            # BR-M03-PUB-01: Không tìm thấy thư mục trùng tên -> Để trống, không gán
            mappings.append({
                'account_uid': uid,
                'account_name': name,
                'post_type': post_type,
                'subfolder_path': '',
                'available_media_count': 0,
                'total_media_count': 0,
                'already_posted_count': 0,
                'all_posted': False,
                'mapping_status': '--'
            })

    return mappings


def generate_caption_from_filename(file_path: str, post_type: str = 'reels') -> str:
    """
    Tự động trích xuất và định dạng caption từ tên file media hoặc file text đi kèm:
    1. Ưu tiên đọc file .txt trùng tên trong cùng thư mục (ví dụ: clip_01.txt cùng clip_01.mp4).
    2. Nếu không có file .txt, lấy tên file gốc:
       - Loại bỏ phần mở rộng (.mp4, .mov, .jpg, .png...)
       - Thay thế dấu gạch dưới '_' và gạch nối '-' thành khoảng trắng
       - Dọn dẹp khoảng trắng thừa, viết hoa chữ cái đầu
       - Với Reels: Thêm icon sinh động và bộ hashtag xu hướng (#reels, #viral, #trending, #fyp, #xuhuong...)
       - Với Story: Trả về rỗng (hoặc nội dung file .txt nếu có) để tránh chèn text rác che video/ảnh 24h.
    """
    if not file_path:
        return ""

    # 1. Kiểm tra file .txt đi kèm cùng tên
    base_no_ext = os.path.splitext(file_path)[0]
    txt_companion = f"{base_no_ext}.txt"
    if os.path.isfile(txt_companion):
        try:
            with open(txt_companion, "r", encoding="utf-8") as tf:
                content = tf.read().strip()
                if content:
                    return content
        except Exception:
            pass

    # Story trên Web: nếu không có file text chỉ định riêng thì để rỗng để giữ trọn khung hình media
    if post_type.lower() == 'story':
        return ""

    # 2. Xử lý tên file cho Reels
    filename = os.path.basename(file_path)
    raw_name = os.path.splitext(filename)[0]

    # Thay thế gạch dưới và gạch nối thành khoảng trắng
    clean_name = raw_name.replace("_", " ").replace("-", " ")
    clean_name = " ".join(clean_name.split())

    if not clean_name:
        return ""

    # Viết hoa chữ cái đầu
    capitalized_name = clean_name[0].upper() + clean_name[1:]

    # Bộ hashtag xu hướng (thêm dấu cách cuối để không bị kẹt menu gợi ý hashtag)
    hashtag_sets = [
        "#reels #viral #trending ",
        "#reelsfb #xuhuong #fyp ",
        "#trendingreels #viralvideo #reels ",
        "#xuhuongfb #fyp #trending ",
        "#reelsvideo #viralpost #trending "
    ]
    chosen_tags = random.choice(hashtag_sets)

    return f"{capitalized_name}\n\n{chosen_tags}"
