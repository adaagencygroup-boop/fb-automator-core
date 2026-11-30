import api from "@/services/api";
import { formatVietnamDateTime, parseToVietnamDate } from "@/lib/date-utils";

// ── Tài khoản (Module 02): Tab 1 đọc nick local, giống adapters.py phía BE ──

// filters = { search, category_id | uncategorized } (categoryQuery của Module 02)
// Chỉ nick Live + Đã đăng nhập (đủ cả 2) — lọc ở BE để phân trang và tổng số đúng
export const getFarmAccountsPage = (filters = {}, cursor) =>
  api.get("/api/accounts/page", {
    params: { limit: 10, status: "live", login_status: "logged_in", ...filters, cursor },
  });

// ── Lấy từ danh sách quét (đọc API của Module 10 Quét nhóm) ──
// Gọi thẳng api thay vì service Module 10: service đó nuốt lỗi thành danh sách rỗng, Tab 1 cần biết 403 (chưa có license)

export const getPickerGroups = () => api.get("/api/group-scan/groups");
export const getPickerGroupCategories = () =>
  api.get("/api/group-scan/categories").then((res) => res?.categories || []);
export const getPickerGroupMembers = (params) => api.get("/api/group-scan/members", { params });

/** Câu báo lỗi của hộp Lấy từ danh sách quét: 403 = tài khoản app chưa có / hết license module nguồn */
export function pickerErrorMessage(err, moduleName) {
  if (err?.status === 403) return `Tài khoản chưa có quyền dùng ${moduleName} (chưa được cấp hoặc đã hết hạn).`;
  return err?.message || `Không tải được dữ liệu ${moduleName}`;
}

// ── Tải video từ TikTok (phiên đăng nhập TikTok dùng chung với Module 05) ──

export const getTikTokAuth = () => api.get("/api/post/tiktok/auth-status");
export const openTikTokLogin = () => api.post("/api/post/tiktok/open-login");
export const logoutTikTok = () => api.post("/api/post/tiktok/logout");
export const getTikTokConfig = () => api.get("/api/post/tiktok/config");
/** { folder?, per_keyword? } — chỉ gửi trường cần lưu */
export const saveTikTokConfig = (config) => api.put("/api/post/tiktok/config", config);
export const startTikTokDownload = (payload) => api.post("/api/post/tiktok/start", payload);
export const stopTikTokDownload = () => api.post("/api/post/tiktok/stop");
export const getTikTokDownloadStatus = (page, size) => api.get("/api/post/tiktok/status", { params: { page, size } });

export const getTikTokHistory = (params) => api.get("/api/post/tiktok/history", { params });
export const openTikTokHistoryFolder = (id) => api.post(`/api/post/tiktok/history/${id}/open`);
// Mở thư mục lưu / file caption .txt của video trong bảng kết quả quét — engine (chạy trên máy người dùng) mở bằng
// Explorer/Notepad, nên dùng được cả bản web lẫn desktop (Tauri).
export const openTikTokScannedItem = (videoId, target) =>
  api.post(`/api/post/tiktok/videos/${encodeURIComponent(videoId)}/open`, null, { params: { target } });

// Hộp chọn thư mục của Windows; t: tránh cache GET trả lại thư mục cũ, chờ lâu vì người dùng còn đang duyệt thư mục
export const pickVideoFolder = () =>
  api.get("/api/post/dialog/folder", { params: { t: Date.now() }, timeout: 300000 }).then((res) => res?.path || "");

// ── Chạy tương tác ──

// Kích hoạt phải đọc nick, chia link, tạo lượt chạy trên CSDL (Supabase ở xa có lúc rất chậm): chờ lâu hơn 60s mặc định
const START_TIMEOUT_MS = 180000;
export const startFarm = (uids, threads, config) =>
  api.post("/api/farm/start", { uids, threads, config }, { timeout: START_TIMEOUT_MS });
export const pauseFarm = () => api.post("/api/farm/pause");
export const resumeFarm = () => api.post("/api/farm/resume");
export const stopFarm = () => api.post("/api/farm/stop");
export const getFarmStatus = () => api.get("/api/farm/status");

// ── Cấu hình theo máy (giới hạn mỗi ngày) ──

export const getFarmSettings = () => api.get("/api/farm/settings");
export const saveFarmSetting = (key, value) => api.post("/api/farm/settings", { key, value: String(value) });

// ── Lịch sử ──

function historyParams(filters) {
  const params = {};
  for (const [key, value] of Object.entries(filters || {})) {
    if (value !== "" && value != null) params[key] = value;
  }
  return params;
}

export const getFarmHistory = (filters, page, pageSize) =>
  api.get("/api/farm/history", { params: { ...historyParams(filters), page, page_size: pageSize } });

// Nick có lịch sử trên máy này cho bộ lọc theo tài khoản: [{ uid, name }]
export const getFarmHistoryAccounts = () => api.get("/api/farm/history/accounts");

export const getFarmHistoryDetail = (id) => api.get(`/api/farm/history/${encodeURIComponent(id)}`);

// Mở nhóm / trang cá nhân bằng Chrome của nick: { mode: "tab" } (Chrome của nick đang mở) | { mode: "opening" }
export const openFarmLink = (uid, url) => api.post("/api/farm/open-link", { uid, url });

export const getFarmRunTargets = (runId) => api.get(`/api/farm/runs/${encodeURIComponent(runId)}/targets`);

export const cleanupFarmHistory = (keepDays) => api.post("/api/farm/history/cleanup", { keep_days: keepDays });

// CSV và Excel cùng lấy từ endpoint export của BE (cùng bộ lọc, cột, giới hạn số dòng)
const fetchHistoryCsv = (filters) =>
  api.get("/api/farm/history/export", { params: historyParams(filters), responseType: "blob" });

const exportFileName = (ext) => `lich_su_tuong_tac_${new Date().toISOString().slice(0, 19).replace(/\D/g, "")}.${ext}`;

export async function downloadFarmHistoryCsv(filters) {
  const blob = await fetchHistoryCsv(filters);
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  const fileName = exportFileName("csv");
  link.href = url;
  link.download = fileName;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
  return { fileName };
}

/** Tách CSV do BE sinh (csv.writer của Python: dấu phẩy, ngoặc kép, CRLF); không dùng XLSX.read để đọc */
function parseCsv(text) {
  const rows = [];
  let row = [];
  let cell = "";
  let quoted = false;
  for (let i = 0; i < text.length; i += 1) {
    const ch = text[i];
    if (quoted) {
      if (ch !== '"') cell += ch;
      else if (text[i + 1] === '"') {
        cell += '"';
        i += 1;
      } else quoted = false;
    } else if (ch === '"') quoted = true;
    else if (ch === ",") {
      row.push(cell);
      cell = "";
    } else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && text[i + 1] === "\n") i += 1;
      row.push(cell);
      rows.push(row);
      row = [];
      cell = "";
    } else cell += ch;
  }
  if (cell || row.length) {
    row.push(cell);
    rows.push(row);
  }
  return rows;
}

const UTC_SUFFIX = /\s*\(UTC\)$/;

function excelCell(value, { isUid, isTime }) {
  if (!value) return value;
  if (isTime) {
    if (!parseToVietnamDate(value)) return value;
    const t = formatVietnamDateTime(value);
    return `${t.date} ${t.timeWithSeconds}`;
  }
  // UID giữ dạng chữ để Excel không đổi thành 1.00E+14; số đếm thành số để cộng / lọc được
  if (!isUid && /^\d{1,15}$/.test(value)) return Number(value);
  // Dấu ' chống CSV injection không cần trong .xlsx: chuỗi ghi vào ô chữ, không bao giờ là công thức
  if (/^'[=+\-@\t\r]/.test(value)) return value.slice(1);
  return value;
}

export async function downloadFarmHistoryXlsx(filters) {
  const [blob, XLSX] = await Promise.all([fetchHistoryCsv(filters), import("xlsx")]);
  const [header = [], ...body] = parseCsv((await blob.text()).replace(/^﻿/, ""));
  const uidCol = header.indexOf("UID");
  const timeCols = new Set(header.flatMap((title, i) => (UTC_SUFFIX.test(title) ? [i] : [])));

  const rows = [
    header.map((title) => title.replace(UTC_SUFFIX, " (giờ VN)")),
    ...body.map((row) => row.map((value, i) => excelCell(value, { isUid: i === uidCol, isTime: timeCols.has(i) }))),
  ];
  const sheet = XLSX.utils.aoa_to_sheet(rows);
  // Độ rộng cột theo ô dài nhất (tối đa 50 ký tự); không spread vì có thể tới 50.000 dòng
  sheet["!cols"] = rows[0].map((_, i) => ({
    wch: Math.min(50, rows.reduce((max, row) => Math.max(max, String(row[i] ?? "").length + 2), 8)),
  }));
  const book = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(book, sheet, "Lich su tuong tac");
  const fileName = exportFileName("xlsx");
  XLSX.writeFile(book, fileName);
  return { fileName, rows: body.length };
}

// ── Chiến dịch đăng bài Status nhiều khung giờ (Tab 2) ──

export const listPostCampaigns = () => api.get("/api/post/campaigns").then((res) => res?.data || []);
export const getPostCampaign = (id) => api.get(`/api/post/campaigns/${id}`).then((res) => res?.data);
export const stopPostCampaign = (id) => api.post(`/api/post/campaigns/${id}/stop`);
export const resumePostCampaign = (id) => api.post(`/api/post/campaigns/${id}/start`);
export const deletePostCampaign = (id) => api.delete(`/api/post/campaigns/${id}`);
// runTime rỗng = chạy ngay; "HH:mm" = chạy lúc đó trong hôm nay
export const rerunPostCampaignSlot = (id, slotId, runTime) =>
  api.post(`/api/post/campaigns/${id}/slots/${slotId}/rerun`, { run_time: runTime || null });
