-- Nhớ kết quả kiểm tra tác giả (Page / trang cá nhân) giữa các phiên quét hashtag
-- (dữ liệu công khai Facebook → dùng chung, không theo owner). Xem modules/module_11_page_scanner/verify_cache.py
CREATE TABLE IF NOT EXISTS page_scanner_verify_cache (
    cache_key VARCHAR(255) PRIMARY KEY,
    kind VARCHAR(20) NOT NULL,          -- PAGE | PROFILE
    result TEXT NOT NULL,               -- JSON kết quả kiểm tra (đã bỏ trường debug / trường riêng của phiên)
    checked_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
