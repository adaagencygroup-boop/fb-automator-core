"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Search,
  Download,
  ExternalLink,
  Trash2,
  Plus,
  ListChecks,
  SlidersHorizontal,
  Eye,
  FolderInput,
} from "lucide-react";
import Link from "next/link";
import { toast } from "@/lib/toast";
import { getAccounts } from "@/modules/module_02_account_manager/service";
import { normalizeAccount, initialsOf } from "@/modules/module_07_group_spam/shared/components";
import { AVATAR_COLORS } from "@/modules/module_07_group_spam/shared/constants";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import { Checkbox } from "@/components/ui/checkbox";
import {
  createFollowerSession,
  deletePageFollowers,
  getActiveCampaign,
  getScannedPages,
  getPageFollowers,
  stopScanSession,
  pauseScanSession,
  resumeScanSession,
  getScanSessionDetail,
} from "../service";
import { LiveLogConsole, Pager, nowStamp, LIVE_STATUSES, parseJsonField, runDelete } from "../_shared";
import { SelectAccountsModal, SelectPagesModal, isAccountUsable } from "../shared/SelectPagesModal";
import {
  loadSavedAccountUids,
  saveSelectedAccountUids,
  resolveUsableSavedUids,
} from "../shared/accountStorage";
import { ScanActionButtons } from "../shared/ScanActionButtons";
import { clearScanState, fetchSavedSessions, loadScanState, saveScanState } from "../shared/scanStateStorage";
import { useActionLock } from "../shared/useActionLock";
import ExportFileModal from "../shared/ExportFileModal";
import SavePageListModal from "../shared/SavePageListModal";

const DONE_STATUSES = ["COMPLETED", "PARTIAL", "STOPPED", "FAILED"];
const PAGE_SIZE_OPTIONS = [10, 20, 50, 100];

function StepperBox({ value, onChange, min = 1, max = 5000, step = 1, disabled }) {
  return (
    <div className="inline-flex h-[30px] items-center overflow-hidden rounded-md border border-[#E2E8F0] bg-white">
      <button
        type="button"
        aria-label="Giảm"
        disabled={disabled || value <= min}
        onClick={() => onChange(Math.max(min, value - step))}
        className="flex h-full w-7 items-center justify-center border-r border-[#E2E8F0] text-xs font-bold text-[#94A3B8] hover:bg-slate-50 hover:text-[#475569] disabled:opacity-40"
      >
        -
      </button>
      <input
        type="number"
        min={min}
        max={max}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(Math.min(max, Math.max(min, Number(e.target.value) || min)))}
        className="h-full w-10 bg-white text-center text-xs font-semibold text-[#1E293B] outline-none [appearance:textfield] disabled:bg-slate-100 [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
      />
      <button
        type="button"
        aria-label="Tăng"
        disabled={disabled || value >= max}
        onClick={() => onChange(Math.min(max, value + step))}
        className="flex h-full w-7 items-center justify-center border-l border-[#E2E8F0] text-xs font-bold text-[#94A3B8] hover:bg-slate-50 hover:text-[#475569] disabled:opacity-40"
      >
        +
      </button>
    </div>
  );
}

function SelectedBadge({ count, unit, emptyText }) {
  return count > 0 ? (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-[#A7F3D0] bg-[#ECFDF5] px-3 py-1 text-xs font-medium text-[#047857]">
      <span className="size-2 rounded-full bg-[#10B981]" />
      Đã chọn: <strong className="font-bold">{count} {unit}</strong>
    </span>
  ) : (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-200 bg-amber-50 px-3 py-1 text-xs font-medium text-amber-700">
      <span className="size-2 rounded-full bg-amber-500" />
      {emptyText}
    </span>
  );
}

/** Mục "Tất cả page" ở cột trái: bảng hiện follower của mọi page trong phiên */
const ALL_PAGES = "__all_pages__";

function mapFollowerRow(row, idx = 0) {
  const key = row.follower_key || "";
  const uid = key.replace(/^id:|^user:/, "") || String(row.id || idx);
  return {
    id: String(row.id || `${key}_${idx}`),
    name: row.follower_name || uid || "—",
    uid,
    follower_key: key,
    profile_url: row.profile_url || (uid ? `https://www.facebook.com/${uid}` : ""),
    time: row.updated_at || row.created_at || "",
    page_key: row.page_key || "",
    page_name: row.page_name || row.page_key || "",
    avatar_url: row.avatar_url || "",
  };
}

function mapKhoToPage(p, idx = 0) {
  const uid = String(p.page_key || "").replace(/^id:|^user:/, "") || String(idx);
  return {
    id: p.id || p.page_key || `pg_${idx}`,
    page_key: p.page_key,
    page_id: uid,
    page_name: p.page_name || p.page_key,
    name: p.page_name || p.page_key,
    uid,
    page_url: p.page_url,
    category: p.category || "Fanpage",
    follower_count: p.follower_count || 0,
    followers_text: p.follower_count ? Number(p.follower_count).toLocaleString("vi-VN") : "—",
    scanned_post_count: p.scanned_post_count || 0,
    avatar_url: p.avatar_url || "",
    avatar_initials: initialsOf(p.page_name || p.page_key || "PG"),
    avatar_color: AVATAR_COLORS[idx % AVATAR_COLORS.length],
  };
}

function padStt(n) {
  return n < 10 ? `0${n}` : String(n);
}

function fmtNum(n) {
  return Number(n || 0).toLocaleString("vi-VN");
}

export default function PageScannerFollowers() {
  const [accounts, setAccounts] = useState([]);
  const [accountsLoading, setAccountsLoading] = useState(true);
  const [selectedUids, setSelectedUids] = useState([]);
  const [showAccountModal, setShowAccountModal] = useState(false);

  const [selectedPages, setSelectedPages] = useState([]);
  const [showPageModal, setShowPageModal] = useState(false);
  const [khoPages, setKhoPages] = useState([]);

  const [delayMin, setDelayMin] = useState(5);
  const [delayMax, setDelayMax] = useState(5);
  const [rotateEvery, setRotateEvery] = useState(50);
  const [maxPerPage, setMaxPerPage] = useState(50);
  const [prioritizeRecent, setPrioritizeRecent] = useState(true);
  const [dedupAcrossPages, setDedupAcrossPages] = useState(true);
  const keepBrowser = false;

  const [runPhase, setRunPhase] = useState("idle");
  // Vừa mở / quay lại trang: đang đọc phiên đang chạy từ máy chủ → khoá nút Bắt đầu
  const [syncing, setSyncing] = useState(true);
  const [sessionId, setSessionId] = useState(null);
  const [resultCount, setResultCount] = useState(0);
  const [logs, setLogs] = useState([]);
  const logId = useRef(0);
  const pollRef = useRef(null);
  const doneNotifiedRef = useRef(null); // session_id đã báo "hoàn tất" — chặn báo trùng
  // Khoá nút trong lúc xử lý: bấm liên tục chỉ chạy 1 lần, không bắn ra nhiều thông báo / yêu cầu
  const [isToggling, guardToggle] = useActionLock();
  const [isPausing, guardPause] = useActionLock();
  const [isDeleting, guardDelete] = useActionLock();
  const restoreSeqRef = useRef(0); // tăng khi bắt đầu / quét mới / rời trang → bỏ kết quả khôi phục về muộn

  const [resultPages, setResultPages] = useState([]);
  const [followersByPage, setFollowersByPage] = useState({});
  const [activePageKey, setActivePageKey] = useState("");
  const [leftSearch, setLeftSearch] = useState("");
  const [rightSearch, setRightSearch] = useState("");
  const [selectedRowIds, setSelectedRowIds] = useState([]);
  const [saveListIds, setSaveListIds] = useState(null); // != null → mở modal lưu follower vào danh mục
  const [tablePage, setTablePage] = useState(1);
  const [pageSize, setPageSize] = useState(PAGE_SIZE_OPTIONS[0]);
  const [sortBy, setSortBy] = useState("NEWEST");
  const [updatedAt, setUpdatedAt] = useState("");
  const scanPageKeysRef = useRef([]);

  const isBusy = runPhase === "running" || runPhase === "paused";
  const isPaused = runPhase === "paused";
  const showResults = runPhase !== "idle";
  // Đang chạy hoặc đang xem kết quả phiên vừa quét: khoá chọn page. "Quét mới" sẽ xoá danh sách page đã chọn,
  // nên chọn page lúc này sẽ bị mất (ticket #36) — phải bấm Quét mới trước rồi mới chọn page cho lần quét sau.
  const pagesLocked = showResults;

  const pushLog = useCallback((message, type = "info") => {
    logId.current += 1;
    setLogs((prev) => [...prev.slice(-200), { id: logId.current, timestamp: nowStamp(), message, type }]);
  }, []);

  const stopPolling = useCallback(() => {
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
  }, []);

  useEffect(() => () => stopPolling(), [stopPolling]);

  const syncSessionLogs = useCallback(
    (session) => {
      let lines = session?.logs;
      if (typeof lines === "string") {
        try {
          lines = JSON.parse(lines);
        } catch {
          lines = [];
        }
      }
      if (!Array.isArray(lines) || !lines.length) return;
      setLogs(
        lines.slice(-500).map((line, i) => ({
          id: `s${session.id || sessionId}_${line.ts}_${i}`,
          timestamp: line.ts || "—",
          message: line.message,
          type:
            line.level === "success"
              ? "success"
              : line.level === "warn"
                ? "warn"
                : line.level === "error"
                  ? "error"
                  : "info",
        })),
      );
    },
    [sessionId],
  );

  const refreshResults = useCallback(
    async (sid, pageKeys, phase = runPhase) => {
      const keys = pageKeys?.length ? pageKeys : scanPageKeysRef.current;
      if (!sid && !keys.length) return;
      try {
        const raw = [];
        let total = 0;
        for (let p = 1; p <= 100; p += 1) {
          const fl = await getPageFollowers({ session_id: sid || undefined, page: p, page_size: 1000 });
          const chunk = fl.items || [];
          total = Number(fl.total) || 0;
          raw.push(...chunk);
          if (chunk.length < 1000 || raw.length >= total) break;
        }
        const items = raw.map(mapFollowerRow);
        const byPage = {};
        for (const row of items) {
          const pk = row.page_key || "_unknown";
          if (!byPage[pk]) byPage[pk] = [];
          byPage[pk].push(row);
        }
        for (const pk of keys) {
          if (!byPage[pk]) byPage[pk] = [];
        }
        setFollowersByPage(byPage);
        setResultCount(total || items.length);
        setUpdatedAt(nowStamp());

        setResultPages((prev) => {
          const meta = new Map(prev.map((p) => [p.page_key, p]));
          return keys.map((pk, idx) => {
            const existing = meta.get(pk);
            const fromSel = selectedPages.find((p) => p.page_key === pk);
            const fromKho = khoPages.find((p) => p.page_key === pk);
            const count = (byPage[pk] || []).length;
            const isActive = phase === "running" || phase === "paused";
            let status = "QUEUE";
            let status_label = "Đang chờ hàng đợi";
            if (phase === "done") {
              status = count > 0 ? "DONE" : "QUEUE";
              status_label = count > 0 ? "Hoàn tất quét" : "Chưa có dữ liệu";
            } else if (isActive && (idx === 0 || count > 0)) {
              status = "RUNNING";
              status_label = "Đang thu thập...";
            } else if (!isActive && count > 0) {
              status = "DONE";
              status_label = "Hoàn tất quét";
            }
            return {
              page_key: pk,
              page_name:
                existing?.page_name || fromSel?.page_name || fromKho?.page_name || pk,
              page_url: existing?.page_url || fromSel?.page_url || fromKho?.page_url || "",
              follower_count:
                existing?.follower_count ??
                fromSel?.follower_count ??
                fromKho?.follower_count ??
                0,
              category: fromSel?.category || fromKho?.category || "Fanpage",
              scanned_uid_count: count,
              status,
              status_label,
              avatar_initials: initialsOf(
                existing?.page_name || fromSel?.page_name || fromKho?.page_name || pk,
              ),
            };
          });
        });
      } catch (err) {
        console.error(err);
      }
    },
    [khoPages, selectedPages, runPhase],
  );

  const startPoll = useCallback(
    (sid) => {
      stopPolling();
      // Mỗi nhịp poll là async: mạng chậm / mất kết nối thì các nhịp dồn lại rồi cùng trả về — cả loạt cùng thấy
      // phiên đã xong và bắn nhiều thông báo. inFlight: không gửi nhịp mới khi nhịp trước chưa xong;
      // doneNotifiedRef: mỗi phiên chỉ báo hoàn tất 1 lần.
      let inFlight = false;
      pollRef.current = setInterval(async () => {
        if (inFlight || doneNotifiedRef.current === sid) return;
        inFlight = true;
        try {
          const session = await getScanSessionDetail(sid);
          if (doneNotifiedRef.current === sid) return;
          if (session.status === "PAUSED") setRunPhase("paused");
          else if (session.status === "RUNNING") setRunPhase("running");
          syncSessionLogs(session);
          const count = session.total_unique || 0;
          setResultCount(count);
          await refreshResults(sid, scanPageKeysRef.current);
          if (DONE_STATUSES.includes(session.status) && doneNotifiedRef.current !== sid) {
            doneNotifiedRef.current = sid;
            stopPolling();
            setRunPhase("done");
            await refreshResults(sid, scanPageKeysRef.current, "done");
            toast.success(
              `Phiên FOLLOW #${sid} · ${session.status}/${session.stop_reason || "—"} · ${count} FL`,
              { key: `m11-followers-done-${sid}` },
            );
          }
        } catch (e) {
          console.error(e);
        } finally {
          inFlight = false;
        }
      }, 1500);
    },
    [stopPolling, syncSessionLogs, refreshResults],
  );

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        setAccountsLoading(true);
        const data = await getAccounts();
        if (cancelled) return;
        const normalized = (Array.isArray(data) ? data : data?.accounts || []).map((a, i) =>
          normalizeAccount(a, i),
        );
        setAccounts(normalized);
        const saved = loadSavedAccountUids("followers");
        if (saved && saved.length) {
          const usable = resolveUsableSavedUids(saved, normalized);
          setSelectedUids(usable);
        } else {
          setSelectedUids([]);
        }
      } catch (err) {
        toast.error(`Lỗi tải tài khoản: ${err.message}`);
      } finally {
        if (!cancelled) setAccountsLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const data = await getScannedPages({ page: 1, page_size: 200, sort_by: "followers" });
        if (!cancelled) setKhoPages(data.items || []);
      } catch {
        /* modal chọn page tự tải kho page của nó */
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  /* Khôi phục phiên FOLLOW đang chạy; không có thì phiên quét xong gần nhất (giống Module 3) */
  useEffect(() => {
    const seq = ++restoreSeqRef.current;
    const stale = () => seq !== restoreSeqRef.current;
    (async () => {
      try {
        const saved = loadScanState("followers");
        const data = await getActiveCampaign("FOLLOW").catch(() => null);
        if (stale()) return;
        const sessions =
          data?.active && data.sessions?.length
            ? data.sessions
            : await fetchSavedSessions("followers", saved?.sessionIds);
        if (stale() || !sessions.length) return;
        const top = sessions.find((s) => s.id === data?.primary_session_id) || sessions[sessions.length - 1];
        const isDone = DONE_STATUSES.includes(top.status);
        const cfg = (saved?.sessionIds || []).includes(top.id) ? saved.config || {} : {};
        const settings = parseJsonField(top.settings, {});
        const pageKeys = (settings.page_keys || []).filter(Boolean);
        let kho = [];
        try {
          kho = (await getScannedPages({ page: 1, page_size: 200, sort_by: "followers" })).items || [];
        } catch {
          kho = [];
        }
        if (stale()) return;
        // Page ngoài 200 dòng đầu của kho: lấy thông tin từ lựa chọn đã lưu
        const byKey = new Map([...(cfg.selectedPages || []), ...kho].map((p) => [p.page_key, p]));
        const pages = pageKeys.map((pk, i) => mapKhoToPage(byKey.get(pk) || { page_key: pk }, i));

        setSelectedPages(pages);
        if (settings.max_per_page) setMaxPerPage(Number(settings.max_per_page));
        if (typeof settings.skip_existing === "boolean") setDedupAcrossPages(settings.skip_existing);
        scanPageKeysRef.current = pageKeys;
        setResultPages(
          pages.map((p) => ({
            page_key: p.page_key,
            page_name: p.page_name,
            page_url: p.page_url || "",
            follower_count: p.follower_count || 0,
            category: p.category || "Fanpage",
            scanned_uid_count: 0,
            status: "QUEUE",
            status_label: "Đang chờ hàng đợi",
            avatar_initials: p.avatar_initials,
          })),
        );
        setActivePageKey(pageKeys.length > 1 ? ALL_PAGES : pageKeys[0] || "");
        if (cfg.selectedPages !== undefined) {
          // Lựa chọn lưu cũ chưa có avatar / link ảnh có thể hết hạn → ưu tiên avatar trong kho
          setSelectedPages(
            cfg.selectedPages.map((p) => ({
              ...p,
              avatar_url: byKey.get(p.page_key)?.avatar_url || p.avatar_url || "",
            })),
          );
        }
        if (cfg.delayMin !== undefined) setDelayMin(cfg.delayMin);
        if (cfg.delayMax !== undefined) setDelayMax(cfg.delayMax);
        if (cfg.rotateEvery !== undefined) setRotateEvery(cfg.rotateEvery);
        if (cfg.maxPerPage !== undefined) setMaxPerPage(cfg.maxPerPage);
        if (cfg.prioritizeRecent !== undefined) setPrioritizeRecent(cfg.prioritizeRecent);
        if (cfg.dedupAcrossPages !== undefined) setDedupAcrossPages(cfg.dedupAcrossPages);
        if (cfg.activePageKey !== undefined) setActivePageKey(cfg.activePageKey);
        setSessionId(top.id);
        setResultCount(top.total_unique || 0);
        setRunPhase(isDone ? "done" : top.status === "PAUSED" ? "paused" : "running");
        setSyncing(false); // đã biết phiên còn chạy hay không → mở khoá nút
        syncSessionLogs(top);
        saveScanState("followers", { sessionIds: [top.id] });
        const statusVi =
          {
            RUNNING: "đang chạy",
            PAUSED: "đang tạm dừng",
            COMPLETED: "hoàn tất",
            PARTIAL: "một phần",
            STOPPED: "đã dừng",
            FAILED: "lỗi",
          }[String(top.status || "").toUpperCase()] || "đang chạy";
        pushLog(`Đã khôi phục phiên quét người theo dõi #${top.id} (${statusVi}).`, "info");
        if (isDone) refreshResults(top.id, pageKeys, "done");
        else startPoll(top.id);
      } catch {
        /* không có phiên đang chạy */
      } finally {
        if (!stale()) setSyncing(false);
      }
    })();
    return () => {
      restoreSeqRef.current += 1;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleStart = () => {
    // Chưa đồng bộ xong phiên đang chạy → không cho tạo phiên mới (máy chủ sẽ báo lỗi vì phiên cũ còn chạy)
    if (syncing) return;
    if (!selectedUids || !selectedUids.length) {
      toast.warning("Chưa chọn tài khoản", { key: "m11-followers-start" });
      return;
    }
    const usable = accounts.filter((a) => selectedUids.includes(a.uid) && isAccountUsable(a));
    if (!usable.length) {
      toast.warning("Không có tài khoản khả dụng (Live & Đã đăng nhập) trong danh sách đã chọn.", {
        key: "m11-followers-start",
      });
      return;
    }
    if (!selectedPages.length) {
      toast.warning("Chọn ít nhất 1 Page muốn quét.", { key: "m11-followers-start" });
      return;
    }
    const pageKeys = selectedPages.map((p) => p.page_key).filter(Boolean);
    if (!pageKeys.length) {
      toast.warning("Danh sách page thiếu page_key.", { key: "m11-followers-start" });
      return;
    }

    return (async () => {
      try {
        // Thứ tự xoay vòng = thứ tự acc Live đã chọn
        const accountUids = usable.map((a) => a.uid);
        const accountUid = accountUids[0];

        const targetFollowers = Math.max(pageKeys.length * maxPerPage, maxPerPage);

        restoreSeqRef.current += 1;
        stopPolling();
        setRunPhase("running");
        setLogs([]);
        setResultCount(0);
        setFollowersByPage({});
        setSelectedRowIds([]);
        setTablePage(1);
        scanPageKeysRef.current = pageKeys;
        setResultPages(
          selectedPages.map((p, idx) => ({
            page_key: p.page_key,
            page_name: p.page_name || p.name || p.page_key,
            page_url: p.page_url || "",
            follower_count: p.follower_count || 0,
            category: p.category || "Fanpage",
            scanned_uid_count: 0,
            status: idx === 0 ? "RUNNING" : "QUEUE",
            status_label: idx === 0 ? "Đang thu thập..." : "Đang chờ hàng đợi",
            avatar_initials: p.avatar_initials || initialsOf(p.page_name || p.name || p.page_key),
          })),
        );
        setActivePageKey(pageKeys.length > 1 ? ALL_PAGES : pageKeys[0] || "");
        pushLog(
          `Đang khởi tạo phiên quét người theo dõi cho ${pageKeys.length} Page (tối đa ${maxPerPage.toLocaleString("vi-VN")} người/Page · nghỉ ${delayMin}–${delayMax} giây)…`,
          "info",
        );

        const res = await createFollowerSession({
          page_keys: pageKeys,
          account_uid: accountUid,
          account_uids: accountUids,
          rotate_every: rotateEvery,
          rotate_on_checkpoint: true,
          keep_browser: keepBrowser,
          target_followers: targetFollowers,
          max_per_page: maxPerPage,
          idle_timeout_s: 90,
          skip_existing: dedupAcrossPages,
          source_list_id: null,
          // "Khoảng cách giữa các lần quét" = giãn cách ngẫu nhiên giữa 2 Page
          page_delay_min_s: delayMin,
          page_delay_max_s: delayMax,
        });

        saveScanState("followers", { sessionIds: [res.session_id] });
        setSessionId(res.session_id);
        pushLog(`Đã bắt đầu phiên quét #${res.session_id}.`, "success");
        if (prioritizeRecent) {
          pushLog("Ưu tiên người theo dõi gần đây: Facebook liệt kê người theo dõi mới nhất trước.", "info");
        }
        if (accountUids.length > 1) {
          pushLog(`Xoay vòng ${accountUids.length} tài khoản · đổi sau ${rotateEvery} Page / tài khoản.`, "info");
        }
        toast.success(`Đã bắt đầu quét người theo dõi (phiên #${res.session_id}).`, { key: "m11-followers-start" });
        startPoll(res.session_id);
      } catch (err) {
        setRunPhase("idle");
        const msg = err.message || "Lỗi tạo phiên";
        toast.error(msg, { key: "m11-followers-start" });
        pushLog(msg, "error");
      }
    })();
  };

  /* Lưu cấu hình kèm phiên đang xem để vào lại trang vẫn còn */
  const configJson = JSON.stringify({
    selectedPages,
    delayMin,
    delayMax,
    rotateEvery,
    maxPerPage,
    prioritizeRecent,
    dedupAcrossPages,
    activePageKey,
  });
  useEffect(() => {
    if (runPhase !== "idle") saveScanState("followers", { config: JSON.parse(configJson) });
  }, [runPhase, configJson]);

  /** "Quét mới": bỏ phiên đang xem (dữ liệu trong kho không bị xóa). */
  const handleNewScan = () => {
    restoreSeqRef.current += 1;
    setSyncing(false); // huỷ lần khôi phục đang dở → nó không tự mở khoá được nữa
    stopPolling();
    clearScanState("followers");
    setRunPhase("idle");
    setSessionId(null);
    setLogs([]);
    setResultCount(0);
    setSelectedPages([]);
    setResultPages([]);
    setFollowersByPage({});
    setActivePageKey("");
    setSelectedRowIds([]);
    setTablePage(1);
    scanPageKeysRef.current = [];
  };

  const handlePauseResume = async () => {
    if (!sessionId) return;
    try {
      if (isPaused) {
        await resumeScanSession(sessionId);
        setRunPhase("running");
        pushLog("Tiếp tục phiên.", "info");
      } else {
        await pauseScanSession(sessionId);
        setRunPhase("paused");
        pushLog("Tạm dừng phiên.", "warn");
      }
    } catch (err) {
      toast.error(err.message, { key: "m11-followers-pause" });
    }
  };

  const handleStop = async () => {
    if (!sessionId) {
      setRunPhase("idle");
      return;
    }
    try {
      await stopScanSession(sessionId);
      pushLog("Dừng khẩn cấp.", "warn");
      stopPolling();
      setRunPhase("done");
      await refreshResults(sessionId, scanPageKeysRef.current, "done");
    } catch (err) {
      toast.error(err.message, { key: "m11-followers-stop" });
    }
  };

  const handleToggleExecution = () => (isBusy ? handleStop() : handleStart());

  const filteredLeftPages = useMemo(() => {
    const q = leftSearch.trim().toLowerCase();
    if (!q) return resultPages;
    return resultPages.filter((p) =>
      `${p.page_name || ""} ${p.page_key || ""}`.toLowerCase().includes(q),
    );
  }, [resultPages, leftSearch]);

  const isAllPages = activePageKey === ALL_PAGES && resultPages.length > 1;
  const activePage = useMemo(() => {
    if (isAllPages) {
      return {
        page_key: ALL_PAGES,
        page_name: `Tất cả ${resultPages.length} page`,
        name: `tat_ca_${resultPages.length}_page`,
        follower_count: resultPages.reduce((sum, p) => sum + (Number(p.follower_count) || 0), 0),
      };
    }
    return resultPages.find((p) => p.page_key === activePageKey) || resultPages[0] || null;
  }, [resultPages, activePageKey, isAllPages]);

  const activeFollowers = useMemo(() => {
    const key = activePage?.page_key;
    let list = key === ALL_PAGES ? Object.values(followersByPage).flat() : key ? followersByPage[key] || [] : [];
    const q = rightSearch.trim().toLowerCase();
    if (q) {
      list = list.filter((u) =>
        `${u.name} ${u.uid} ${u.profile_url}`.toLowerCase().includes(q),
      );
    }
    if (sortBy === "NAME") {
      list = [...list].sort((a, b) => String(a.name).localeCompare(String(b.name), "vi"));
    } else {
      list = [...list].sort((a, b) => String(b.time).localeCompare(String(a.time)));
    }
    return list;
  }, [followersByPage, activePage, rightSearch, sortBy]);

  const totalPages = Math.max(1, Math.ceil(activeFollowers.length / pageSize) || 1);

  useEffect(() => {
    if (tablePage > totalPages) setTablePage(totalPages);
  }, [tablePage, totalPages]);

  const pagedFollowers = useMemo(() => {
    const start = (tablePage - 1) * pageSize;
    return activeFollowers.slice(start, start + pageSize);
  }, [activeFollowers, tablePage, pageSize]);

  const resetResultSelection = () => {
    setTablePage(1);
    setSelectedRowIds([]);
  };

  /* Một nút "Xuất toàn bộ file" → hộp thoại chọn định dạng (Excel / CSV / TXT) + phạm vi */
  const [exportOpen, setExportOpen] = useState(false);
  const allFollowers = useMemo(() => Object.values(followersByPage).flat(), [followersByPage]);
  const exportScopes = [
    {
      id: "selected",
      label: "Các UID đã chọn",
      count: selectedRowIds.length,
      fileName: "followers_da_chon",
      getRows: () => activeFollowers.filter((u) => selectedRowIds.includes(u.id)),
    },
    {
      id: "page",
      label: isAllPages
        ? `UID của tất cả ${resultPages.length} page trong phiên`
        : `UID của page đang xem${activePage?.page_name ? ` "${activePage.page_name}"` : ""}`,
      count: activeFollowers.length,
      fileName: `followers_${activePage?.name || activePage?.page_key || "page"}`,
      getRows: () => activeFollowers,
    },
    {
      id: "all",
      label: "Toàn bộ UID của phiên quét (mọi page)",
      count: allFollowers.length,
      fileName: "followers_toan_bo",
      getRows: () => allFollowers,
    },
  ];
  const followerTable = (rows) => ({
    headers: ["STT", "Họ và tên", "UID Facebook", "Link cá nhân", "Ảnh đại diện", "Page nguồn", "Thời gian quét"],
    rows: rows.map((u, i) => [i + 1, u.name || "", String(u.uid || ""), u.profile_url || "", u.avatar_url || "", u.page_name || u.page_key || "", u.time || ""]),
    widths: [6, 28, 20, 42, 40, 28, 20],
  });

  /** Xóa UID khỏi kho followers (DB) rồi tải lại kết quả phiên. */
  const deleteFollowerRows = async (rowIds) => {
    const ids = rowIds.map(Number).filter((n) => Number.isInteger(n) && n > 0);
    const n = await runDelete({
      count: ids.length,
      noun: "UID",
      request: () => deletePageFollowers({ follower_ids: ids }),
    });
    if (n == null) return;
    setSelectedRowIds((prev) => prev.filter((id) => !rowIds.includes(id)));
    await refreshResults(sessionId, scanPageKeysRef.current);
  };

  const handleDeleteSelected = () => deleteFollowerRows(selectedRowIds);

  return (
    <div className="-m-6 min-h-full space-y-6 bg-[#F4F7FC] p-6">
      <div>
        <h1 className="font-heading text-xl font-bold text-[#0F172A]">
          Quét danh sách theo dõi page
        </h1>
        <p className="mt-1 max-w-3xl text-xs text-[#64748B]">
          Thu thập danh sách người thích hoặc theo dõi trang, lọc thành viên mới và trích xuất
          UID/Profile tự động
          {sessionId ? (
            <span className="text-[#475569]">
              . Phiên #{sessionId}
              {resultCount > 0 ? ` · ${fmtNum(resultCount)} FL` : ""} ·{" "}
            </span>
          ) : (
            ". "
          )}
          <Link href="/scanner/list-followers" className="font-medium text-[#2563EB] hover:underline">
            Xem DS followers
          </Link>
        </p>
      </div>

      {/* Figma 2890-35336 — 2 config cards */}
      <div className="grid items-stretch gap-6 xl:grid-cols-2">
        <div className="flex flex-col rounded-xl border border-[#E2E8F0] bg-white p-6 shadow-[0_1px_2px_rgba(0,0,0,0.05)]">
          <div className="mb-5 flex items-center gap-2.5 border-b border-[#F1F5F9] pb-2">
            <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-[#2563EB] text-xs font-bold text-white">
              1
            </span>
            <h3 className="font-heading text-base font-semibold text-[#0F172A]">
              Cấu hình chung, Chọn tài khoản &amp; Nhóm quét
            </h3>
          </div>

          <div className="space-y-5">
            <div>
              <p className="mb-2.5 text-xs font-semibold uppercase tracking-[0.6px] text-[#64748B]">
                TÀI KHOẢN THỰC THI QUÉT
              </p>
              <div className="flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  disabled={isBusy}
                  onClick={() => setShowAccountModal(true)}
                  className="inline-flex h-8 items-center gap-2 rounded-lg bg-[#2563EB] px-4 text-xs font-semibold text-white shadow-sm transition hover:bg-[#1D4ED8] disabled:opacity-60"
                >
                  <Plus className="size-3.5 stroke-[2.5]" />
                  Chọn tài khoản
                </button>
                <SelectedBadge count={selectedUids.length} unit="tài khoản" emptyText="Chưa chọn tài khoản" />
              </div>
            </div>

            <div>
              <p className="mb-2.5 text-xs font-semibold uppercase tracking-[0.6px] text-[#64748B]">
                CHỈ ĐỊNH NHÓM CẦN QUÉT
              </p>
              <div className="flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  disabled={pagesLocked}
                  onClick={() => setShowPageModal(true)}
                  className="inline-flex h-8 items-center gap-2 rounded-lg bg-[#2563EB] px-4 text-xs font-semibold text-white shadow-sm transition hover:bg-[#1D4ED8] disabled:cursor-not-allowed disabled:opacity-60"
                >
                  <Plus className="size-3.5 stroke-[2.5]" />
                  Chọn page muốn quét
                </button>
                <SelectedBadge count={selectedPages.length} unit="page" emptyText="Chưa chọn page" />
              </div>
              {pagesLocked && !isBusy && (
                <p className="mt-2 text-[11px] text-amber-600">
                  Phiên quét đã kết thúc — bấm <b>Quét mới</b> để chọn page cho lần quét tiếp theo.
                </p>
              )}
            </div>

            <div className="pt-0.5">
              <p className="mb-2.5 text-xs font-medium text-[#334155]">
                Khoảng cách giữa các lần quét
              </p>
              <div className="flex items-center gap-2">
                <StepperBox
                  value={delayMin}
                  onChange={(v) => {
                    setDelayMin(v);
                    if (v > delayMax) setDelayMax(v);
                  }}
                  min={1}
                  max={180}
                  disabled={isBusy}
                />
                <span className="text-xs text-[#64748B]">đến</span>
                <StepperBox
                  value={delayMax}
                  onChange={(v) => setDelayMax(Math.max(delayMin, v))}
                  min={1}
                  max={180}
                  disabled={isBusy}
                />
                <span className="text-xs text-[#64748B]">giây</span>
              </div>
            </div>
          </div>
        </div>

        <div className="flex flex-col rounded-xl border border-[#E2E8F0] bg-white p-6 shadow-[0_1px_2px_rgba(0,0,0,0.05)]">
          <div className="mb-5 flex items-center gap-2.5 border-b border-[#F1F5F9] pb-2">
            <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-[#2563EB] text-xs font-bold text-white">
              2
            </span>
            <h3 className="font-heading text-base font-semibold text-[#0F172A]">
              Cấu hình quét nâng cao &amp; Bộ lọc
            </h3>
          </div>

          <div className="flex flex-1 flex-col space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <span className="text-xs font-medium text-[#334155]">
                Đổi tài khoản mới khi quét được
              </span>
              <div className="flex items-center gap-2">
                <StepperBox
                  value={rotateEvery}
                  onChange={setRotateEvery}
                  min={1}
                  max={500}
                  step={5}
                  disabled={isBusy}
                />
                <span className="min-w-[7.5rem] text-xs text-[#64748B]">page / tài khoản</span>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3">
              <span className="text-xs font-medium text-[#334155]">Mỗi page quét tối đa</span>
              <div className="flex items-center gap-2">
                <StepperBox
                  value={maxPerPage}
                  onChange={setMaxPerPage}
                  min={10}
                  max={5000}
                  step={10}
                  disabled={isBusy}
                />
                <span className="min-w-[7.5rem] text-xs text-[#64748B]">followers / page</span>
              </div>
            </div>

            <div className="mt-auto space-y-3.5 pt-2">
              <label className="flex cursor-pointer items-center gap-2 select-none">
                <Checkbox
                  checked={prioritizeRecent}
                  disabled={isBusy}
                  onCheckedChange={(c) => setPrioritizeRecent(!!c)}
                />
                <span className="text-xs font-medium text-[#334155]">
                  Ưu tiên quét người mới theo dõi gần đây
                </span>
              </label>
              <label className="flex cursor-pointer items-center gap-2 select-none">
                <Checkbox
                  checked={dedupAcrossPages}
                  disabled={isBusy}
                  onCheckedChange={(c) => setDedupAcrossPages(!!c)}
                />
                <span className="text-xs font-medium text-[#334155]">
                  Tự động kiểm tra trùng UID giữa các page
                </span>
              </label>
            </div>
          </div>
        </div>
      </div>

      {/* Preview — Figma */}
      <div className="overflow-hidden rounded-xl border border-[#E2E8F0] bg-white shadow-[0_1px_2px_rgba(0,0,0,0.05)]">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#E2E8F0] bg-[#F0F7FF] px-6 py-4">
          <div className="flex items-center gap-3">
            <div className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-white text-[#2563EB] shadow-sm">
              <ListChecks className="size-4" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2.5">
                <h3 className="font-heading text-base font-semibold text-[#0F172A]">
                  Xem trước danh sách page muốn quét
                </h3>
                <span className="rounded-full bg-[#EFF6FF] px-2.5 py-0.5 text-[11px] font-bold text-[#2563EB]">
                  {selectedPages.length} page hợp lệ
                </span>
              </div>
              <p className="mt-0.5 text-xs text-[#64748B]">
                Danh sách các trang đã sẵn sàng cào danh sách followers
              </p>
            </div>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full min-w-[760px] text-left text-xs">
            <thead className="bg-[#F8FAFC] text-xs uppercase tracking-[0.3px] text-[#64748B] [&_th]:py-3 [&_th]:font-semibold">
              <tr className="border-b border-[#E2E8F0]">
                <th className="w-16 px-6 py-3">STT</th>
                <th className="px-4 py-3">TÊN FANPAGE &amp; ID</th>
                <th className="px-4 py-3">NGÀNH NGHỀ / LOẠI PAGE</th>
                <th className="px-4 py-3">QUY MÔ / FOLLOWERS</th>
                <th className="w-24 px-6 py-3 text-center">THAO TÁC</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#F1F5F9]">
              {selectedPages.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-6 py-8 text-center text-[#94A3B8]">
                    Chưa chọn Fanpage. Nhấn &ldquo;Chọn page muốn quét&rdquo; để thêm.
                  </td>
                </tr>
              ) : (
                selectedPages.map((page, idx) => (
                  <tr key={page.page_key || page.id} className="hover:bg-[#F8FAFC]">
                    <td className="px-6 py-3.5 font-mono text-[#64748B]">{padStt(idx + 1)}</td>
                    <td className="px-4 py-3.5">
                      <div className="flex items-center gap-3">
                        <div
                          className={`relative flex overflow-hidden size-9 shrink-0 items-center justify-center rounded-full text-xs font-bold ${
                            page.avatar_color || "bg-indigo-100 text-indigo-700"
                          }`}
                        >
                          {page.avatar_initials || initialsOf(page.name || page.page_name)}
                          <AvatarImage
                            src={page.avatar_url}
                            className="absolute inset-0"
                            onError={(e) => {
                              e.currentTarget.style.display = "none";
                            }}
                          />
                        </div>
                        <div className="min-w-0">
                          <p className="font-semibold text-[#0F172A]">
                            {page.name || page.page_name}
                          </p>
                          <p className="font-mono text-[11px] text-[#94A3B8]">
                            UID: {page.page_id || page.uid}
                          </p>
                        </div>
                      </div>
                    </td>
                    <td className="px-4 py-3.5 text-[#475569]">{page.category || "Fanpage"}</td>
                    <td className="px-4 py-3.5 font-bold text-[#0F172A]">
                      {page.followers_text || fmtNum(page.follower_count)} Followers
                    </td>
                    <td className="px-6 py-3.5 text-center">
                      <button
                        type="button"
                        disabled={pagesLocked}
                        onClick={() =>
                          setSelectedPages((prev) =>
                            prev.filter((p) => p.page_key !== page.page_key),
                          )
                        }
                        className="rounded-lg p-1.5 text-[#94A3B8] hover:bg-[#FEE2E2] hover:text-[#EF4444] disabled:opacity-40"
                        title="Xóa page"
                      >
                        <Trash2 className="size-4" />
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* CTA */}
      <ScanActionButtons
        live={isBusy}
        paused={isPaused}
        showNewScan={showResults}
        startDisabled={isToggling || accountsLoading || syncing}
        controlDisabled={isToggling || isPausing}
        syncing={syncing}
        onStart={() => guardToggle(handleToggleExecution)}
        onPauseResume={() => guardPause(handlePauseResume)}
        onStop={() => guardToggle(handleToggleExecution)}
        onNewScan={handleNewScan}
      />

      {/* Results — Figma master-detail, chỉ hiện khi quét xong */}
      {showResults ? (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <h3 className="font-heading text-base font-bold text-[#0F172A]">
                Kết quả quét người theo dõi
              </h3>
              <span className="rounded-full bg-[#EFF6FF] px-3 py-0.5 text-xs font-bold text-[#2563EB]">
                {fmtNum(resultCount)} UID thu thập
              </span>
            </div>
            <button
              type="button"
              onClick={() => setExportOpen(true)}
              className="inline-flex h-[34px] cursor-pointer items-center gap-2 rounded-lg border border-[#A7F3D0] bg-[#ECFDF5] px-3.5 text-xs font-semibold text-[#047857] hover:bg-emerald-100 disabled:cursor-not-allowed disabled:opacity-60"
            >
              <Download className="size-4" />
              Xuất toàn bộ file
            </button>
          </div>

          <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-12">
            {/* Left — Danh mục Page mục tiêu */}
            <div className="flex flex-col rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm lg:col-span-4">
              <div className="mb-3 flex items-center justify-between">
                <span className="text-xs font-bold text-[#0F172A]">
                  Danh mục Page mục tiêu ({filteredLeftPages.length})
                </span>
                <SlidersHorizontal className="size-3.5 text-[#64748B]" />
              </div>

              <div className="relative mb-3">
                <Search className="absolute top-1/2 left-3 size-3.5 -translate-y-1/2 text-[#94A3B8]" />
                <input
                  value={leftSearch}
                  onChange={(e) => setLeftSearch(e.target.value)}
                  placeholder="Tìm tên Page, UID..."
                  className="h-[34px] w-full rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] pr-3 pl-9 text-xs text-[#0F172A] outline-none focus:border-[#2563EB] focus:bg-white"
                />
              </div>

              <div className="max-h-[440px] space-y-2.5 overflow-y-auto overscroll-contain pr-1">
                {filteredLeftPages.length === 0 ? (
                  <p className="py-8 text-center text-xs text-[#94A3B8]">Chưa có page trong phiên</p>
                ) : (
                  <>
                  {resultPages.length > 1 && !leftSearch.trim() ? (
                    <button
                      type="button"
                      onClick={() => {
                        setActivePageKey(ALL_PAGES);
                        resetResultSelection();
                      }}
                      className={`w-full cursor-pointer rounded-xl border p-3.5 text-left transition ${
                        isAllPages
                          ? "border-2 border-[#2563EB] bg-[#EFF6FF]/30 shadow-sm"
                          : "border-[#E2E8F0] bg-white hover:bg-[#F8FAFC]"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-bold text-[#0F172A]">Tất cả page trong phiên</span>
                        <span className="rounded-full bg-[#EFF6FF] px-2 py-0.5 text-[10px] font-semibold text-[#1D4ED8]">
                          {fmtNum(resultPages.length)} page
                        </span>
                      </div>
                      <div className="mt-2 text-[11px] text-[#64748B]">
                        Đã quét:{" "}
                        <strong className={isAllPages ? "font-bold text-[#2563EB]" : "font-semibold text-[#334155]"}>
                          {fmtNum(Object.values(followersByPage).reduce((n, l) => n + l.length, 0))} UID
                        </strong>
                      </div>
                    </button>
                  ) : null}
                  {filteredLeftPages.map((pg, idx) => {
                    const active = !isAllPages && activePage?.page_key === pg.page_key;
                    const done = pg.status === "DONE" || (pg.scanned_uid_count || 0) > 0;
                    return (
                      <button
                        key={pg.page_key}
                        type="button"
                        onClick={() => {
                          setActivePageKey(pg.page_key);
                          resetResultSelection();
                        }}
                        className={`w-full cursor-pointer rounded-xl border p-3.5 text-left transition ${
                          active
                            ? "border-2 border-[#2563EB] bg-[#EFF6FF]/30 shadow-sm"
                            : "border-[#E2E8F0] bg-white hover:bg-[#F8FAFC]"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="truncate text-xs font-bold text-[#0F172A]">
                            {pg.page_name}
                          </span>
                          <span
                            className={`size-2 shrink-0 rounded-full ${
                              done ? "bg-[#10B981]" : "bg-[#CBD5E1]"
                            }`}
                          />
                        </div>
                        <div className="mt-2 flex items-center justify-between gap-2 text-[11px] text-[#64748B]">
                          <span>
                            Quy mô:{" "}
                            <strong className="text-[#0F172A]">
                              {fmtNum(pg.follower_count)}
                            </strong>{" "}
                            followers
                          </span>
                          <span
                            className={
                              active
                                ? "font-bold text-[#2563EB]"
                                : "font-semibold text-[#334155]"
                            }
                          >
                            Đã quét: {fmtNum(pg.scanned_uid_count)} UID
                          </span>
                        </div>
                      </button>
                    );
                  })}
                  </>
                )}
              </div>

              <div className="mt-4 flex items-center justify-between border-t border-[#F1F5F9] pt-3 text-xs">
                <span className="text-[#64748B]">Tổng UID đã xử lý:</span>
                <strong className="font-mono font-bold text-[#2563EB]">
                  {fmtNum(resultCount)} UID
                </strong>
              </div>
            </div>

            {/* Right — chi tiết UID */}
            <div className="flex flex-col rounded-xl border border-[#E2E8F0] bg-white p-5 shadow-sm lg:col-span-8">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#F1F5F9] pb-3.5">
                <div>
                  <h4 className="font-heading text-sm font-bold text-[#0F172A]">
                    {activePage?.page_name || "Chọn page bên trái"}
                  </h4>
                  <p className="mt-0.5 text-xs text-[#64748B]">
                    Quy mô:{" "}
                    <strong className="text-[#0F172A]">
                      {fmtNum(activePage?.follower_count)}
                    </strong>{" "}
                    Followers • Đã thu thập:{" "}
                    <strong className="font-mono text-[#2563EB]">
                      {fmtNum(activeFollowers.length)}
                    </strong>{" "}
                    UID
                    {updatedAt ? ` • Cập nhật: ${updatedAt}` : null}
                  </p>
                </div>
              </div>

              <div className="relative my-3.5">
                <Search className="absolute top-1/2 left-3.5 size-4 -translate-y-1/2 text-[#94A3B8]" />
                <input
                  value={rightSearch}
                  onChange={(e) => {
                    setRightSearch(e.target.value);
                    resetResultSelection();
                  }}
                  placeholder="Tìm UID, Tên..."
                  className="h-[34px] w-full rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] pr-4 pl-10 text-xs text-[#0F172A] outline-none focus:border-[#2563EB] focus:bg-white"
                />
              </div>

              <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-xl bg-[#F8FAFC] px-3.5 py-2">
                <div className="flex items-center gap-2 text-xs font-bold text-[#2563EB]">
                  <span className="flex size-5 items-center justify-center rounded-full bg-[#2563EB] text-[10px] text-white">
                    {selectedRowIds.length}
                  </span>
                  Đã chọn: {selectedRowIds.length} UID
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      // Có tick → lưu các UID đã chọn; chưa tick → lưu toàn bộ UID của page đang xem
                      const src = selectedRowIds.length
                        ? activeFollowers.filter((u) => selectedRowIds.includes(u.id))
                        : activeFollowers;
                      const ids = src.map((u) => Number(u.id)).filter((n) => Number.isInteger(n) && n > 0);
                      if (!ids.length) {
                        toast.warning("Chưa có follower nào đã lưu trong kho để thêm vào danh mục.", {
                          key: "m11-followers-save-list",
                        });
                        return;
                      }
                      setSaveListIds(ids);
                    }}
                    className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-[#E2E8F0] bg-white px-3 py-1.5 text-xs font-semibold text-[#0F172A] hover:bg-slate-50"
                  >
                    <FolderInput className="size-3.5" />
                    {selectedRowIds.length ? "Lưu vào danh mục" : "Lưu tất cả vào danh mục"}
                  </button>
                  <button
                    type="button"
                    onClick={() => guardDelete(handleDeleteSelected)}
                    disabled={isDeleting}
                    className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-[#FECACA] bg-[#FEF2F2] px-3 py-1.5 text-xs font-semibold text-[#DC2626] hover:bg-[#FEE2E2] disabled:cursor-not-allowed disabled:opacity-60"
                  >
                    <Trash2 className="size-3.5" />
                    Xóa
                  </button>
                </div>
              </div>

              <div className="h-[clamp(280px,calc(100vh-360px),480px)] overflow-auto overscroll-contain">
                <table className="w-full text-left text-xs">
                  <thead className="sticky top-0 z-20 bg-[#F8FAFC] text-xs uppercase tracking-[0.3px] text-[#64748B] [&_th]:py-3 [&_th]:font-semibold">
                    <tr className="border-b border-[#E2E8F0]">
                      <th className="w-8 px-3 py-2.5">
                        <Checkbox
                          checked={
                            pagedFollowers.length > 0 &&
                            pagedFollowers.every((u) => selectedRowIds.includes(u.id))
                          }
                          onCheckedChange={(c) => {
                            if (c) {
                              setSelectedRowIds((prev) => [
                                ...new Set([...prev, ...pagedFollowers.map((u) => u.id)]),
                              ]);
                            } else {
                              const drop = new Set(pagedFollowers.map((u) => u.id));
                              setSelectedRowIds((prev) => prev.filter((id) => !drop.has(id)));
                            }
                          }}
                        />
                      </th>
                      <th className="w-12 px-2 py-2.5">STT</th>
                      <th className="px-3 py-2.5">HỌ VÀ TÊN</th>
                      <th className="px-3 py-2.5">UID / PROFILE LINK</th>
                      <th className="px-3 py-2.5 text-right">THỜI GIAN</th>
                      <th className="px-3 py-2.5 text-right">THAO TÁC</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#F1F5F9]">
                    {pagedFollowers.length === 0 ? (
                      <tr>
                        <td colSpan={6} className="px-3 py-10 text-center text-[#94A3B8]">
                          {isAllPages ? "Phiên này chưa thu thập được UID nào." : "Không có UID nào được thu thập cho page này."}
                        </td>
                      </tr>
                    ) : (
                      pagedFollowers.map((u, idx) => {
                        const stt = (tablePage - 1) * pageSize + idx + 1;
                        const checked = selectedRowIds.includes(u.id);
                        return (
                          <tr key={u.id} className="hover:bg-[#F8FAFC]">
                            <td className="px-3 py-3">
                              <Checkbox
                                checked={checked}
                                onCheckedChange={(c) =>
                                  setSelectedRowIds((prev) =>
                                    c ? [...prev, u.id] : prev.filter((id) => id !== u.id),
                                  )
                                }
                              />
                            </td>
                            <td className="px-2 py-3 font-mono text-[#64748B]">{padStt(stt)}</td>
                            <td className="px-3 py-3">
                              <div className="flex items-center gap-2.5">
                                <Avatar className="size-7">
                                  <AvatarImage src={u.avatar_url} />
                                  <AvatarFallback
                                    className={AVATAR_COLORS[idx % AVATAR_COLORS.length]}
                                  >
                                    {initialsOf(u.name)}
                                  </AvatarFallback>
                                </Avatar>
                                <div className="min-w-0">
                                  <span className="block font-semibold text-[#0F172A]">{u.name}</span>
                                  {isAllPages && u.page_name ? (
                                    <span className="block max-w-[260px] truncate text-[10px] text-[#94A3B8]" title={u.page_name}>
                                      Page: {u.page_name}
                                    </span>
                                  ) : null}
                                </div>
                              </div>
                            </td>
                            <td className="px-3 py-3">
                              <a
                                href={u.profile_url || `https://www.facebook.com/${u.uid}`}
                                target="_blank"
                                rel="noreferrer"
                                className="inline-flex items-center gap-1 font-mono font-medium text-[#2563EB] hover:underline"
                              >
                                {u.uid}
                                <ExternalLink className="size-3" />
                              </a>
                            </td>
                            <td className="px-3 py-3 text-right font-mono text-[#64748B]">
                              {u.time ? String(u.time).replace("T", " ").slice(0, 19) : "—"}
                            </td>
                            <td className="px-3 py-3 text-right">
                              <div className="inline-flex items-center justify-end gap-1.5">
                                <a
                                  href={u.profile_url || `https://www.facebook.com/${u.uid}`}
                                  target="_blank"
                                  rel="noreferrer"
                                  title="Xem trang cá nhân"
                                  className="rounded p-1 text-[#94A3B8] hover:bg-slate-100 hover:text-[#2563EB]"
                                >
                                  <Eye className="size-3.5" />
                                </a>
                                <button
                                  type="button"
                                  title="Xóa UID"
                                  onClick={() => guardDelete(() => deleteFollowerRows([u.id]))}
                                  disabled={isDeleting}
                                  className="rounded p-1 text-[#94A3B8] hover:bg-red-50 hover:text-[#DC2626] disabled:cursor-not-allowed disabled:opacity-40"
                                >
                                  <Trash2 className="size-3.5" />
                                </button>
                              </div>
                            </td>
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                </table>
              </div>

              <div className="mt-4 flex shrink-0 flex-wrap items-center justify-between gap-2 border-t border-[#F1F5F9] pt-3 text-xs">
                <div className="flex flex-wrap items-center gap-3">
                <label className="flex items-center gap-1.5 text-[#64748B]">
                  Hàng mỗi trang:
                  <select
                    value={pageSize}
                    onChange={(e) => {
                      setPageSize(Number(e.target.value) || PAGE_SIZE_OPTIONS[0]);
                      setTablePage(1);
                    }}
                    className="h-7 rounded-md border border-[#E2E8F0] bg-white px-2 text-xs font-semibold text-[#0F172A] outline-none focus:border-[#2563EB]"
                  >
                    {PAGE_SIZE_OPTIONS.map((n) => (
                      <option key={n} value={n}>
                        {n}
                      </option>
                    ))}
                  </select>
                </label>
                <span className="text-[#64748B]">
                  Hiển thị{" "}
                  <strong className="text-[#0F172A]">
                    {activeFollowers.length === 0
                      ? "0"
                      : `${(tablePage - 1) * pageSize + 1} - ${Math.min(
                          tablePage * pageSize,
                          activeFollowers.length,
                        )}`}
                  </strong>{" "}
                  của <strong className="text-[#0F172A]">{fmtNum(activeFollowers.length)}</strong> UID
                </span>
                </div>
                <Pager page={tablePage} totalPages={totalPages} onChange={setTablePage} />
              </div>
            </div>
          </div>
        </div>
      ) : null}

      {(runPhase !== "idle" || logs.length > 0) && (
        <LiveLogConsole task="Quét Followers" logs={logs} phase={runPhase} />
      )}

      <SelectAccountsModal
        open={showAccountModal}
        onClose={() => setShowAccountModal(false)}
        accounts={accounts}
        loading={accountsLoading}
        selectedUids={selectedUids}
        onConfirm={(uids) => {
          setSelectedUids(uids);
          saveSelectedAccountUids("followers", uids);
          setShowAccountModal(false);
        }}
      />

      <ExportFileModal
        open={exportOpen}
        onClose={() => setExportOpen(false)}
        title="Xuất danh sách followers"
        scopes={exportScopes}
        defaultScope={selectedRowIds.length ? "selected" : "page"}
        toTable={followerTable}
        lineOf={(u) => u.uid}
        baseName="followers"
        sheetName="Followers"
        noun="UID"
      />

      <SavePageListModal
        kind="follower"
        isOpen={saveListIds !== null}
        onClose={() => setSaveListIds(null)}
        pageKeys={saveListIds || []}
        itemNames={Object.fromEntries(activeFollowers.map((u) => [Number(u.id), u.name]))}
        onSaved={() => setSelectedRowIds([])}
      />

      <SelectPagesModal
        open={showPageModal}
        onClose={() => setShowPageModal(false)}
        selectedPages={selectedPages}
        manageCategories={false}
        onConfirm={(pages) => {
          setSelectedPages(pages.map((p, i) => mapKhoToPage(p, i)));
          setShowPageModal(false);
        }}
      />
    </div>
  );
}
