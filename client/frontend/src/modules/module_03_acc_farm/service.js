import api from "@/services/api";
import { formatVietnamDateTime, parseToVietnamDate } from "@/lib/date-utils";
export const getFarmAccountsPage = (filters = {}, cursor) =>
  api.get("/api/accounts/page", {
    params: { limit: 10, status: "live", login_status: "logged_in", ...filters, cursor },
  });
export const getPickerGroups = () => api.get("/api/group-scan/groups");
export const getPickerGroupCategories = () =>
  api.get("/api/group-scan/categories").then((res) => res?.categories || []);
export const getPickerGroupMembers = (params) => api.get("/api/group-scan/members", { params });
export function pickerErrorMessage(err, moduleName) {
  if (err?.status === 403) return `Tài khoản chưa có quyền dùng ${moduleName} (chưa được cấp hoặc đã hết hạn).`;
  return err?.message || `Không tải được dữ liệu ${moduleName}`;
}
export const getTikTokAuth = () => api.get("/api/post/tiktok/auth-status");
export const openTikTokLogin = () => api.post("/api/post/tiktok/open-login");
export const logoutTikTok = () => api.post("/api/post/tiktok/logout");
export const getTikTokConfig = () => api.get("/api/post/tiktok/config");
export const saveTikTokConfig = (config) => api.put("/api/post/tiktok/config", config);
export const startTikTokDownload = (payload) => api.post("/api/post/tiktok/start", payload);
export const stopTikTokDownload = () => api.post("/api/post/tiktok/stop");
export const getTikTokDownloadStatus = (page, size) => api.get("/api/post/tiktok/status", { params: { page, size } });
export const getTikTokHistory = (params) => api.get("/api/post/tiktok/history", { params });
export const openTikTokHistoryFolder = (id) => api.post(`/api/post/tiktok/history/${id}/open`);
export const openTikTokScannedItem = (videoId, target) =>
  api.post(`/api/post/tiktok/videos/${encodeURIComponent(videoId)}/open`, null, { params: { target } });
export const pickVideoFolder = () =>
  api.get("/api/post/dialog/folder", { params: { t: Date.now() }, timeout: 300000 }).then((res) => res?.path || "");
const START_TIMEOUT_MS = 180000;
export const startFarm = (uids, threads, config) =>
  api.post("/api/farm/start", { uids, threads, config }, { timeout: START_TIMEOUT_MS });
export const pauseFarm = () => api.post("/api/farm/pause");
export const resumeFarm = () => api.post("/api/farm/resume");
export const stopFarm = () => api.post("/api/farm/stop");
export const getFarmStatus = () => api.get("/api/farm/status");
export const getFarmSettings = () => api.get("/api/farm/settings");
export const saveFarmSetting = (key, value) => api.post("/api/farm/settings", { key, value: String(value) });
function historyParams(filters) {
  const params = {};
  for (const [key, value] of Object.entries(filters || {})) {
    if (value !== "" && value != null) params[key] = value;
  }
  return params;
}
export const getFarmHistory = (filters, page, pageSize) =>
  api.get("/api/farm/history", { params: { ...historyParams(filters), page, page_size: pageSize } });
export const getFarmHistoryAccounts = () => api.get("/api/farm/history/accounts");
export const getFarmHistoryDetail = (id) => api.get(`/api/farm/history/${encodeURIComponent(id)}`);
export const openFarmLink = (uid, url) => api.post("/api/farm/open-link", { uid, url });
export const getFarmRunTargets = (runId) => api.get(`/api/farm/runs/${encodeURIComponent(runId)}/targets`);
export const cleanupFarmHistory = (keepDays) => api.post("/api/farm/history/cleanup", { keep_days: keepDays });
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
  if (!isUid && /^\d{1,15}$/.test(value)) return Number(value);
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
  sheet["!cols"] = rows[0].map((_, i) => ({
    wch: Math.min(50, rows.reduce((max, row) => Math.max(max, String(row[i] ?? "").length + 2), 8)),
  }));
  const book = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(book, sheet, "Lich su tuong tac");
  const fileName = exportFileName("xlsx");
  XLSX.writeFile(book, fileName);
  return { fileName, rows: body.length };
}
export const listPostCampaigns = () => api.get("/api/post/campaigns").then((res) => res?.data || []);
export const getPostCampaign = (id) => api.get(`/api/post/campaigns/${id}`).then((res) => res?.data);
export const stopPostCampaign = (id) => api.post(`/api/post/campaigns/${id}/stop`);
export const resumePostCampaign = (id) => api.post(`/api/post/campaigns/${id}/start`);
export const deletePostCampaign = (id) => api.delete(`/api/post/campaigns/${id}`);
export const rerunPostCampaignSlot = (id, slotId, runTime) =>
  api.post(`/api/post/campaigns/${id}/slots/${slotId}/rerun`, { run_time: runTime || null });