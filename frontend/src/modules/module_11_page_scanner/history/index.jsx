"use client";

import React, { useState, useEffect, useCallback, useMemo, useRef } from "react";
import {
  Search,
  Eye,
  Clock,
  CheckCircle2,
  CircleStop,
  Download,
  ExternalLink,
  Loader2,
  Play,
  BarChart2,
  X,
  BadgeCheck,
  ScrollText,
  FolderPlus,
  Inbox,
} from "lucide-react";
import { useRouter } from "next/navigation";

import { Checkbox } from "@/components/ui/checkbox";
import { refreshMiniProgress } from "@/components/MiniProgress";
import CustomSelect from "@/components/ui/custom-select";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { toast } from "@/lib/toast";
import { initialsOf } from "@/modules/module_07_group_spam/shared/components";
import { AVATAR_COLORS } from "@/modules/module_07_group_spam/shared/constants";
import { LiveLogConsole, Pager, notifyExportResult } from "../_shared";
import { askConfirm } from "../shared/askConfirm";
import { useActionLock } from "../shared/useActionLock";
import { pickSaveTarget, writeSaveTarget } from "../shared/saveFile.mjs";
import ExportFileModal from "../shared/ExportFileModal";
import SavePageListModal from "../shared/SavePageListModal";
import { AccountChips, DetailEmpty, DetailTabs, StatGrid, TimeRange, ToolbarButton, useAccountNames } from "../shared/SessionDetailParts";
import {
  getScanSessions,
  getScanSessionDetail,
  stopScanSession,
  continueScanSession,
  getScannedPages,
  getSessionFollowerPages,
  getSessionPostPages,
} from "../service";
import DateRangeFilter, { todayRange, rangeToParams } from "./DateRangeFilter";

/* ─── Helpers ─── */
const STOP_REASONS = {
  TARGET_REACHED:  { label: "Đạt mục tiêu",        cls: "bg-emerald-50 text-emerald-700 border-emerald-200" },
  NO_NEW_RESULTS:  { label: "Hết kết quả",           cls: "bg-blue-50 text-blue-700 border-blue-200" },
  CYCLE_DETECTED:  { label: "Phát hiện lặp vòng",   cls: "bg-violet-50 text-violet-700 border-violet-200" },
  END_MARKER:      { label: "Facebook hết danh sách", cls: "bg-slate-50 text-slate-600 border-slate-200" },
  TIMEOUT:         { label: "Hết thời gian",         cls: "bg-amber-50 text-amber-700 border-amber-200" },
  MAX_SCROLLS:     { label: "Đạt giới hạn cuộn",    cls: "bg-amber-50 text-amber-700 border-amber-200" },
  CHECKPOINT:      { label: "Bị checkpoint",         cls: "bg-red-50 text-red-700 border-red-200" },
  USER_STOPPED:    { label: "Người dùng dừng",       cls: "bg-slate-50 text-slate-600 border-slate-200" },
  ERROR:           { label: "Lỗi",                   cls: "bg-red-50 text-red-700 border-red-200" },
  COMPLETED:       { label: "Hoàn thành",            cls: "bg-emerald-50 text-emerald-700 border-emerald-200" },
  BUSY_LOCKED:     { label: "Nick đang bận",         cls: "bg-amber-50 text-amber-700 border-amber-200" },
};

/** Lý do dừng ghép vào nhãn trạng thái ("Chưa đủ mục tiêu · Hết kết quả") — bỏ khi trùng nghĩa / đang chạy */
function stopNoteOf(s) {
  if (s?.status === "PARTIAL" && !s.stop_reason) return "Chưa đủ mục tiêu";
  if (!s?.stop_reason || s.status === "RUNNING" || s.status === "PAUSED") return "";
  const label = STOP_REASONS[s.stop_reason]?.label || s.stop_reason;
  const reason = label === STATUS[s.status]?.label || s.stop_reason === "COMPLETED" ? "" : label;
  // Xong nhưng thiếu số lượng: luôn ghi rõ "Chưa đủ mục tiêu" (nhãn vẫn là "Hoàn thành" màu xanh)
  if (s.status === "PARTIAL") return ["Chưa đủ mục tiêu", reason].filter(Boolean).join(" · ");
  return reason;
}

/** Phiên cũ chưa có cột total_skipped_existing → đọc từ nhật ký "Đã bỏ qua N Page đã có…" */
function skippedFromLogs(logs) {
  for (const l of logs || []) {
    const m = /Đã bỏ qua ([\d.,]+) Page đã có/.exec(l?.message || "");
    if (m) return Number(m[1].replace(/[.,]/g, "")) || 0;
  }
  return 0;
}

/** Làm sạch category FB (bỏ đoạn " · N followers"). */
function cleanCategory(raw) {
  return String(raw || "")
    .trim()
    .replace(/\s*[·•]\s*\d[\d.,]*\s*(followers?|người theo dõi)\b/gi, "")
    .replace(/^(Facebook\s*[·•]\s*)+/i, "")
    .trim();
}

/** Bảng xuất file page của một phiên */
const sessionPageTable = (rows) => ({
  headers: ["STT", "Tên Page", "ID Page", "Link", "Danh mục FB", "SĐT", "Email", "Website", "Địa chỉ", "Followers"],
  rows: rows.map((r, i) => [
    i + 1,
    r.page_name || "",
    String(r.page_key || "").replace(/^id:|^user:/, ""),
    r.page_url || "",
    cleanCategory(r.category),
    r.phone || "",
    r.email || "",
    r.website || "",
    r.address || "",
    r.follower_count ?? "",
  ]),
  widths: [6, 32, 20, 42, 20, 16, 28, 30, 40, 12],
});

const STATUS = {
  RUNNING:   { label: "Đang chạy",  cls: "bg-[#EFF6FF] border-[#BFDBFE] text-[#1D4ED8]", dot: "bg-[#3B82F6] animate-pulse" },
  PAUSED:    { label: "Tạm dừng",   cls: "bg-[#FFFBEB] border-[#FDE68A] text-[#B45309]", dot: "bg-[#F59E0B]" },
  COMPLETED: { label: "Hoàn thành", cls: "bg-[#ECFDF5] border-[#A7F3D0] text-[#047857]", dot: "bg-[#10B981]" },
  // Luồng đã chạy xong nhưng chưa đủ số lượng mục tiêu (vd 21/30): cùng màu xanh "Hoàn thành",
  // phân biệt bằng dòng "Chưa đủ mục tiêu" dưới nhãn và nhãn riêng ở bộ lọc
  PARTIAL:   { label: "Hoàn thành", filterLabel: "Hoàn thành (chưa đủ mục tiêu)", cls: "bg-[#ECFDF5] border-[#A7F3D0] text-[#047857]", dot: "bg-[#10B981]" },
  STOPPED:   { label: "Đã dừng",    cls: "bg-[#F8FAFC] border-[#E2E8F0] text-[#475569]", dot: "bg-[#94A3B8]" },
  FAILED:    { label: "Lỗi",        cls: "bg-[#FEF2F2] border-[#FECACA] text-[#DC2626]", dot: "bg-[#EF4444]" },
};

const TYPE_OPTIONS = [
  { value: "", label: "Tất cả loại quét" },
  { value: "DISCOVERY,DETAIL", label: "Quét thông tin page" },
  { value: "FOLLOW", label: "Quét followers page" },
  { value: "POST_SCAN", label: "Quét bài viết page" },
];
const STATUS_OPTIONS = [
  { value: "", label: "Tất cả trạng thái" },
  ...Object.entries(STATUS).map(([value, { label, filterLabel }]) => ({ value, label: filterLabel || label })),
];
const PAGE_SIZE_OPTIONS = [5, 10, 20, 50].map((n) => ({ value: n, label: String(n) }));
const DETAIL_PAGE_SIZE = 50;
const EXPORT_PAGE_SIZE = 500;
const POLL_MS = 5000;

function StatusBadge({ status, note }) {
  const info = STATUS[status] || { label: status, cls: "bg-slate-50 border-slate-200 text-slate-500", dot: "bg-slate-400" };
  return (
    <span className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-0.5 text-xs font-semibold ${info.cls}`}>
      <span className={`size-1.5 rounded-full ${info.dot}`} />
      {info.label}
      {note ? <span className="font-medium opacity-80">· {note}</span> : null}
    </span>
  );
}

const fmtNum = (n) => Number(n || 0).toLocaleString("vi-VN");
/** page_key "id:123" / "user:abc" → "123" / "abc" */
const bareKey = (key) => String(key || "").replace(/^(id|user):/, "");
const isLive = (s) => s.status === "RUNNING" || s.status === "PAUSED";
/** Chạy tiếp được: quét followers / bài viết / thông tin Page (link, tệp) đã dừng, lỗi hoặc dừng giữa chừng */
const canContinue = (s) =>
  ["FOLLOW", "POST_SCAN", "DETAIL"].includes(s.job_type) &&
  ["STOPPED", "FAILED", "PARTIAL"].includes(s.status) &&
  s.stop_reason !== "TARGET_REACHED";
/** Trang quét theo dõi tiến độ phiên chạy tiếp (DETAIL = quét thông tin Page theo link / tệp) */
const CONTINUE_ROUTES = { FOLLOW: "/scanner/followers", POST_SCAN: "/scanner/posts", DETAIL: "/scanner/search" };
/** DETAIL mở đúng tab luồng của nó (Nhập link / Tải tệp) trên màn Quét thông tin page */
const continueRouteOf = (jobType, sourceType) =>
  jobType === "DETAIL"
    ? `/scanner/search?tab=${sourceType === "UPLOAD" ? "file" : "link"}`
    : CONTINUE_ROUTES[jobType] || "/scanner/search";
const isPageJob = (s) => s.job_type !== "FOLLOW" && s.job_type !== "POST_SCAN";
const unitOf = (s) => (s.job_type === "FOLLOW" ? "UID" : s.job_type === "POST_SCAN" ? "bài viết" : "Page");
const typeLabel = (s) =>
  s.job_type === "FOLLOW" ? "Quét followers page" : s.job_type === "POST_SCAN" ? "Quét bài viết page" : "Quét thông tin page";
// Màu riêng từng loại quét (cùng bộ màu với lịch sử quét profile) — tránh trùng màu cột trạng thái
const typeCls = (s) =>
  s.job_type === "FOLLOW"
    ? "border-[#A5F3FC] bg-[#ECFEFF] text-[#0E7490]"
    : s.job_type === "POST_SCAN"
      ? "border-[#FBCFE8] bg-[#FDF2F8] text-[#BE185D]"
      : "border-[#DDD6FE] bg-[#F5F3FF] text-[#6D28D9]";

/** Nhãn + giá trị cột "Mục tiêu quét" */
function targetOf(s) {
  if (!isPageJob(s)) {
    const count = s.target_pages_count || 0;
    const name = s.target_name || bareKey(s.target_page_key);
    if (name) return { label: "Fanpage:", value: count > 1 ? `${name} (+${count - 1} page)` : name };
    return { label: "", value: s.keyword || "—" };
  }
  if (s.source_type === "HASHTAG") {
    const kw = s.keyword || "—";
    return { label: "Hashtag:", value: kw === "—" || kw.startsWith("#") ? kw : `#${kw}`, link: true };
  }
  if (s.source_type === "SEARCH") return { label: "Từ khóa:", value: s.keyword || "—", link: true };
  return { label: "", value: s.keyword || "—" };
}
const targetText = (s) => {
  const t = targetOf(s);
  return t.label ? `${t.label} ${t.value}` : t.value;
};

/** "100 Page" khi đạt/hoàn thành, "45 / 150 Page" khi còn dở */
function resultOf(s) {
  const done = Number(s.total_unique || 0);
  const goal = Number(s.max_results || 0);
  const ok = s.status === "COMPLETED" || (goal > 0 && done >= goal);
  return { ok, text: ok || !goal ? `${fmtNum(done)} ${unitOf(s)}` : `${fmtNum(done)} / ${fmtNum(goal)} ${unitOf(s)}` };
}

function formatDuration(seconds) {
  const t = Math.max(0, Math.round(Number(seconds) || 0));
  const h = Math.floor(t / 3600);
  const m = Math.floor((t % 3600) / 60);
  const two = (n) => String(n).padStart(2, "0");
  if (h) return `${h}h ${two(m)}m ${two(t % 60)}s`;
  return m ? `${two(m)}m ${two(t % 60)}s` : `${t}s`;
}

function formatDt(dt) {
  if (!dt) return "—";
  const d = new Date(dt);
  if (Number.isNaN(d.getTime())) return "—";
  const two = (n) => String(n).padStart(2, "0");
  return `${two(d.getHours())}:${two(d.getMinutes())} - ${two(d.getDate())}/${two(d.getMonth() + 1)}/${d.getFullYear()}`;
}

/** Log lưu kèm phiên (cột logs: JSON [{ts, level, message}]) → dòng cho LiveLogConsole */
function parseSessionLogs(session) {
  let lines = session?.logs;
  if (typeof lines === "string") {
    try {
      lines = JSON.parse(lines);
    } catch {
      lines = [];
    }
  }
  if (!Array.isArray(lines)) return [];
  return lines.map((line, i) => ({
    id: `h${session.id}_${i}`,
    timestamp: line?.ts || "—",
    thread: line?.thread,
    message: line?.message ?? "",
    type: ["success", "warn", "error"].includes(line?.level) ? line.level : "info",
  }));
}

function DurationLine({ s }) {
  const Icon = isLive(s) ? Clock : s.status === "COMPLETED" ? CheckCircle2 : CircleStop;
  const text = isLive(s)
    ? "Đang thực hiện"
    : s.status === "COMPLETED"
      ? `Thời gian: ${formatDuration(s.duration_seconds)}`
      : `Dừng lúc ${formatDuration(s.duration_seconds)}`;
  return (
    <span className="mt-0.5 flex items-center gap-1 whitespace-nowrap text-[11px] leading-4 text-[#94A3B8]">
      <Icon className="size-[11px] shrink-0" />
      {text}
    </span>
  );
}

const TH = "px-3 py-3 text-xs font-semibold uppercase tracking-[0.3px] text-[#64748B]";
const SELECT_BTN = "!h-[34px] !rounded-lg !border-[#E2E8F0] !bg-[#F8FAFC] !px-3.5 !text-xs !shadow-none";

/* ════════════════════════════════════════════════════════════
   HISTORY MODULE
   ════════════════════════════════════════════════════════════ */
export default function PageScannerHistoryModule() {
  const router = useRouter();
  const [sessions, setSessions] = useState([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);

  /* Bộ lọc — mặc định: hôm nay */
  const [search, setSearch] = useState("");
  const [keyword, setKeyword] = useState("");
  const [jobType, setJobType] = useState("");
  const [status, setStatus] = useState("");
  const [range, setRange] = useState("");

  const [selected, setSelected] = useState(() => new Map());
  const [exporting, guardExport, exportingApi] = useActionLock();
  const [isStopping, guardStop] = useActionLock();
  const [isContinuing, guardContinue] = useActionLock();

  /* Detail panel */
  const [detailOpen, setDetailOpen] = useState(false);
  const [detail, setDetail] = useState(null);
  const [detailPages, setDetailPages] = useState([]);
  const [detailPagesLoading, setDetailPagesLoading] = useState(false);
  const [detailPage, setDetailPage] = useState(1);
  const [detailTotal, setDetailTotal] = useState(0);
  const [detailTab, setDetailTab] = useState("data");
  const detailLogs = useMemo(() => (detail ? parseSessionLogs(detail) : []), [detail]);
  const [detailCount, setDetailCount] = useState(0); // tổng số dòng dữ liệu của phiên (cho nhãn tab)
  const [detailExportOpen, setDetailExportOpen] = useState(false);
  const [detailSaveKeys, setDetailSaveKeys] = useState(null); // != null → mở modal lưu vào danh mục
  const [detailSaveLoading, setDetailSaveLoading] = useState(false);
  const accountNames = useAccountNames();

  const requestSeq = useRef(0);
  const detailSeq = useRef(0);
  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  /* Đổi bộ lọc → về trang 1, bỏ chọn */
  const changeFilter = (setter) => (value) => {
    setter(value);
    setPage(1);
    setSelected(new Map());
  };

  useEffect(() => {
    const next = search.trim();
    if (next === keyword) return undefined;
    const t = setTimeout(() => {
      setKeyword(next);
      setPage(1);
      setSelected(new Map());
    }, 300);
    return () => clearTimeout(t);
  }, [search, keyword]);

  const filters = useMemo(
    () => ({
      keyword: keyword || undefined,
      job_type: jobType || undefined,
      status: status || undefined,
      ...rangeToParams(range),
    }),
    [keyword, jobType, status, range],
  );

  const loadSessions = useCallback(
    async ({ silent = false } = {}) => {
      const seq = ++requestSeq.current;
      if (!silent) setLoading(true);
      try {
        const data = await getScanSessions({ page, page_size: pageSize, ...filters });
        if (seq !== requestSeq.current) return;
        const count = Number(data?.total || 0);
        const lastPage = Math.max(1, Math.ceil(count / pageSize));
        setTotal(count);
        if (page > lastPage) {
          setPage(lastPage);
          return;
        }
        setSessions(data?.items || []);
      } catch (err) {
        if (seq === requestSeq.current && !silent) toast.error(`Lỗi tải lịch sử: ${err.message}`);
      } finally {
        if (seq === requestSeq.current) setLoading(false);
      }
    },
    [page, pageSize, filters],
  );

  useEffect(() => {
    loadSessions();
    return () => {
      requestSeq.current += 1;
    };
  }, [loadSessions]);

  /* Còn phiên đang chạy → tự cập nhật tiến trình */
  const hasLive = sessions.some(isLive);
  useEffect(() => {
    if (!hasLive || loading) return undefined;
    const t = setInterval(() => loadSessions({ silent: true }), POLL_MS);
    return () => clearInterval(t);
  }, [hasLive, loading, loadSessions]);

  /* Chọn dòng */
  const allChecked = sessions.length > 0 && sessions.every((s) => selected.has(s.id));
  const toggleAll = () =>
    setSelected((prev) => {
      const next = new Map(prev);
      sessions.forEach((s) => (allChecked ? next.delete(s.id) : next.set(s.id, s)));
      return next;
    });
  const toggleOne = (s) =>
    setSelected((prev) => {
      const next = new Map(prev);
      if (!next.delete(s.id)) next.set(s.id, s);
      return next;
    });

  /* Xuất Excel: các dòng đã chọn, nếu không chọn thì toàn bộ kết quả lọc */
  const handleExport = async () => {
    try {
      if (!selected.size && !total) {
        toast.warning("Không có phiên quét nào để xuất.", { key: "m11-history-export" });
        return;
      }
      // Mở hộp thoại "Lưu thành" NGAY khi bấm (trước khi tải dữ liệu) — chờ API xong mới mở thì trình duyệt chặn picker
      const suffix = range.from || range.to ? `${range.from || "dau"}_${range.to || "nay"}` : "tat_ca";
      const target = await pickSaveTarget({
        suggestedName: `Lich_su_quet_page_${suffix}.xlsx`,
        types: [{ description: "Tệp Excel", accept: { "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": [".xlsx"] } }],
      });
      if (target.cancelled) {
        notifyExportResult({ status: "cancelled", fileName: target.fileName }, { key: "m11-history-export" });
        return;
      }
      let rows = [...selected.values()];
      if (!rows.length) {
        for (let p = 1; ; p += 1) {
          const data = await getScanSessions({ ...filters, page: p, page_size: EXPORT_PAGE_SIZE });
          const items = data?.items || [];
          rows = rows.concat(items);
          if (items.length < EXPORT_PAGE_SIZE || rows.length >= Number(data?.total || 0)) break;
        }
      }
      if (!rows.length) {
        toast.warning("Không có phiên quét nào để xuất.", { key: "m11-history-export" });
        return;
      }
      const XLSX = await import("xlsx");
      const sheet = XLSX.utils.json_to_sheet(
        rows.map((s, i) => ({
          STT: i + 1,
          "Mã phiên": s.id,
          "Loại tác vụ": typeLabel(s),
          "Mục tiêu quét": targetText(s),
          "Kết quả thu thập": Number(s.total_unique || 0),
          "Mục tiêu số lượng": Number(s.max_results || 0),
          "Đơn vị": unitOf(s),
          "Tài khoản": s.account_uid ? String(s.account_uid) : "",
          "Bắt đầu": formatDt(s.started_at),
          "Kết thúc": formatDt(s.finished_at),
          "Thời lượng": isLive(s) ? "" : formatDuration(s.duration_seconds),
          "Trạng thái": STATUS[s.status]?.label || s.status,
          "Lý do dừng": STOP_REASONS[s.stop_reason]?.label || s.stop_reason || "",
          "Lỗi": s.error_message || "",
        })),
      );
      sheet["!cols"] = [5, 9, 22, 34, 16, 18, 10, 18, 20, 20, 14, 14, 22, 40].map((wch) => ({ wch }));
      const book = XLSX.utils.book_new();
      XLSX.utils.book_append_sheet(book, sheet, "Lịch sử quét page");
      const wbout = XLSX.write(book, { bookType: "xlsx", type: "array" });
      const blob = new Blob([wbout], {
        type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      });
      const res = await writeSaveTarget(target, blob);
      notifyExportResult(res, {
        successMessage: `Đã xuất ${fmtNum(rows.length)} phiên quét ra file "${res.fileName}".`,
        key: "m11-history-export",
      });
    } catch (err) {
      toast.error(`Lỗi xuất Excel: ${err.message}`, { key: "m11-history-export" });
    }
  };

  /* Chi tiết phiên */
  const fetchDetailPages = async (session, p) => {
    if (isPageJob(session)) {
      const res = await getScannedPages({ session_id: session.id, page: p, page_size: DETAIL_PAGE_SIZE });
      return { items: res.items || [], pages: Math.ceil((res.total || 0) / DETAIL_PAGE_SIZE), count: Number(res.total || 0) };
    }
    const res = await (session.job_type === "FOLLOW" ? getSessionFollowerPages : getSessionPostPages)(session.id);
    const all = (res.items || []).map((r) => ({
      ...r,
      item_count: r.uid_count ?? r.post_count ?? 0,
      page_url: /^(id|user):/.test(r.page_key) ? `https://www.facebook.com/${bareKey(r.page_key)}` : null,
    }));
    return {
      items: all.slice((p - 1) * DETAIL_PAGE_SIZE, p * DETAIL_PAGE_SIZE),
      pages: Math.ceil(all.length / DETAIL_PAGE_SIZE),
      count: all.length,
    };
  };

  const loadDetailPages = async (p, session = detail) => {
    if (!session) return;
    const seq = ++detailSeq.current;
    setDetailPagesLoading(true);
    setDetailPage(p);
    try {
      const res = await fetchDetailPages(session, p);
      if (seq !== detailSeq.current) return;
      setDetailPages(res.items);
      setDetailTotal(res.pages);
      setDetailCount(res.count);
    } catch (err) {
      if (seq === detailSeq.current) toast.error(`Lỗi tải chi tiết: ${err.message}`);
    } finally {
      if (seq === detailSeq.current) setDetailPagesLoading(false);
    }
  };

  const refreshDetail = useCallback((session, { silent = false } = {}) => {
    return getScanSessionDetail(session.id)
      .then((res) =>
        // Giữ mốc thời gian của danh sách (có múi giờ) — API chi tiết trả giờ không kèm múi giờ
        setDetail((cur) =>
          cur?.id === session.id
            ? { ...cur, ...res, started_at: cur.started_at, finished_at: cur.finished_at ?? res.finished_at }
            : cur,
        ),
      )
      .catch((err) => {
        if (!silent) toast.error(`Lỗi tải chi tiết: ${err.message}`);
      });
  }, []);

  const openDetail = (session) => {
    setDetail(session);
    setDetailOpen(true);
    setDetailTab("data");
    setDetailPages([]);
    setDetailTotal(0);
    setDetailCount(0);
    setDetailExportOpen(false);
    setDetailSaveKeys(null);
    loadDetailPages(1, session);
    refreshDetail(session);
  };

  const closeDetail = useCallback(() => setDetailOpen(false), []);

  /* Toàn bộ page thu được của một phiên (xuất file / lưu danh mục) — tải theo lô 1000 */
  const loadAllSessionPages = async (sessionId) => {
    const out = [];
    for (let p = 1; p <= 100; p += 1) {
      const data = await getScannedPages({ session_id: sessionId, page: p, page_size: 1000 });
      const chunk = data?.items || [];
      out.push(...chunk);
      if (chunk.length < 1000 || out.length >= Number(data?.total || 0)) break;
    }
    return out;
  };
  const openDetailSave = async () => {
    if (!detail || detailSaveLoading) return;
    setDetailSaveLoading(true);
    try {
      const rows = await loadAllSessionPages(detail.id);
      const keys = [...new Set(rows.map((r) => r.page_key).filter(Boolean))];
      if (!keys.length) toast.warning("Phiên này chưa có page nào để lưu.");
      else setDetailSaveKeys(keys);
    } catch (err) {
      toast.error(`Không tải được page của phiên: ${err.message}`);
    } finally {
      setDetailSaveLoading(false);
    }
  };

  /* Ô số liệu + nội dung trạng thái trống của modal chi tiết */
  const detailSkipped = detail ? Number(detail.total_skipped_existing) || skippedFromLogs(detailLogs) : 0;
  const detailStats = useMemo(() => {
    if (!detail) return [];
    const unit = unitOf(detail);
    const done = Number(detail.total_unique || 0);
    const goal = Number(detail.max_results || 0);
    const hashtag = detail.source_type === "HASHTAG";
    const items = [
      {
        key: "got",
        label: `${unit} thu được`,
        value: goal ? `${fmtNum(done)} / ${fmtNum(goal)}` : done,
        color: goal && done >= goal ? "text-emerald-600" : "text-primary",
        progress: goal ? done / goal : null,
        hint: goal ? `Mục tiêu ${fmtNum(goal)} ${unit}` : undefined,
      },
      {
        key: "seen",
        label: hashtag ? "Bài viết đã xem" : isPageJob(detail) ? "Page đã gặp" : `${unit} đã gặp`,
        value: Number(detail.total_seen || 0),
        hint: hashtag ? "Số bài viết đã đọc trong feed hashtag" : "Tổng số mục bắt gặp khi quét (gồm cả trùng)",
      },
    ];
    if (hashtag || detailSkipped > 0) {
      items.push({
        key: "exist",
        label: "Đã có trong kho",
        value: detailSkipped,
        color: "text-amber-600",
        hint: "Page đã có sẵn trong danh sách page nên được bỏ qua (không tính vào mục tiêu)",
      });
    }
    if (!hashtag) {
      items.push({
        key: "dup",
        label: "Trùng trong phiên",
        value: Number(detail.total_duplicates || 0),
        color: "text-slate-500",
        hint: "Gặp lại nhiều lần trong cùng phiên — chỉ tính 1 lần",
      });
    }
    return items;
  }, [detail, detailSkipped]);

  const detailEmptyText = useMemo(() => {
    if (!detail) return {};
    if (isLive(detail)) return { title: "Đang quét…", desc: "Dữ liệu sẽ hiện ở đây khi phiên thu được kết quả." };
    const done = Number(detail.total_unique || 0);
    if (isPageJob(detail) && detailSkipped > 0 && !done) {
      return {
        title: "Không có Page mới",
        desc: `Phiên gặp ${fmtNum(detailSkipped)} Page nhưng tất cả đã có sẵn trong kho nên được bỏ qua. Thử hashtag / từ khóa khác, hoặc đổi tài khoản để có feed khác.`,
      };
    }
    const reason = STOP_REASONS[detail.stop_reason]?.label;
    return {
      title: "Phiên này chưa thu được dữ liệu",
      desc: detail.error_message ? `Lỗi: ${detail.error_message}` : reason ? `Lý do dừng: ${reason}.` : undefined,
    };
  }, [detail, detailSkipped]);

  /* Phiên đang chạy → cập nhật thống kê + nhật ký trong modal */
  const detailLive = detailOpen && detail && isLive(detail);
  const detailId = detail?.id;
  useEffect(() => {
    if (!detailLive) return undefined;
    const t = setInterval(() => refreshDetail({ id: detailId }, { silent: true }), POLL_MS);
    return () => clearInterval(t);
  }, [detailLive, detailId, refreshDetail]);

  /* Esc đóng modal */
  useEffect(() => {
    if (!detailOpen || detailExportOpen || detailSaveKeys !== null) return undefined;
    const onKey = (e) => e.key === "Escape" && closeDetail();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [detailOpen, closeDetail, detailExportOpen, detailSaveKeys]);

  const handleStop = async (session) => {
    const ok = await askConfirm({
      title: "Dừng phiên quét",
      description: `Dừng phiên #${session.id} (${targetText(session)})?`,
      confirmText: "Dừng",
      variant: "warning",
    });
    if (!ok) return;
    try {
      await stopScanSession(session.id);
      toast.success("Đã gửi tín hiệu dừng phiên quét", { key: "m11-history-stop" });
      loadSessions({ silent: true });
    } catch (err) {
      toast.error(`Không dừng được: ${err.message}`, { key: "m11-history-stop" });
    }
  };

  const handleContinue = async (session) => {
    const ok = await askConfirm({
      title: "Chạy tiếp phiên quét",
      description: `Chạy tiếp phiên #${session.id} (${targetText(session)})? Hệ thống tạo phiên mới cùng cấu hình và tài khoản, quét tiếp từ Page đang dở — dữ liệu đã lưu sẽ được bỏ qua.`,
      confirmText: "Chạy tiếp",
    });
    if (!ok) return;
    try {
      const res = await continueScanSession(session.id);
      toast.success(`Đã tạo phiên #${res?.session_id} chạy tiếp ${fmtNum(res?.remaining_pages)} Page còn lại`, { key: "m11-history-continue" });
      setDetailOpen(false);
      refreshMiniProgress(); // thẻ tiến độ góc màn hình hiện ngay
      // Ticket #39: ở lại Lịch sử thì không xem được tiến độ (log trực tiếp, Tạm dừng / Dừng, kết quả) → chuyển sang
      // trang quét đúng loại phiên; trang đó tự khôi phục phiên đang chạy (giống "Chạy tiếp" của Module 10)
      router.push(continueRouteOf(res?.job_type || session.job_type, res?.source_type || session.source_type));
    } catch (err) {
      toast.error(`Không chạy tiếp được: ${err?.message || err}`, { key: "m11-history-continue" });
    }
  };

  return (
    <div className="pb-8">
      <h1 className="font-heading text-xl font-bold text-[#0F172A]">Lịch sử quét page</h1>
      <p className="mt-1 text-xs text-[#64748B]">
        Theo dõi, quản lý tiến trình và phân tích kết quả dữ liệu Fanpage thu thập theo thời gian thực.
      </p>

      {/* Bộ lọc */}
      <section className="mt-6 flex flex-wrap items-center gap-2.5 rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-[0_1px_2px_rgba(0,0,0,0.05)]">
        <div className="relative min-w-[240px] flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-[#94A3B8]" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Tìm kiếm"
            className="h-[34px] w-full rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] pl-9 pr-9 text-xs text-[#334155] outline-none transition-colors placeholder:text-[#94A3B8] focus:border-[#2563EB] focus:bg-white"
          />
          {search && (
            <button
              type="button"
              aria-label="Xóa tìm kiếm"
              onClick={() => setSearch("")}
              className="absolute right-3 top-1/2 -translate-y-1/2 text-[#94A3B8] hover:text-[#475569]"
            >
              <X className="size-4" />
            </button>
          )}
        </div>
        <CustomSelect className="w-[190px]" buttonClassName={SELECT_BTN} value={jobType} onChange={changeFilter(setJobType)} options={TYPE_OPTIONS} />
        <CustomSelect className="w-[170px]" buttonClassName={SELECT_BTN} value={status} onChange={changeFilter(setStatus)} options={STATUS_OPTIONS} />
        <DateRangeFilter value={range} onChange={changeFilter(setRange)} />
        <button
          type="button"
          onClick={() => guardExport(handleExport)}
          disabled={exporting}
          aria-busy={exportingApi}
          className="inline-flex h-[34px] shrink-0 items-center gap-2 rounded-lg bg-[#059669] px-3.5 text-xs font-semibold text-white shadow-sm transition-colors hover:bg-[#047857] disabled:opacity-60"
        >
          {exportingApi ? <Loader2 className="size-4 animate-spin" /> : <Download className="size-4" />}
          Xuất báo cáo Excel{selected.size > 0 ? ` (${selected.size})` : ""}
        </button>
      </section>

      {/* Bảng phiên quét */}
      <section className="mt-6 rounded-xl border border-[#E2E8F0] bg-white shadow-sm">
        <div className="overflow-x-auto rounded-t-xl">
          <table className="w-full min-w-[1080px] text-left">
            <thead className="bg-[#F8FAFC]">
              <tr className="border-b border-[#E2E8F0]">
                <th className="w-10 py-3 pl-4">
                  <Checkbox checked={allChecked} disabled={!sessions.length} onCheckedChange={toggleAll} aria-label="Chọn tất cả trong trang" />
                </th>
                <th className={`${TH} w-14 text-center`}>STT</th>
                <th className={TH}>Loại tác vụ</th>
                <th className={TH}>Mục tiêu quét</th>
                <th className={TH}>Kết quả thu thập</th>
                <th className={TH}>Thời gian</th>
                <th className={TH}>Trạng thái</th>
                <th className={`${TH} sticky right-0 z-[1] shadow-[-6px_0_8px_-6px_rgba(15,23,42,0.15)] w-24 bg-[#F8FAFC] text-center`}>Thao tác</th>
              </tr>
            </thead>
            <tbody className={`divide-y divide-[#F1F5F9] ${loading && sessions.length ? "opacity-60" : ""}`}>
              {sessions.length === 0 ? (
                <tr>
                  <td colSpan={8} className="py-16 text-center text-slate-400">
                    {loading ? (
                      <>
                        <Loader2 className="mx-auto mb-2 size-6 animate-spin text-primary" />
                        <p className="text-xs">Đang tải lịch sử phiên...</p>
                      </>
                    ) : (
                      <>
                        <BarChart2 className="mx-auto mb-2 size-8 opacity-30" />
                        <p className="text-xs font-medium">Không có phiên quét nào phù hợp bộ lọc</p>
                        <p className="mt-1 text-xs">Thử đổi khoảng thời gian, loại quét hoặc trạng thái.</p>
                      </>
                    )}
                  </td>
                </tr>
              ) : (
                sessions.map((s, idx) => {
                  const target = targetOf(s);
                  const result = resultOf(s);
                  return (
                    <tr key={s.id} className={`group transition-colors hover:bg-slate-50 ${s.status === "FAILED" ? "bg-red-50/20" : ""}`}>
                      <td className="py-3 pl-4">
                        <Checkbox checked={selected.has(s.id)} onCheckedChange={() => toggleOne(s)} aria-label={`Chọn phiên #${s.id}`} />
                      </td>
                      <td className="px-3 py-3 text-center text-xs font-semibold text-[#94A3B8]">
                        {String((page - 1) * pageSize + idx + 1).padStart(2, "0")}
                      </td>
                      <td className="px-3 py-3">
                        <span className={`inline-flex whitespace-nowrap rounded-full border px-2.5 py-0.5 text-xs font-semibold ${typeCls(s)}`}>
                          {typeLabel(s)}
                        </span>
                      </td>
                      <td className="max-w-[260px] px-3 py-3 text-xs">
                        <div className="flex items-center gap-1.5" title={`Phiên #${s.id} · ${targetText(s)}`}>
                          {target.label && <span className="shrink-0 font-medium text-[#0F172A]">{target.label}</span>}
                          <span className={`line-clamp-2 break-words font-semibold ${target.link ? "text-[#2563EB]" : "text-[#0F172A]"}`}>
                            {target.value}
                          </span>
                        </div>
                      </td>
                      <td className={`whitespace-nowrap px-3 py-3 text-xs font-bold ${result.ok ? "text-[#059669]" : "text-[#1E293B]"}`}>
                        {result.text}
                      </td>
                      <td className="px-3 py-3">
                        <span className="whitespace-nowrap text-xs font-medium text-[#1E293B]">{formatDt(s.started_at)}</span>
                        <DurationLine s={s} />
                      </td>
                      <td className="px-3 py-3" title={s.error_message || STOP_REASONS[s.stop_reason]?.label || ""}>
                        <StatusBadge status={s.status} />
                        {/* Lý do dừng hiện ngay dưới nhãn (không cần rê chuột) */}
                        {stopNoteOf(s) && (
                          <p className="mt-1 whitespace-nowrap pl-1 text-[11px] font-medium text-[#64748B]">{stopNoteOf(s)}</p>
                        )}
                      </td>
                      {/* Cột thao tác cố định bên phải khi bảng cuộn ngang */}
                      <td className="sticky right-0 z-[1] shadow-[-6px_0_8px_-6px_rgba(15,23,42,0.15)] bg-white px-3 py-3 transition-colors group-hover:bg-slate-50">
                        <div className="flex items-center justify-center gap-1">
                          <button
                            type="button"
                            title="Xem chi tiết"
                            aria-label="Xem chi tiết"
                            onClick={() => openDetail(s)}
                            className="rounded-lg p-1.5 text-[#64748B] hover:bg-slate-100 hover:text-[#2563EB]"
                          >
                            <Eye className="size-4" />
                          </button>
                          {isLive(s) && (
                            <button
                              type="button"
                              title="Dừng phiên"
                              aria-label="Dừng phiên"
                              onClick={() => guardStop(() => handleStop(s))}
                              disabled={isStopping}
                              className="rounded-lg p-1.5 text-red-500 hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-40"
                            >
                              <CircleStop className="size-4" />
                            </button>
                          )}
                          {canContinue(s) && (
                            <button
                              type="button"
                              title="Chạy tiếp các Page còn lại"
                              aria-label="Chạy tiếp"
                              onClick={() => guardContinue(() => handleContinue(s))}
                              disabled={isContinuing}
                              className="rounded-lg p-1.5 text-[#059669] hover:bg-emerald-50 disabled:cursor-not-allowed disabled:opacity-40"
                            >
                              <Play className="size-4" />
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 rounded-b-xl border-t border-[#E2E8F0] bg-[#F8FAFC]/80 px-4 py-3">
          <div className="flex items-center gap-2 text-xs text-[#64748B]">
            Hiển thị
            <CustomSelect
              className="w-16"
              size="sm"
              direction="up"
              value={pageSize}
              onChange={(n) => {
                setPageSize(n);
                setPage(1);
              }}
              options={PAGE_SIZE_OPTIONS}
            />
            <span>
              trong tổng số <b className="text-[#0F172A]">{fmtNum(total)}</b> phiên
            </span>
          </div>
          <Pager page={page} totalPages={totalPages} onChange={setPage} />
        </div>
      </section>

      {/* ══════ SESSION DETAIL MODAL ══════ */}
      {detailOpen && detail && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div className="absolute inset-0 bg-black/40" onClick={closeDetail} />
          <div
            role="dialog"
            aria-modal="true"
            aria-label={`Chi tiết phiên #${detail.id}`}
            className="relative z-10 flex max-h-[90vh] w-full max-w-5xl flex-col overflow-hidden rounded-2xl bg-white shadow-2xl"
          >
            {/* Header: mục tiêu · trạng thái (gộp lý do dừng) · loại tác vụ · thời gian */}
            <div className="flex items-start justify-between gap-4 border-b border-slate-100 px-6 py-4">
              <div className="min-w-0">
                <h2 className="truncate text-base font-bold text-slate-800" title={targetText(detail)}>
                  Phiên #{detail.id}: <span className="text-primary">{targetText(detail)}</span>
                </h2>
                <div className="mt-1.5 flex flex-wrap items-center gap-x-2.5 gap-y-1">
                  <StatusBadge status={detail.status} note={stopNoteOf(detail)} />
                  <span className="text-[11px] font-medium text-slate-500">{typeLabel(detail)}</span>
                  <span className="text-slate-300">·</span>
                  <TimeRange
                    start={detail.started_at}
                    end={detail.finished_at}
                    durationSeconds={detail.duration_seconds}
                    live={isLive(detail)}
                  />
                </div>
              </div>
              <div className="flex shrink-0 items-center gap-2">
                {canContinue(detail) && (
                  <button
                    type="button"
                    onClick={() => guardContinue(() => handleContinue(detail))}
                    disabled={isContinuing}
                    className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-emerald-200 bg-emerald-50 px-3 text-xs font-semibold text-emerald-700 hover:bg-emerald-100 disabled:opacity-50"
                  >
                    <Play className="size-3.5" /> Chạy tiếp
                  </button>
                )}
                <button type="button" onClick={closeDetail} aria-label="Đóng" className="rounded-lg p-1.5 hover:bg-slate-100">
                  <X className="size-4 text-slate-500" />
                </button>
              </div>
            </div>

            <StatGrid items={detailStats} />

            {/* Tài khoản quét + lỗi */}
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-slate-100 px-6 py-2.5">
              <span className="text-[11px] text-slate-400">Tài khoản</span>
              <AccountChips uids={[detail.account_uid]} names={accountNames} />
              {detail.error_message && (
                <span className="basis-full text-[11px] text-red-600">
                  Lỗi: <span className="font-semibold">{detail.error_message}</span>
                </span>
              )}
            </div>

            <DetailTabs
              tabs={[
                {
                  key: "data",
                  label: `${isPageJob(detail) ? "Page thu được" : "Page đã quét"}${detailCount ? ` (${fmtNum(detailCount)})` : ""}`,
                  Icon: BarChart2,
                },
                { key: "logs", label: `Nhật ký chạy${detailLogs.length ? ` (${fmtNum(detailLogs.length)})` : ""}`, Icon: ScrollText },
              ]}
              value={detailTab}
              onChange={setDetailTab}
              right={
                detailTab === "data" && isPageJob(detail) && detailCount > 0 ? (
                  <>
                    <ToolbarButton icon={detailSaveLoading ? Loader2 : FolderPlus} onClick={openDetailSave} disabled={detailSaveLoading}>
                      Lưu vào danh mục
                    </ToolbarButton>
                    <ToolbarButton icon={Download} tone="emerald" onClick={() => setDetailExportOpen(true)}>
                      Xuất file
                    </ToolbarButton>
                  </>
                ) : null
              }
            />

            {detailTab === "logs" ? (
              <div className="flex-1 overflow-auto p-4">
                <LiveLogConsole
                  title={`Nhật ký phiên #${detail.id}`}
                  logs={detailLogs}
                  phase={detail.status === "RUNNING" ? "running" : detail.status === "PAUSED" ? "paused" : "done"}
                />
                {!isLive(detail) && !detailLogs.length && (
                  <p className="mt-2 text-center text-[11px] text-slate-400">Phiên này không lưu nhật ký chạy.</p>
                )}
              </div>
            ) : (
              <>
                <div className="min-h-[240px] flex-1 overflow-auto">
                  {detailPagesLoading ? (
                    <div className="flex h-full min-h-[240px] items-center justify-center text-slate-400">
                      <div className="text-center">
                        <Loader2 className="mx-auto mb-2 size-6 animate-spin text-primary" />
                        <p className="text-xs">Đang tải danh sách Page...</p>
                      </div>
                    </div>
                  ) : detailPages.length === 0 ? (
                    <DetailEmpty
                      icon={isLive(detail) ? Loader2 : Inbox}
                      {...detailEmptyText}
                      action={
                        detailLogs.length ? (
                          <ToolbarButton icon={ScrollText} onClick={() => setDetailTab("logs")}>
                            Xem nhật ký chạy
                          </ToolbarButton>
                        ) : null
                      }
                    />
                  ) : (
                    <table className="w-full text-left text-[11px]">
                      <thead className="sticky top-0 z-[1] bg-slate-50">
                        <tr className="border-b border-slate-200 [&_th]:px-4 [&_th]:py-2.5 [&_th]:font-semibold [&_th]:uppercase [&_th]:text-slate-500">
                          <th className="w-12">STT</th>
                          <th>Page</th>
                          {isPageJob(detail) ? (
                            <>
                              <th className="text-right">Followers</th>
                              {detail.source_type === "HASHTAG" && <th className="text-right">Bài khớp hashtag</th>}
                              <th>Liên hệ</th>
                            </>
                          ) : (
                            <th className="text-right">Số {unitOf(detail)}</th>
                          )}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {detailPages.map((p, idx) => (
                          <tr key={p.page_key} className="hover:bg-slate-50 [&_td]:px-4 [&_td]:py-2">
                            <td className="font-mono text-slate-400">{(detailPage - 1) * DETAIL_PAGE_SIZE + idx + 1}</td>
                            <td>
                              <div className="flex min-w-0 items-center gap-2">
                                <Avatar className="size-7 shrink-0">
                                  {p.avatar_url && <AvatarImage src={p.avatar_url} />}
                                  <AvatarFallback className={AVATAR_COLORS[idx % AVATAR_COLORS.length]}>
                                    {initialsOf(p.page_name || "FB")}
                                  </AvatarFallback>
                                </Avatar>
                                <div className="min-w-0">
                                  <div className="flex min-w-0 items-center gap-1">
                                    <span className="max-w-[420px] truncate font-semibold text-slate-700" title={p.page_name || bareKey(p.page_key)}>
                                      {p.page_name || bareKey(p.page_key) || "—"}
                                    </span>
                                    {p.is_verified === true && <BadgeCheck className="size-3 shrink-0 text-blue-500" />}
                                    {p.page_url && (
                                      <a
                                        href={p.page_url}
                                        target="_blank"
                                        rel="noreferrer"
                                        title="Mở trang Facebook"
                                        aria-label={`Mở ${p.page_name || "page"} trên Facebook`}
                                        className="shrink-0 rounded p-0.5 text-slate-400 hover:bg-blue-50 hover:text-primary"
                                      >
                                        <ExternalLink className="size-3" />
                                      </a>
                                    )}
                                  </div>
                                  <span className="block max-w-[420px] truncate text-[10px] text-slate-400">
                                    {[cleanCategory(p.category), `ID: ${bareKey(p.page_key)}`].filter(Boolean).join(" · ")}
                                  </span>
                                </div>
                              </div>
                            </td>
                            {isPageJob(detail) ? (
                              <>
                                <td className="text-right font-mono text-slate-600">
                                  {p.follower_count ? fmtNum(p.follower_count) : "—"}
                                </td>
                                {detail.source_type === "HASHTAG" && (
                                  <td className="text-right font-mono text-slate-600">{p.hashtag_post_count ? fmtNum(p.hashtag_post_count) : "—"}</td>
                                )}
                                <td className="max-w-[220px] truncate text-slate-500" title={[p.phone, p.email].filter(Boolean).join(" · ")}>
                                  {[p.phone, p.email].filter(Boolean).join(" · ") || "—"}
                                </td>
                              </>
                            ) : (
                              <td className="text-right font-bold text-[#059669]">{fmtNum(p.item_count)}</td>
                            )}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>

                {detailTotal > 1 && (
                  <div className="flex items-center justify-end gap-1 border-t border-slate-100 px-6 py-3">
                    <Pager page={detailPage} totalPages={detailTotal} onChange={(p) => loadDetailPages(p)} />
                  </div>
                )}
              </>
            )}
          </div>

          <ExportFileModal
            open={detailExportOpen}
            onClose={() => setDetailExportOpen(false)}
            title={`Xuất page của phiên #${detail.id}`}
            scopes={[
              {
                id: "session",
                label: `Toàn bộ page thu được trong phiên #${detail.id}`,
                count: detailCount || null,
                fileName: `page_phien_${detail.id}`,
                getRows: () => loadAllSessionPages(detail.id),
              },
            ]}
            defaultScope="session"
            toTable={sessionPageTable}
            lineOf={(r) => bareKey(r.page_key)}
            txtLabel="Danh sách ID Page (.txt)"
            baseName={`page_phien_${detail.id}`}
            sheetName="Page"
            noun="page"
          />
          <SavePageListModal
            isOpen={detailSaveKeys !== null}
            onClose={() => setDetailSaveKeys(null)}
            pageKeys={detailSaveKeys || []}
          />
        </div>
      )}
    </div>
  );
}
