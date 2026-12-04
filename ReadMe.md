# Tài Liệu Chuyển Đổi Cấu Trúc Dự Án

## 1. Lý Do Tách Cấu Trúc Backend & Cơ Sở Dữ Liệu

### Bảo Mật
- Ở Cấu Trúc Cũ, Mọi Ứng Dụng Desktop Kết Nối Trực Tiếp Vào Chung 1 PostgreSQL Trên VPS Thông Qua Chuỗi Kết Nối Chung. Toàn Bộ Dữ Liệu Nhạy Cảm Như Tài Khoản Facebook, Cookie, Token, Mật Khẩu, Mã 2FA, Danh Sách Fanpage & Lịch Sử Chiến Dịch Đều Nằm Tập Trung Trên 1 Cơ Sở Dữ Liệu Duy Nhất.
- Ở Cấu Trúc Mới, Máy Chủ VPS Chỉ Lưu Dữ Liệu Xác Thực, Bản Quyền Tính Năng, Nhật Ký Quản Trị & Tệp Sao Lưu Đã Đóng Gói. Toàn Bộ Dữ Liệu Nghiệp Vụ Facebook Của Từng Người Dùng Nằm Cục Bộ Trên Máy Trạm Trong Cơ Sở Dữ Liệu SQLite Riêng, Với Thông Tin Đăng Nhập Được Mã Hóa Gắn Theo Mã Phần Cứng HWID Của Từng Máy.

### Hiệu Năng & Vận Hành
- Việc Chuyển Toàn Bộ Bảng Nghiệp Vụ Sang SQLite Cục Bộ Giúp Thao Tác Đọc Ghi Khi Chạy Trình Duyệt, Cào Dữ Liệu & Đăng Bài Diễn Ra Tức Thì Trên Máy Người Dùng Mà Ko Phải Gửi Truy Vấn Qua Mạng Tới VPS.
- Máy Chủ VPS Giảm Tối Đa Tải CPU, RAM & I/O, Chỉ Xử Lý Đăng Nhập, Kiểm Tra Phiên, Trang Quản Trị Admin, Landing Page & API Sao Lưu / Khôi Phục Khi Người Dùng Chủ Động Thao Tác.

## 2. Những Gì Đã Thay Đổi Trong Hệ Thống

### Kiến Trúc Tách Đôi Client & Server
- Phần Client: Bao Gồm Ứng Dụng Desktop Tauri, Giao Diện NextJS & Local Engine Python Chạy Ở Chế Độ Cục Bộ, Lưu Dữ Liệu Tại SQLite Trên Máy & Xác Thực Từ Xa Qua Máy Chủ.
- Phần Server: Hệ Thống Chạy Trên VPS Gồm Backend Xác Thực, Trang Quản Trị Admin & Landing Page.
- Cơ Sở Dữ Liệu PostgreSQL Trên VPS Đã Nâng Cấp Lên PostgreSQL 19 & Chỉ Giữ Đúng 9 Bảng Phía Server Cho Tài Khoản, Phiên Đăng Nhập, Bản Quyền, Thông Báo, Cài Đặt Hệ Thống, Nhật Ký & Sao Lưu. Cơ Sở Dữ Liệu Zalo Vẫn Được Giữ Nguyên Độc Lập Trên Cùng Container Postgres.

### Cơ Sở Dữ Liệu, Gemini, Sao Lưu & Tự Động Cập Nhật
- Các Câu Truy Vấn Đặc Thù PostgreSQL Trong Phần Client Đã Được Chuyển Đổi Để Tương Thích Hoàn Toàn Với SQLite.
- Phần Cấu Hình AI / Gemini & Cơ Chế Sao Lưu Khôi Phục Cho Phép Nén Toàn Bộ Cơ Sở Dữ Liệu SQLite Kèm Cài Đặt Thành Tệp ZIP Gửi Lên Server, Đồng Thời Tự Động Giải Mã & Mã Hóa Lại Bí Mật Theo HWID Máy Mới Khi Khôi Phục.
- Dữ Liệu Nghiệp Vụ Cũ Của Các Tài Khoản Tester & Dev Đã Được Xuất Sẵn Sang SQLite & Nạp Vào Kho Sao Lưu Trên VPS Để Mọi Người Chỉ Cần Cài App Mới, Đăng Nhập & Bấm Khôi Phục.
- Các Gói Phụ Thuộc Của FastAPI Đã Được Khóa Phiên Bản Ổn Định Để Tránh Lỗi Khởi Chạy Trên Server & Client, Đồng Thời Bổ Sung Chống Lưu Cache Cũ Cho Logo & Tài Nguyên Tĩnh Trên Landing Page.
- Logic Tự Động Hóa Facebook Cốt Lõi Trong Các Module Nghiệp Vụ Ko Bị Viết Lại, Chỉ Điều Chỉnh Phần Truy Vấn Cơ Sở Dữ Liệu & Xác Thực Chủ Sở Hữu.

## 3. Bản Đồ Chuyển Đổi Cấu Trúc Thư Mục (Cũ Sang Mới)

| Đường Dẫn Cũ | Đường Dẫn Mới | Ghi Chú |
| :--- | :--- | :--- |
| `engine.py` | `client/backend/engine.py` | Local Engine Chạy SQLite Cho Desktop |
| `config/` | `client/backend/config/` & `server/backend/config/` | Tách Cấu Hình Client Local & Server Auth |
| `core/` | `client/backend/core/` & `server/backend/core/` | Client Có Thêm `backup.py`, Server Chỉ Giữ Kết Nối Postgres |
| `modules/` | `client/backend/modules/` | Toàn Bộ Module Nghiệp Vụ Facebook Chuyển Sang `client/backend/modules/` |
| `modules/module_auth/` | `client/backend/modules/module_auth/` & `server/backend/modules/module_auth/` | Server Giữ Xác Thực, Phân Quyền, Backup; Client Gọi API Từ Xa |
| `requirements.txt` | `client/backend/requirements.txt` | Danh Sách Gói Python Cho Desktop Client |
| `server.txt`, `Dockerfile`, `.dockerignore` | `server/backend/server.txt`, `server/backend/Dockerfile`, `server/backend/.dockerignore` | Khối Build Container Backend Trên VPS |
| Ko Có | `server/backend/server.py` | Điểm Vào FastAPI Riêng Cho Server Auth & Admin |
| `frontend/` | `client/frontend/` | Giao Diện Người Dùng NextJS Cho App Desktop |
| `tauri/` | `client/tauri/` | Vỏ Ứng Dụng Tauri & Cấu Hình Đóng Gói NSIS / Auto-Updater |
| `scripts/` | `client/scripts/` | Script Build Frontend, Sidecar PyInstaller, Release & Smoke Test |
| `admin/` | `server/admin/` | Giao Diện Quản Trị Admin Chạy Docker Trên VPS |
| `landing/` | `server/landing/` | Trang Giới Thiệu & Tài Liệu Tĩnh Phục Vụ Qua Nginx |
| `.env.example` | `client/.env.example` & `server/.env.example` | Tách Biến Môi Trường Client Local & Server Postgres |
| `start.py` | `dev.py` | Script Chạy Môi Trường Dev Mới Hỗ Trợ Chạy Riêng Client Hoặc Server |
| `.github/workflows/ci.yml` | `.github/workflows/desktop.yml` & `.github/workflows/devops.yml` | Tách Luồng Build Bộ Cài Windows & Luồng Deploy VPS |
| `compose.yml`, `VPS.sh`, `devops/` | `compose.yml`, `VPS.sh`, `devops/` | Giữ Ở Thư Mục Gốc, Trỏ Đường Dẫn Vào `server/` |
| `tests/` | Đã Gỡ Khỏi Thư Mục Gốc | Ko Còn Dùng Cấu Trúc Thư Mục Gốc Cũ |

## 4. Hướng Dẫn Đồng Bộ Mã Nguồn Cho Dev (Ko Dùng Git Pull)

Do Lịch Sử Commit Trên Nhánh Chính Đã Được Sắp Xếp Lại Khi Di Chuyển Toàn Bộ Mã Nguồn Sang Hai Thư Mục Mới, Lịch Sử Trên Máy Cũ Bị Lệch Nhánh Hoàn Toàn So Với Remote. Nếu Chạy Kéo Code Thông Thường Sẽ Xảy Ra Xung Đột Hàng Loạt Hoặc Sót Lại Các Thư Mục Cũ Ở Thư Mục Gốc. Các Dev Cần Thực Hiện 1 Trong Hai Cách Sau:

### Cách 1: Clone Mới Hoàn Toàn (Khuyên Dùng)
Sao Lưu Lại Các Thay Đổi Cá Nhân (Nếu Có) Ra Thư Mục Khác, Sau Đó Clone Lại Từ Đầu:

```bash
git clone https://github.com/adaagencygroup-boop/fb-automator-core.git
cd fb-automator-core
```

### Cách 2: Hard Reset Trên Repository Hiện Có
Nếu Muốn Giữ Nguyên Thư Mục Làm Việc Cũ, Hãy Cất Code Cá Nhân Trước (Stash Hoặc Copy Ra Ngoài), Sau Đó Đưa Nhánh Chính Khớp Tuyệt Đối Với Remote & Dọn Sạch File Cũ Còn Sót:

```bash
git fetch origin
git checkout main
git reset --hard origin/main
git clean -fd
```

Lưu Ý Quan Trọng: Hai Lệnh Reset & Dọn File Ở Trên Sẽ Xóa Toàn Bộ Thay Đổi Chưa Commit & Các Thư Mục Cấu Trúc Cũ Ko Có Trên Remote (Bao Gồm Cả Tệp Môi Trường Cũ Nếu Ko Sao Lưu Trước).

## 5. Hướng Dẫn Cài Đặt, Chạy Dev & Khôi Phục Dữ Liệu

### Phạm Vi Làm Việc Của Dev (Cảnh Báo Quan Trọng)
- Các Dev Chỉ Làm Việc & Chỉnh Sửa Mã Nguồn Trong Phạm Vi Client Backend & Client Frontend Theo Bản Đồ Mục 3.
- Tuyệt Đối Ko Tự Ý Chỉnh Sửa Phần Server, Tauri, Script Build, Workflow Hay Cấu Hình Triển Khai VPS Nếu Ko Có Yêu Cầu Riêng.

### Chạy Môi Trường Dev Client (Ko Cần Cài PostgreSQL)
1. Sao Chép Tệp Môi Trường Mẫu Cho Client Nếu Chạy Độc Lập:

```bash
cp client/.env.example client/.env
```

2. Cài Đặt Phụ Thuộc Cho Python Backend, NextJS Frontend & Tauri:

```bash
pip install -r client/backend/requirements.txt
npm --prefix client/frontend install
npm --prefix client/tauri install
```

3. Chạy Client Cục Bộ Bằng Công Cụ Dev Mới:

```bash
python dev.py --client-only
```

- Lệnh Trên Khởi Động Client Backend (Dùng SQLite Cục Bộ) Tại Cổng 28129 & Client Frontend Tại Cổng 3000, Xác Thực Trực Tiếp Với Máy Chủ Chính.
- Nếu Muốn Chạy Song Song Server Auth (Cổng 28130) & Trang Quản Trị (Cổng 3010) Cục Bộ, Cần Tạo Tệp Môi Trường Cho Server Từ Bản Mẫu, Điền Chuỗi Kết Nối PostgreSQL Hợp Lệ Rồi Chạy Lệnh Khởi Động Kèm Cờ Auth Cục Bộ (`--local-auth`).
- Có Thể Thêm Cờ Chặn Mở Trình Duyệt (`--no-browser`) Nếu Ko Muốn Tự Động Mở Tab Mới.

### Khôi Phục Dữ Liệu Cũ Sau Khi Cài Bản Mới
1. Cài Đặt Bộ Cài Desktop Mới Nhất Từ GitHub Releases Hoặc Chạy Client Cục Bộ.
2. Đăng Nhập Bằng Tài Khoản Đã Có Trên Hệ Thống.
3. Mở Mục Hồ Sơ Cá Nhân / Cài Đặt & Chọn Khôi Phục Để Tải Tự Động Gói Dữ Liệu SQLite Đã Chuyển Đổi Từ Server Về Máy.
4. Khi Chạy Bản Cài Đặt Windows, Dữ Liệu Cục Bộ Luôn Được Lưu Riêng Trong Thư Mục Dữ Liệu Người Dùng Của Windows, Nên Các Lần Cập Nhật Phiên Bản Sau Sẽ Ko Làm Mất Dữ Liệu Tài Khoản Đã Lưu.
