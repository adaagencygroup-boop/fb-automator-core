"use client";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Loader2, RotateCcw } from "lucide-react";
import { toast } from "@/lib/toast";
import { useUnsavedChanges } from "@/components/UnsavedChangesContext";
import AccountSelectModal, { isScanReady } from "../components/AccountSelectModal";
import SaveSharedGroupModal from "../components/SaveSharedGroupModal";
import {
  IconPause,
  IconPlay,
  IconStop,
} from "../components/icons";
import {
  clearKeywordCheck,
  controlScanJob,
  createScanCategory,
  getActiveKeywordCapacity,
  getActiveGroupScan,
  getCheckStatus,
  getKeywordCapacityStatus,
  getScanAccounts,
  lookupScannedGroups,
  startGroupScan,
  startKeywordCapacity,
  stopKeywordCapacity,
} from "../service";
import AccountMethodCard from "./_components/AccountMethodCard";
import ScanTargetConfigCard from "./_components/ScanTargetConfigCard";
import ScanResultSection from "./_components/ScanResultSection";
import LiveLogConsole from "./_components/LiveLogConsole";
import { downloadTable, groupExportTable } from "../utils/exportTable";
import ModulePageHeader from "../components/ModulePageHeader";
import ResumeSessionBanner from "../components/ResumeSessionBanner";
import { normalizeDelayRange } from "../components/DelayRangeInput";
import { toInt } from "../utils/intInput";
import { parseGroupLinkRows, splitTextRows } from "../utils/groupLinks";
import { getSessionUserId } from "@/services/sessionIdentity.mjs";
import { loadInputDraft, saveInputDraft } from "./inputDraft.mjs";
import {
  applyScanProgress,
  capacityCell,
  isKeywordChecked,
  keywordKey,
  markScanStarted,
  mergeCapacityStats,
  restoreAfterStartFailed,
} from "../utils/keywordStats";
const KEYWORD_STATS_SEED = {};
function normalizeAccount(raw) {
  const status = String(raw.status || "").toLowerCase();
  let login = String(raw.login_status || "").toLowerCase();
  if (login === "success") login = "logged_in";
  if (!login && String(raw.login_status || "").toUpperCase() === "LOGGED_IN") login = "logged_in";
  return {
    ...raw,
    uid: String(raw.uid || ""),
    profile_name: raw.profile_name || raw.name || "",
    email: raw.email || raw.mail || "",
    status: status === "live" || status === "die" ? status : status || "unknown",
    login_status: login || "not_logged_in",
  };
}
function parseKeywords(text) {
  const out = [];
  const seen = new Set();
  String(text || "")
    .split(/[,;\n]+/)
    .map((part) => part.trim().replace(/\s+/g, " "))
    .filter(Boolean)
    .forEach((word) => {
      const key = keywordKey(word);
      if (!key || seen.has(key)) return;
      seen.add(key);
      out.push(word);
    });
  return out.slice(0, 30);
}
function mergeKeywords(current, next) {
  const map = new Map();
  [...(current || []), ...(next || [])].forEach((word) => {
    const w = String(word || "").trim().replace(/\s+/g, " ");
    const key = keywordKey(w);
    if (!key || map.has(key)) return;
    map.set(key, w);
  });
  return [...map.values()].slice(0, 30);
}
function markKnownLinks(rows, known) {
  return (rows || []).map((r) => {
    if (!["valid", "scanned", "private"].includes(r.status) || !r.url) return r;
    const info = known?.[r.url];
    if (!info) return { ...r, status: "valid", known: null };
    return { ...r, status: info.privacy === "private" ? "private" : "scanned", known: info };
  });
}
function knownSummary(rows) {
  const count = (st) => rows.filter((r) => r.status === st).length;
  return { valid: count("valid"), scanned: count("scanned"), priv: count("private"), dup: count("duplicate"), invalid: count("invalid") };
}
function mapGroupRow(g) {
  const type = g?.type === "private" ? "private" : g?.type === "public" ? "public" : g?.type || "unknown";
  let members = g?.members || "";
  let membersCount = Number(g?.members_count) || 0;
  if ((!members || members === "—") && g?.members_count != null) {
    const n = Number(g.members_count);
    if (Number.isFinite(n)) {
      if (n >= 1_000_000) members = `${(n / 1_000_000).toFixed(1).replace(/\.0$/, "")}M`;
      else if (n >= 1_000) members = `${(n / 1_000).toFixed(1).replace(/\.0$/, "")}K`;
      else members = String(n);
    }
  } else if (!membersCount && members) {
    const str = String(members).trim().toUpperCase();
    if (str.endsWith("M")) {
      membersCount = parseFloat(str.replace("M", "").replace(",", ".")) * 1_000_000;
    } else if (str.endsWith("K")) {
      membersCount = parseFloat(str.replace("K", "").replace(",", ".")) * 1_000;
    } else {
      membersCount = parseInt(str.replace(/[^0-9]/g, ""), 10) || 0;
    }
  }
  let name = String(g?.name || "")
    .replace(/^[\(\[]\d+\+?[\)\]]\s*/, "")
    .replace(/^(Profile photo of|Ảnh đại diện của|Anh dai dien cua)\s*/i, "")
    .replace(/\s*\|\s*Facebook$/i, "")
    .replace(/^[\(\[]\d+\+?[\)\]]\s*/, "")
    .trim();
  return {
    id: g.id || g.href || g.url,
    keyword: g.keyword || "",
    name: name || g.name || "",
    type: type === "unknown" ? "public" : type,
    members: members || "—",
    membersCount,
    url: g.url || String(g.href || "").replace(/^https?:\/\/(www\.)?/, ""),
    href: g.href || "",
  };
}
export default function GroupScanInfoPage() {
  const [accounts, setAccounts] = useState([]);
  const [accountsLoading, setAccountsLoading] = useState(false);
  const [draft] = useState(() => loadInputDraft(getSessionUserId()) || {});
  const [selectedUids, setSelectedUids] = useState(() => draft.selectedUids || []);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [saveModalOpen, setSaveModalOpen] = useState(false);
  const { setUnsavedChanges } = useUnsavedChanges();
  const [hasSavedShared, setHasSavedShared] = useState(() => Boolean(draft.hasSavedShared));
  const [lastJobId, setLastJobId] = useState(() => draft.lastJobId || "");
  const [method, setMethod] = useState(draft.method || "keyword");
  const [keywordInput, setKeywordInput] = useState(draft.keywordInput || "");
  const [keywords, setKeywords] = useState(() => draft.keywords || []);
  const [quotas, setQuotas] = useState(() => draft.quotas || {});
  const [linkText, setLinkText] = useState(draft.linkText || "");
  const [parsedLinks, setParsedLinks] = useState([]);
  const [linkQuotas, setLinkQuotas] = useState(() => draft.linkQuotas || {});
  const [fileData, setFileData] = useState(() => draft.fileData ?? null);
  const [fileQuotas, setFileQuotas] = useState(() => draft.fileQuotas || {});
  const [fileFilter, setFileFilter] = useState(draft.fileFilter || "all");
  const [delayMin, setDelayMin] = useState(draft.delayMin ?? 5);
  const [delayMax, setDelayMax] = useState(draft.delayMax ?? 10);
  const [minMembers, setMinMembers] = useState(draft.minMembers ?? 1000);
  const [minMembersEnabled, setMinMembersEnabled] = useState(draft.minMembersEnabled ?? true);
  const [runState, setRunState] = useState("idle");
  const [checkJobId, setCheckJobId] = useState("");
  const [capacityJobId, setCapacityJobId] = useState("");
  const checkingKeywords = Boolean(capacityJobId);
  const running = runState === "running" || runState === "paused";
  const [pausing, setPausing] = useState(false);
  const [aborting, setAborting] = useState(false);
  const [resuming, setResuming] = useState(false);
  const [resultQuery, setResultQuery] = useState("");
  const [filterMembers, setFilterMembers] = useState("all");
  const [filterKeyword, setFilterKeyword] = useState("all");
  const [results, setResults] = useState([]);
  const [keywordStats, setKeywordStats] = useState(() => draft.keywordStats || { ...KEYWORD_STATS_SEED });
  const keywordsRef = useRef(keywords);
  keywordsRef.current = keywords;
  const mergeServerStats = useCallback(
    (current, entries, extraWords = []) => mergeCapacityStats(current, entries, [...keywordsRef.current, ...extraWords]),
    [],
  );
  const [selectedRows, setSelectedRows] = useState(() => new Set());
  const [logs, setLogs] = useState([
    {
      time: "—",
      thread: "System",
      text: "Module 10 sẵn sàng. Kiểm tra → điền bảng từ khóa. Bắt đầu thực thi → mở Chrome quét.",
      tone: "info",
    },
  ]);
  useEffect(() => {
    saveInputDraft(getSessionUserId(), {
      selectedUids,
      method,
      keywordInput,
      keywords,
      quotas,
      keywordStats,
      linkText,
      linkQuotas,
      fileData,
      fileQuotas,
      fileFilter,
      delayMin,
      delayMax,
      minMembers,
      minMembersEnabled,
      lastJobId,
      hasSavedShared,
    });
  }, [
    selectedUids, method, keywordInput, keywords, quotas, keywordStats, linkText, linkQuotas,
    fileData, fileQuotas, fileFilter, delayMin, delayMax, minMembers, minMembersEnabled, lastJobId, hasSavedShared,
  ]);
  useEffect(() => {
    if (checkJobId) setLastJobId(checkJobId);
  }, [checkJobId]);
  useEffect(() => {
    const hasUnsaved = method !== "keyword" && results.length > 0 && !hasSavedShared;
    if (hasUnsaved) {
      setUnsavedChanges(
        true,
        null,
        "Bạn có kết quả quét nhóm chưa bấm 'Lưu vào danh sách chung'. Rời khỏi màn hình bây giờ sẽ làm mất các kết quả này. Bạn có chắc chắn muốn rời đi?"
      );
    } else {
      setUnsavedChanges(false);
    }
    return () => {
      setUnsavedChanges(false);
    };
  }, [results, method, hasSavedShared, setUnsavedChanges]);
  const handleMethodChange = useCallback(
    (newMethod) => {
      if (newMethod === method) return;
      if (results.length > 0 && !hasSavedShared && method !== "keyword") {
        const confirmChange = window.confirm(
          "Bạn có kết quả quét nhóm chưa bấm 'Lưu vào danh sách chung'. Đổi sang phương thức quét khác sẽ làm mới phiên làm việc và xóa kết quả hiện tại. Bạn có chắc chắn muốn chuyển không?"
        );
        if (!confirmChange) return;
      }
      setMethod(newMethod);
      setResults([]);
      setLastJobId("");
      setSelectedRows(new Set());
      setHasSavedShared(false);
      setUnsavedChanges(false);
    },
    [method, results, hasSavedShared, setUnsavedChanges]
  );
  useEffect(() => {
    try {
      localStorage.removeItem("fb_scan_info_active_results");
      localStorage.removeItem("fb_scanned_groups_cache");
      localStorage.removeItem("fb_scanned_sessions_cache");
    } catch {}
  }, []);
  const pushLog = useCallback((text, tone = "info") => {
    const time = new Date().toLocaleTimeString("vi-VN", { hour12: false });
    setLogs((current) => [...current.slice(-120), { time, thread: "Thread-01", text, tone }]);
  }, []);
  const loadAccounts = useCallback(async ({ fresh = false } = {}) => {
    setAccountsLoading(true);
    try {
      const data = await getScanAccounts({ fresh });
      const rows = (Array.isArray(data) ? data : data?.accounts || []).map(normalizeAccount);
      setAccounts(rows);
      setSelectedUids((current) => {
        const ready = new Set(rows.filter(isScanReady).map((acc) => acc.uid));
        const kept = current.filter((uid) => ready.has(uid));
        if (kept.length) return kept;
        return rows.filter(isScanReady).slice(0, 5).map((acc) => acc.uid);
      });
      return true;
    } catch (error) {
      toast.error(error.message || "Không tải được tài khoản Module 2.");
      setAccounts([]);
      setSelectedUids([]);
      return false;
    } finally {
      setAccountsLoading(false);
    }
  }, []);
  useEffect(() => {
    loadAccounts();
  }, [loadAccounts]);
  useEffect(() => {
    setQuotas((current) => {
      const next = {};
      const keys = new Set(keywords.map(keywordKey));
      keywords.forEach((word) => {
        const k = keywordKey(word);
        const prev =
          current[word] ??
          Object.entries(current).find(([label]) => keywordKey(label) === k)?.[1];
        next[word] = prev != null ? prev : 30;
      });
      Object.keys(current).forEach((label) => {
        if (!keys.has(keywordKey(label)) && keywords.includes(label)) {
          next[label] = current[label];
        }
      });
      return next;
    });
    setKeywordStats((current) => {
      const next = {};
      keywords.forEach((word) => {
        const k = keywordKey(word);
        const prev =
          current[word] ||
          Object.entries(current).find(([label]) => keywordKey(label) === k)?.[1];
        next[word] = prev || { count: "—", status: "idle" };
      });
      return next;
    });
  }, [keywords]);
  const selectedAccounts = useMemo(
    () => accounts.filter((acc) => selectedUids.includes(acc.uid)),
    [accounts, selectedUids],
  );
  const commitKeywords = (raw, { quiet = false } = {}) => {
    const next = parseKeywords(raw);
    if (!next.length) {
      if (!quiet) toast.warning("Nhập ít nhất một từ khóa.");
      return [];
    }
    const existingKeys = new Set(keywords.map(keywordKey));
    const added = next.filter((word) => !existingKeys.has(keywordKey(word)));
    setKeywords((current) => mergeKeywords(current, next));
    setKeywordInput("");
    if (!quiet && added.length) {
      toast.success(
        added.length === 1 ? `Đã thêm từ khóa «${added[0]}».` : `Đã thêm ${added.length} từ khóa.`,
      );
    } else if (!quiet && next.length && !added.length) {
      toast.info("Từ khóa này đã có (không phân biệt hoa/thường).");
    }
    return next;
  };
  const addKeywords = () => {
    commitKeywords(keywordInput);
  };
  const removeKeyword = (word) => {
    setKeywords((current) => current.filter((item) => item !== word));
  };
  const handleClearAllLinks = () => {
    setLinkText("");
    setParsedLinks([]);
    toast.info("Đã xóa toàn bộ liên kết.");
  };
  const knownLinksRef = useRef({});
  const lookupKnownLinks = useCallback(async (urls) => {
    const list = [...new Set((urls || []).filter(Boolean))];
    if (!list.length) return knownLinksRef.current;
    const found = await lookupScannedGroups(list);
    const next = { ...knownLinksRef.current };
    list.forEach((u) => {
      next[u] = found[u] || null;
    });
    knownLinksRef.current = next;
    return next;
  }, []);
  const applyLinkText = useCallback((text) => {
    const { rows } = parseGroupLinkRows(splitTextRows(text));
    const list = markKnownLinks(
      rows
        .filter((r) => r.status !== "duplicate")
        .map((r, idx) => ({ id: `link-${idx + 1}`, stt: idx + 1, url: r.url, raw: r.raw, status: r.status })),
      knownLinksRef.current,
    );
    setParsedLinks(list);
    setLinkQuotas((current) => {
      const next = { ...current };
      list.forEach((item) => {
        if (item.status === "valid" && next[item.url] == null) next[item.url] = 30;
      });
      return next;
    });
    return { list, rows };
  }, []);
  useEffect(() => {
    let cancelled = false;
    const timer = setTimeout(async () => {
      const { list } = applyLinkText(linkText);
      const fresh = list.filter((r) => r.status === "valid" && !(r.url in knownLinksRef.current)).map((r) => r.url);
      if (!fresh.length) return;
      try {
        await lookupKnownLinks(fresh);
        if (!cancelled) applyLinkText(linkText);
      } catch {
      }
    }, 400);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [linkText, applyLinkText, lookupKnownLinks]);
  useEffect(() => {
    const fresh = (fileData?.rows || [])
      .filter((r) => r.status === "valid" && r.url && !(r.url in knownLinksRef.current))
      .map((r) => r.url);
    if (!fresh.length) return undefined;
    let cancelled = false;
    lookupKnownLinks(fresh)
      .then((known) => {
        if (cancelled) return;
        setFileData((cur) => {
          if (!cur?.rows) return cur;
          const rows = markKnownLinks(cur.rows, known);
          const sum = knownSummary(rows);
          return { ...cur, rows, validCount: sum.valid, scannedCount: sum.scanned + sum.priv };
        });
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [fileData, lookupKnownLinks]);
  const [checkingLinks, setCheckingLinks] = useState(false);
  const [checkedLinkUrls, setCheckedLinkUrls] = useState(() => new Set());
  const handleCheckAndDeduplicateLinks = async () => {
    const first = applyLinkText(linkText);
    if (!first.rows.length) {
      toast.warning("Vui lòng nhập ít nhất 1 liên kết nhóm Facebook.");
      return;
    }
    const urls = first.list.filter((r) => r.url && r.status !== "invalid").map((r) => r.url);
    if (!urls.length) {
      toast.error("Không tìm thấy link nhóm Facebook nào trong nội dung đã nhập.");
      return;
    }
    setCheckingLinks(true);
    try {
      await lookupKnownLinks(urls);
    } catch (err) {
      toast.error(err?.message || "Không kiểm tra được link đã quét — thử lại sau.");
      return;
    } finally {
      setCheckingLinks(false);
    }
    setCheckedLinkUrls((cur) => new Set([...cur, ...urls]));
    const { list, rows } = applyLinkText(linkText);
    const sum = knownSummary(list);
    const dupCount = rows.length - list.length;
    const parts = [
      dupCount ? `bỏ ${dupCount} link trùng` : null,
      sum.scanned ? `bỏ ${sum.scanned} link đã quét trước đó` : null,
      sum.priv ? `bỏ ${sum.priv} nhóm riêng tư` : null,
      sum.invalid ? `${sum.invalid} dòng không phải link nhóm` : null,
    ].filter(Boolean);
    const msg = `Còn ${sum.valid} link nhóm mới sẽ quét${parts.length ? ` (${parts.join(", ")})` : ""}.`;
    if (sum.valid) toast.success(msg);
    else toast.warning(`Không còn link nhóm mới nào để quét${parts.length ? ` — ${parts.join(", ")}` : ""}.`);
  };
  const handleRemoveLink = (id) => {
    setParsedLinks((curr) => {
      const next = curr.filter((l) => l.id !== id).map((l, idx) => ({ ...l, stt: idx + 1 }));
      setLinkText(next.map((l) => l.url).join("\n"));
      return next;
    });
  };
  const handleFileUpload = async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;
    try {
      const name = file.name;
      const ext = name.split(".").pop()?.toLowerCase();
      let rawRows = [];
      if (ext === "xlsx" || ext === "xls") {
        const XLSX = await import("xlsx");
        const data = await file.arrayBuffer();
        const workbook = XLSX.read(data, { type: "array" });
        const sheet = workbook.Sheets[workbook.SheetNames[0]];
        rawRows = XLSX.utils.sheet_to_json(sheet, { header: 1, raw: true, defval: "" })
          .map((row) => row.map((cell) => (typeof cell === "number" ? String(Math.round(cell)) : cell)));
      } else {
        rawRows = splitTextRows(await file.text());
      }
      const { rows: parsed, truncated } = parseGroupLinkRows(rawRows, { maxLinks: 1000 });
      if (truncated) {
        toast.warning("Tệp có hơn 1.000 link nhóm — chỉ lấy 1.000 link đầu tiên.");
      }
      let rows = parsed.map((r, idx) => ({ ...r, id: `f-${idx + 1}` }));
      try {
        const known = await lookupKnownLinks(rows.filter((r) => r.status === "valid").map((r) => r.url));
        rows = markKnownLinks(rows, known);
      } catch (err) {
        console.warn("[Group Scan] lookup scanned links:", err);
      }
      const scannedCount = rows.filter((r) => r.status === "scanned" || r.status === "private").length;
      const validCount = rows.filter((r) => r.status === "valid").length;
      const dupCount = rows.filter((r) => r.status === "duplicate").length;
      const invalidCount = rows.filter((r) => r.status === "invalid").length;
      const sizeStr = (file.size / 1024).toFixed(1) + " KB";
      setFileData({
        name,
        size: sizeStr,
        totalCount: rows.length,
        validCount,
        dupCount,
        scannedCount,
        invalidCount,
        rows,
      });
      setFileQuotas((current) => {
        const next = { ...current };
        rows.forEach((item) => {
          const targetKey = item.url || item.raw;
          if (item.status === "valid" && next[targetKey] == null) next[targetKey] = 30;
        });
        return next;
      });
      if (validCount === 0 && scannedCount > 0) {
        toast.warning(`Tất cả link nhóm trong tệp «${name}» đều đã quét trước đó — không còn link mới để quét.`);
      } else if (validCount === 0) {
        toast.error(`Tệp «${name}» không chứa liên kết nhóm Facebook nào (${invalidCount} dòng sai định dạng). Vui lòng kiểm tra lại!`);
      } else {
        toast.success(
          `Đã nhận diện tệp ${name}: ${validCount} link nhóm mới${scannedCount > 0 ? `, bỏ ${scannedCount} link đã quét trước đó` : ""}${dupCount > 0 ? `, ${dupCount} trùng lặp` : ""}${invalidCount > 0 ? `, ${invalidCount} không phải link nhóm (loại trừ)` : ""}.`
        );
      }
    } catch (err) {
      console.error(err);
      toast.error("Lỗi đọc tệp: " + (err.message || "Định dạng không hỗ trợ"));
    } finally {
      event.target.value = "";
    }
  };
  const displayedFileRows = useMemo(() => {
    if (!fileData?.rows) return [];
    if (fileFilter === "valid") return fileData.rows.filter((r) => r.status === "valid");
    if (fileFilter === "duplicate") return fileData.rows.filter((r) => ["duplicate", "scanned", "private"].includes(r.status));
    if (fileFilter === "invalid") return fileData.rows.filter((r) => r.status === "invalid");
    return fileData.rows;
  }, [fileData, fileFilter]);
  const validFileRows = useMemo(
    () => (fileData?.rows || []).filter((r) => r.status === "valid"),
    [fileData],
  );
  const runKeywordCheck = async (recheckWords = null) => {
    if (capacityJobId) {
      toast.info("Đang kiểm tra từ khóa — chờ xong hoặc bấm Dừng kiểm tra.");
      return;
    }
    const force = Array.isArray(recheckWords) && recheckWords.length > 0;
    let wordList;
    if (force) {
      wordList = recheckWords;
    } else {
      const committed = keywordInput.trim() ? commitKeywords(keywordInput, { quiet: true }) : [];
      wordList = mergeKeywords(keywords, committed);
    }
    if (!wordList.length) {
      toast.warning("Nhập / thêm ít nhất một từ khóa rồi bấm Kiểm tra.");
      return;
    }
    try {
      const res = await startKeywordCapacity({
        uids: selectedUids,
        keywords: wordList,
        publicOnly: true,
        minMembers: minMembersEnabled ? Math.max(0, Number(minMembers) || 0) : null,
        force,
      });
      const cached = res?.cached || {};
      const pending = Array.isArray(res?.keywords) ? res.keywords : [];
      setKeywordStats((current) =>
        mergeServerStats(
          current,
          [
            ...Object.entries(cached).map(([word, row]) => [word, capacityCell(row)]),
            ...pending.map((word) => [word, { count: "…", detail: "", status: "idle" }]),
          ],
          wordList,
        ),
      );
      const cachedCount = Object.keys(cached).length;
      if (cachedCount) {
        pushLog(`Lấy kết quả đã lưu của ${cachedCount} từ khóa (không cần quét lại).`, "success");
      }
      if (res?.job_id) {
        setCapacityJobId(res.job_id);
        pushLog(`Kiểm tra ${pending.length} từ khóa mới: cuộn hết kết quả Facebook để đếm số nhóm quét được tối đa…`, "info");
        toast.info("Đang mở Chrome kiểm tra từ khóa — có thể mất vài phút mỗi từ khóa.");
      } else {
        toast.success("Đã điền kết quả Kiểm tra đã lưu. Bấm \"Kiểm tra lại\" ở từ khóa nếu muốn quét mới.");
      }
    } catch (error) {
      if (/tài khoản/i.test(error?.message || "")) setPickerOpen(true);
      toast.error(error.message || "Không bắt đầu kiểm tra được.");
      pushLog(error.message || "Kiểm tra từ khóa thất bại.", "error");
    }
  };
  const stopKeywordCheck = async () => {
    if (!capacityJobId) return;
    try {
      await stopKeywordCapacity(capacityJobId);
      toast.info("Đang dừng kiểm tra…");
    } catch (error) {
      toast.error(error.message || "Không dừng được phiên kiểm tra.");
    }
  };
  useEffect(() => {
    let cancelled = false;
    getActiveGroupScan()
      .then(async (res) => {
        if (cancelled) return;
        if (res?.job_id) {
          setCheckJobId(res.job_id);
          setRunState("running");
          return;
        }
        const jobId = draft.lastJobId;
        if (!jobId) return;
        try {
          const status = await getCheckStatus({ jobId });
          if (cancelled || !status) return;
          const groups = Array.isArray(status.groups) ? status.groups : [];
          if (groups.length) setResults(groups.map(mapGroupRow));
          const remoteLogs = Array.isArray(status.logs) ? status.logs : [];
          if (remoteLogs.length) setLogs((current) => [...current, ...remoteLogs].slice(-150));
        } catch (err) {
          if (err?.status === 404 && !cancelled) setLastJobId("");
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);
  useEffect(() => {
    let cancelled = false;
    getActiveKeywordCapacity()
      .then((res) => {
        if (cancelled) return;
        if (res?.job_id) {
          setCapacityJobId(res.job_id);
          return;
        }
        setKeywordStats((current) => {
          let changed = false;
          const next = { ...current };
          Object.entries(current).forEach(([word, row]) => {
            if (row?.status === "running" || row?.count === "…") {
              changed = true;
              next[word] = { count: "—", status: "idle", detail: "Bấm Kiểm tra để xem kết quả mới nhất." };
            }
          });
          return changed ? next : current;
        });
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);
  useEffect(() => {
    if (!capacityJobId) return undefined;
    let stopped = false;
    let lastLogCount = 0;
    let notFound = 0;
    const tick = async () => {
      try {
        const res = await getKeywordCapacityStatus(capacityJobId);
        const job = res?.job;
        if (stopped || !job) return;
        notFound = 0;
        const remoteLogs = Array.isArray(job.logs) ? job.logs : [];
        if (remoteLogs.length > lastLogCount) {
          const fresh = remoteLogs.slice(lastLogCount);
          lastLogCount = remoteLogs.length;
          setLogs((current) => [...current, ...fresh].slice(-150));
        }
        const stats = job.keyword_stats || {};
        setKeywordStats((current) =>
          mergeServerStats(current, Object.entries(stats).map(([word, row]) => [word, capacityCell(row)])),
        );
        if (["done", "aborted", "error"].includes(job.status)) {
          stopped = true;
          setCapacityJobId("");
          if (job.status === "done") toast.success("Đã kiểm tra xong số nhóm quét được của các từ khóa.");
          else if (job.status === "aborted") toast.warning("Đã dừng kiểm tra từ khóa.");
          else toast.error(job.error || "Kiểm tra từ khóa gặp lỗi.");
        }
      } catch (err) {
        if (err?.status === 404 && ++notFound >= 5) {
          stopped = true;
          setCapacityJobId("");
          setKeywordStats((current) => {
            const next = { ...current };
            Object.entries(next).forEach(([word, row]) => {
              if (row?.status === "running" || row?.status === "idle") {
                next[word] = {
                  ...row,
                  status: "stopped",
                  detail: [row.detail, "bị gián đoạn — chưa xem hết, bấm Kiểm tra lại"].filter(Boolean).join(" · "),
                  note: "Bị gián đoạn — chưa xem hết, bấm Kiểm tra lại",
                };
              }
            });
            return next;
          });
          toast.warning("Phiên kiểm tra bị gián đoạn (Engine vừa khởi động lại). Bấm Kiểm tra lại cho từ khóa đó.");
          pushLog("Phiên kiểm tra bị gián đoạn — Engine vừa khởi động lại. Kết quả dở dang không được lưu.", "warn");
        }
      }
    };
    tick();
    const timer = setInterval(tick, 2000);
    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, [capacityJobId]);
  const buildScanBody = (wordList = [], targets = null) => {
    let payloadKeywords = [];
    if (method === "keyword") {
      payloadKeywords = wordList.map((word) => ({
        keyword: word,
        limit: Math.max(1, Math.min(200, toInt(quotas[word]) || 30)),
      }));
    } else if (method === "link") {
      const validLinks = targets || (parsedLinks || []).filter((l) => l.status === "valid");
      payloadKeywords = validLinks.map((l) => ({
        keyword: l.url,
        limit: Math.max(1, Math.min(200, toInt(linkQuotas[l.url]) || 30)),
      }));
    } else if (method === "file") {
      const validRows = targets || (fileData?.rows || []).filter((r) => r.status === "valid");
      payloadKeywords = validRows.map((r) => {
        const target = r.url || r.raw;
        return {
          keyword: target,
          limit: Math.max(1, Math.min(200, toInt(fileQuotas[target] ?? fileQuotas[r.raw]) || 30)),
        };
      });
    }
    const firstWord = payloadKeywords[0]?.keyword || "";
    return {
      uid: selectedUids[0],
      uids: selectedUids,
      keyword: firstWord,
      keywords: payloadKeywords,
      delay_min: normalizeDelayRange(delayMin, delayMax).min,
      delay_max: normalizeDelayRange(delayMin, delayMax).max,
      public_only: true,
      private_only: false,
      min_members: minMembersEnabled ? Math.max(0, toInt(minMembers)) : null,
      auto_join: false,
      force: true,
    };
  };
  useEffect(() => {
    if (!running || !checkJobId) return undefined;
    let stopped = false;
    let lastLogCount = 0;
    let finishedNotified = false;
    let notFound = 0;
    let timer;
    const tick = async () => {
      try {
        const status = await getCheckStatus({ jobId: checkJobId });
        if (stopped || !status) return;
        notFound = 0;
        const remoteLogs = Array.isArray(status.logs) ? status.logs : [];
        if (remoteLogs.length > lastLogCount) {
          const fresh = remoteLogs.slice(lastLogCount);
          lastLogCount = remoteLogs.length;
          setLogs((current) => [...current, ...fresh].slice(-150));
        }
        const groups = Array.isArray(status.groups) ? status.groups : [];
        if (groups.length) {
          const mapped = groups.map(mapGroupRow);
          setResults(mapped);
        }
        const remoteStats = status.keyword_stats && typeof status.keyword_stats === "object"
          ? status.keyword_stats
          : null;
        if (remoteStats) {
          setKeywordStats((current) => applyScanProgress(current, remoteStats, status.status));
        }
        if (status.status === "paused") {
          setRunState("paused");
          setPausing(false);
          setResuming(false);
          if (!finishedNotified) {
            finishedNotified = true;
            toast.info("Đã tạm dừng.");
          }
          return;
        }
        if (status.status === "running") {
          finishedNotified = false;
          setRunState("running");
          setResuming(false);
        }
        if (status.status === "done" || status.status === "error" || status.status === "aborted") {
          if (!finishedNotified) {
            finishedNotified = true;
            if (status.status === "done") {
              toast.success(`Đã quét ${groups.length} nhóm (${(status.keywords || []).length || 1} từ khóa).`);
            } else if (status.status === "aborted") {
              toast.warning(status.error || "Đã dừng khẩn cấp.");
            } else if (status.error) {
              toast.error(status.error);
            }
          }
          setRunState("idle");
          setPausing(false);
          setAborting(false);
          setResuming(false);
          if (timer) clearInterval(timer);
        }
      } catch (err) {
        if (err?.status === 404 && ++notFound >= 5 && !finishedNotified) {
          finishedNotified = true;
          stopped = true;
          clearInterval(timer);
          setRunState("idle");
          setPausing(false);
          setAborting(false);
          setResuming(false);
          setKeywordStats((current) => {
            const next = { ...current };
            Object.entries(next).forEach(([word, row]) => {
              if (row?.status === "running") next[word] = { ...row, status: "stopped" };
            });
            return next;
          });
          toast.warning("Phiên quét bị gián đoạn (Engine vừa khởi động lại). Nhóm đã quét được vẫn được lưu.");
          pushLog("Phiên quét bị gián đoạn — Engine vừa khởi động lại. Các nhóm đã quét trước đó vẫn nằm trong danh sách.", "warn");
        }
      }
    };
    tick();
    timer = setInterval(tick, 3000);
    return () => {
      stopped = true;
      clearInterval(timer);
    };
  }, [checkJobId, running]);
  const startRun = async () => {
    if (runState === "running") {
      toast.info("Đang quét — dùng Tạm dừng / Dừng khẩn cấp nếu cần.");
      return;
    }
    if (!selectedUids.length) {
      toast.warning("Chọn ít nhất 1 tài khoản đã đăng nhập từ Module 2.");
      setPickerOpen(true);
      return;
    }
    const committed = keywordInput.trim() ? commitKeywords(keywordInput, { quiet: true }) : [];
    const wordList = mergeKeywords(keywords, committed);
    if (method === "keyword" && !wordList.length) {
      toast.warning("Thêm ít nhất một từ khóa, bấm Kiểm tra rồi Bắt đầu thực thi.");
      return;
    }
    if (method === "keyword") {
      const notChecked = wordList.filter((word) => !isKeywordChecked(keywordStats[word]));
      if (notChecked.length) {
        toast.warning(
          `Bấm Kiểm tra trước để biết mỗi từ khóa quét được bao nhiêu nhóm — còn ${notChecked.length} từ khóa chưa kiểm tra: `
          + notChecked.slice(0, 3).map((w) => `«${w}»`).join(", ") + (notChecked.length > 3 ? "…" : "") + ".",
        );
        return;
      }
    }
    let targets = null;
    if (method === "link" || method === "file") {
      const source = method === "link" ? applyLinkText(linkText).list : fileData?.rows || [];
      let marked = source;
      try {
        const known = await lookupKnownLinks(
          source.filter((r) => ["valid", "scanned", "private"].includes(r.status)).map((r) => r.url),
        );
        marked = markKnownLinks(source, known);
      } catch (err) {
        console.warn("[Group Scan] lookup scanned links before start:", err);
        pushLog("⚠️ Không kiểm tra được link đã quét (mất kết nối Engine/DB) — dùng kết quả kiểm tra trước đó.", "warn");
      }
      if (method === "link") setParsedLinks(marked);
      else setFileData((cur) => (cur ? { ...cur, rows: marked, validCount: knownSummary(marked).valid } : cur));
      targets = marked.filter((r) => r.status === "valid");
      const skipped = marked.filter((r) => r.status === "scanned" || r.status === "private").length;
      if (!targets.length) {
        toast.warning(
          skipped
            ? `Tất cả ${skipped} link nhóm đã quét trước đó — không còn link mới để quét.`
            : method === "link"
              ? "Vui lòng nhập và kiểm tra ít nhất 1 liên kết nhóm Facebook hợp lệ."
              : "Tệp không chứa liên kết nhóm Facebook hợp lệ nào. Vui lòng kiểm tra lại tệp!",
        );
        return;
      }
      if (skipped) pushLog(`Bỏ qua ${skipped} link nhóm đã quét trước đó — chỉ quét ${targets.length} link mới.`, "info");
    }
    setResults([]);
    setSelectedRows(new Set());
    setHasSavedShared(false);
    setFilterKeyword("all");
    try {
      localStorage.removeItem("fb_scan_info_active_results");
    } catch {}
    const uid = selectedUids[0];
    const body = buildScanBody(wordList, targets);
    setCheckJobId("");
    setRunState("running");
    setPausing(false);
    setAborting(false);
    if (method === "keyword") {
      try {
        await Promise.all(
          wordList.map((word) =>
            createScanCategory(word, `Danh mục từ khóa: ${word}`).catch(() => null)
          )
        );
      } catch (err) {
        console.warn("[Group Scan] auto create categories on startRun:", err);
      }
      setKeywordStats((current) => markScanStarted(current, wordList, quotas));
      pushLog(
        `Bắt đầu thực thi: ${selectedUids.length} nick, ${wordList.length} từ khóa…`,
        "info",
      );
    } else if (method === "link") {
      pushLog(
        `Bắt đầu thực thi: ${selectedUids.length} nick, ${targets.length} link nhóm…`,
        "info",
      );
    } else {
      pushLog(
        `Bắt đầu thực thi: ${selectedUids.length} nick, ${targets.length} link nhóm từ tệp ${fileData?.name || ""}…`,
        "info",
      );
    }
    try {
      let res;
      try {
        res = await startGroupScan(body);
      } catch (firstError) {
        if (firstError?.status === 409 || /đang chạy/i.test(firstError?.message || "")) {
          pushLog("Job cũ còn khóa — đang gỡ rồi chạy lại…", "warn");
          await clearKeywordCheck(uid).catch(() => {});
          res = await startGroupScan(body);
        } else {
          throw firstError;
        }
      }
      setCheckJobId(res?.job_id || "");
      if (res?.scan_version !== 2) {
        toast.warning(
          "Engine chưa chạy bản scan-v2 (limit + nhiều từ khóa). Hãy restart Engine rồi quét lại.",
        );
        pushLog("⚠️ API không trả scan_version=2 — Engine có thể còn code cũ (hardcode 30 nhóm).", "warn");
      }
      const lim = res?.keyword_limits
        ? Object.entries(res.keyword_limits)
            .map(([k, v]) => `«${k}»×${v}`)
            .join(", ")
        : "";
      toast.success(res?.message || `Đang quét ${wordList.length} từ khóa.`);
      pushLog(
        (res?.message || `Đã bắt đầu quét nick ${uid}.`) + (lim ? ` Hạn mức: ${lim}` : ""),
        "success",
      );
    } catch (error) {
      toast.error(error.message || "Không bắt đầu được phiên quét.");
      pushLog(error.message || "Bắt đầu thực thi thất bại.", "error");
      setKeywordStats((current) => restoreAfterStartFailed(current, wordList));
      setRunState("idle");
    }
  };
  const pauseRun = async () => {
    if (!checkJobId || runState !== "running" || pausing) return;
    setPausing(true);
    try {
      const res = await controlScanJob({ jobId: checkJobId, action: "pause" });
      setRunState("paused");
      toast.info(res?.message || "Đã gửi lệnh tạm dừng.");
      pushLog(res?.message || "Đã gửi lệnh tạm dừng.", "warn");
    } catch (error) {
      toast.error(error.message || "Không tạm dừng được.");
    } finally {
      setPausing(false);
    }
  };
  const resumeRun = async () => {
    if (!checkJobId || runState !== "paused" || resuming) return;
    setResuming(true);
    try {
      const res = await controlScanJob({ jobId: checkJobId, action: "resume" });
      setRunState("running");
      toast.success(res?.message || "Đang tiếp tục quét…");
      pushLog(res?.message || "▶️ Đã gửi lệnh tiếp tục quét.", "info");
    } catch (error) {
      toast.error(error.message || "Không tiếp tục được phiên quét.");
    } finally {
      setResuming(false);
    }
  };
  const abortRun = async () => {
    if (!checkJobId || (runState !== "running" && runState !== "paused") || aborting) return;
    setAborting(true);
    try {
      const res = await controlScanJob({ jobId: checkJobId, action: "abort" });
      toast.warning(res?.message || "Đang dừng khẩn cấp…");
      pushLog(res?.message || "Đã gửi dừng khẩn cấp.", "warn");
    } catch (error) {
      toast.error(error.message || "Không dừng được.");
    } finally {
      setAborting(false);
    }
  };
  const uncheckedKeywords = useMemo(() => {
    if (method !== "keyword") return [];
    const typed = keywordInput.trim() ? parseKeywords(keywordInput) : [];
    return mergeKeywords(keywords, typed).filter((word) => !isKeywordChecked(keywordStats[word]));
  }, [method, keywords, keywordInput, keywordStats]);
  const needCheckFirst = runState === "idle" && uncheckedKeywords.length > 0;
  const needLinkCheck =
    runState === "idle" &&
    method === "link" &&
    parsedLinks.some((l) => l.url && l.status !== "invalid" && !checkedLinkUrls.has(l.url));
  const needFileCheck =
    runState === "idle" &&
    method === "file" &&
    (fileData?.rows || []).some((r) => r.status === "valid" && r.url && !(r.url in knownLinksRef.current));
  const showBackToConfig = runState === "idle" && !resuming && !aborting && results.length > 0;
  const backToConfig = () => {
    if (method !== "keyword" && !hasSavedShared) {
      const ok = window.confirm(
        "Bạn có kết quả quét nhóm chưa bấm 'Lưu vào danh sách chung'. Quay về cấu hình sẽ xóa kết quả đang xem. Bạn có chắc chắn không?",
      );
      if (!ok) return;
    }
    setResults([]);
    setSelectedRows(new Set());
    setResultQuery("");
    setFilterMembers("all");
    setFilterKeyword("all");
    setHasSavedShared(false);
    setLastJobId("");
    setCheckJobId("");
    setUnsavedChanges(false);
    setLogs([
      {
        time: "—",
        thread: "System",
        text: "Module 10 sẵn sàng. Kiểm tra → điền bảng từ khóa. Bắt đầu thực thi → mở Chrome quét.",
        tone: "info",
      },
    ]);
  };
  const handlePrimaryAction = async () => {
    if (runState === "paused" && checkJobId) {
      await resumeRun();
    } else {
      await startRun();
    }
  };
  const keywordOptions = useMemo(() => {
    const set = new Set();
    results.forEach((r) => {
      if (r.keyword && String(r.keyword).trim()) {
        set.add(String(r.keyword).trim());
      }
    });
    keywords.forEach((k) => {
      if (k && String(k).trim()) {
        set.add(String(k).trim());
      }
    });
    const list = Array.from(set);
    return [
      { value: "all", label: "Từ khóa: Tất cả" },
      ...list.map((kw) => ({ value: kw, label: kw })),
    ];
  }, [results, keywords]);
  useEffect(() => {
    if (filterKeyword !== "all" && !keywordOptions.some((opt) => opt.value === filterKeyword)) {
      setFilterKeyword("all");
    }
  }, [filterKeyword, keywordOptions]);
  const filteredResults = useMemo(() => {
    const q = resultQuery.trim().toLowerCase();
    return results.filter((row) => {
      if (filterMembers !== "all") {
        const count = row.membersCount || 0;
        if (filterMembers === "under50k" && count >= 50000) return false;
        if (filterMembers === "50k_200k" && (count < 50000 || count > 200000)) return false;
        if (filterMembers === "over200k" && count <= 200000) return false;
      }
      if (filterKeyword !== "all") {
        const kw = String(row.keyword || "").trim().toLowerCase();
        if (kw !== filterKeyword.trim().toLowerCase()) return false;
      }
      if (!q) return true;
      return `${row.name || ""} ${row.url || ""} ${row.keyword || ""}`.toLowerCase().includes(q);
    });
  }, [results, resultQuery, filterMembers, filterKeyword]);
  const exportFile = async (format = "xlsx") => {
    const rows = selectedRows.size
      ? filteredResults.filter((row) => selectedRows.has(row.id))
      : filteredResults;
    if (!rows.length) {
      toast.warning("Chưa có nhóm để xuất. Quét hoặc chọn dòng trước.");
      return;
    }
    try {
      const table = groupExportTable(rows);
      const fileName = await downloadTable({ format, baseName: "Ket_qua_quet_nhom", sheetName: "Nhom", ...table });
      toast.success(`Đã xuất ${rows.length} nhóm ra file: ${fileName}`);
      pushLog(`Xuất file thành công: ${rows.length} nhóm → ${fileName}`, "success");
    } catch (error) {
      toast.error(error.message || "Xuất file thất bại.");
    }
  };
  const allVisibleSelected =
    filteredResults.length > 0 && filteredResults.every((row) => selectedRows.has(row.id));
  const toggleAllRows = (checked) => {
    setSelectedRows((current) => {
      const next = new Set(current);
      filteredResults.forEach((row) => {
        if (checked) next.add(row.id);
        else next.delete(row.id);
      });
      return next;
    });
  };
  return (
    <>
      <style>{`
        input[type="number"]::-webkit-inner-spin-button,
        input[type="number"]::-webkit-outer-spin-button {
          -webkit-appearance: none !important;
          margin: 0 !important;
        }
        input[type="number"] {
          -moz-appearance: textfield !important;
          appearance: textfield !important;
        }
      `}</style>
      <div className="-m-6 min-h-full space-y-5 bg-[#F4F7FC] p-6">
        <ModulePageHeader navId="scan.info" />
        <ResumeSessionBanner
          scanType="GROUP_INFO"
          hidden={running}
          onResumed={(res) => {
            if (!res?.job_id) return;
            setResults([]);
            setSelectedRows(new Set());
            setCheckJobId(res.job_id);
            setRunState("running");
            pushLog(`Chạy tiếp phiên bị gián đoạn: quét nốt ${res.remaining} từ khóa / link còn thiếu…`, "info");
          }}
        />
        <div className="grid items-stretch gap-5 xl:grid-cols-2">
          <AccountMethodCard
            onOpenAccountsModal={() => setPickerOpen(true)}
            selectedUidsCount={selectedAccounts.length}
            totalAccountsCount={accounts.length}
            method={method}
            onMethodChange={handleMethodChange}
            keywordInput={keywordInput}
            onKeywordInputChange={setKeywordInput}
            onAddKeywords={addKeywords}
            onRunKeywordCheck={() => runKeywordCheck()}
            onRecheckKeyword={(word) => runKeywordCheck([word])}
            checkingKeywords={checkingKeywords}
            onStopKeywordCheck={stopKeywordCheck}
            running={running}
            keywords={keywords}
            onRemoveKeyword={removeKeyword}
            onClearAllKeywords={() => setKeywords([])}
            keywordStats={keywordStats}
            linkText={linkText}
            onLinkTextChange={setLinkText}
            onClearAllLinks={handleClearAllLinks}
            onCheckAndDeduplicateLinks={handleCheckAndDeduplicateLinks}
            checkingLinks={checkingLinks}
            parsedLinks={parsedLinks}
            onRemoveLink={handleRemoveLink}
            fileData={fileData}
            onFileUpload={handleFileUpload}
            onClearFile={() => setFileData(null)}
            fileFilter={fileFilter}
            onFileFilterChange={setFileFilter}
            validFileRowsCount={validFileRows.length}
            duplicateFileRowsCount={(fileData?.rows || []).filter((r) => ["duplicate", "scanned", "private"].includes(r.status)).length}
            invalidFileRowsCount={(fileData?.rows || []).filter((r) => r.status === "invalid").length}
            displayedFileRows={displayedFileRows}
          />
          <ScanTargetConfigCard
            method={method}
            keywords={keywords}
            quotas={quotas}
            onQuotaChange={(word, val) =>
              setQuotas((current) => ({ ...current, [word]: val }))
            }
            parsedLinks={parsedLinks}
            linkQuotas={linkQuotas}
            onLinkQuotaChange={(url, val) =>
              setLinkQuotas((current) => ({ ...current, [url]: val }))
            }
            validFileRows={validFileRows}
            fileQuotas={fileQuotas}
            onFileQuotaChange={(raw, val) =>
              setFileQuotas((current) => ({ ...current, [raw]: val }))
            }
            fileData={fileData}
            delayMin={delayMin}
            onDelayMinChange={setDelayMin}
            delayMax={delayMax}
            onDelayMaxChange={setDelayMax}
            minMembersEnabled={minMembersEnabled}
            onMinMembersEnabledChange={(val) => {
              const on = Boolean(val);
              setMinMembersEnabled(on);
              toast.info(
                on
                  ? `Đã bật: chỉ quét nhóm > ${minMembers} thành viên.`
                  : "Đã tắt lọc số thành viên.",
              );
            }}
            minMembers={minMembers}
            onMinMembersChange={setMinMembers}
          />
        </div>
        <div className="space-y-3">
          {showBackToConfig ? (
          <button
            type="button"
            onClick={backToConfig}
            className="inline-flex h-11 w-full items-center justify-center gap-2 rounded-xl border border-[#2563EB] bg-white text-sm font-bold tracking-wide text-[#2563EB] hover:bg-blue-50"
          >
            <RotateCcw className="size-4" />
            QUAY VỀ CẤU HÌNH BAN ĐẦU
          </button>
          ) : (
          <button
            type="button"
            onClick={handlePrimaryAction}
            disabled={runState === "running" || pausing || aborting || resuming || checkingKeywords || needCheckFirst || needLinkCheck || needFileCheck || checkingLinks}
            title={
              checkingKeywords
                ? "Đang kiểm tra từ khóa — chờ xong hoặc dừng kiểm tra trước"
                : needCheckFirst
                ? "Bấm Kiểm tra trước để biết mỗi từ khóa quét được bao nhiêu nhóm"
                : needLinkCheck
                ? "Bấm Kiểm tra & Lọc trùng lặp trước khi bắt đầu quét"
                : needFileCheck
                ? "Chưa kiểm tra được link trong tệp — tải lại tệp"
                : undefined
            }
            className="inline-flex h-11 w-full items-center justify-center gap-2 rounded-xl bg-[#2563EB] text-sm font-bold tracking-wide text-white hover:bg-blue-600 disabled:opacity-60"
          >
            {runState === "running" || resuming ? (
              <Loader2 className="size-4 animate-spin" />
            ) : (
              <IconPlay color="#fff" />
            )}
            {runState === "running"
              ? "ĐANG QUÉT…"
              : resuming
              ? "ĐANG TIẾP TỤC…"
              : runState === "paused"
              ? "TIẾP TỤC QUÉT"
              : "BẮT ĐẦU THỰC THI"}
          </button>
          )}
          {!showBackToConfig && needCheckFirst && !checkingKeywords && (
            <p className="text-center text-xs text-amber-700">
              Bấm <b>Kiểm tra</b> trước để biết mỗi từ khóa quét được bao nhiêu nhóm — còn {uncheckedKeywords.length} từ khóa
              chưa kiểm tra: {uncheckedKeywords.slice(0, 3).map((w) => `«${w}»`).join(", ")}
              {uncheckedKeywords.length > 3 ? "…" : ""}.
            </p>
          )}
          {!showBackToConfig && needLinkCheck && !checkingLinks && (
            <p className="text-center text-xs text-amber-700">
              Bấm <b>Kiểm tra &amp; Lọc trùng lặp</b> trước để bỏ link trùng và link đã quét, rồi mới bắt đầu thực thi.
            </p>
          )}
          {!showBackToConfig && needFileCheck && (
            <p className="text-center text-xs text-amber-700">
              Chưa kiểm tra được link đã quét trong tệp (mất kết nối Engine) — hãy <b>tải lại tệp</b> để kiểm tra &amp; lọc trùng rồi mới bắt đầu thực thi.
            </p>
          )}
          {(running || pausing || aborting || resuming) && (
          <div className="grid gap-3 sm:grid-cols-2">
            <button
              type="button"
              disabled={runState !== "running" || pausing || aborting}
              onClick={pauseRun}
              className="inline-flex h-11 items-center justify-center gap-2 rounded-xl border border-[#be123c] bg-[#f8f9ff] text-[#881337] hover:bg-rose-50/60 text-sm font-bold tracking-wide shadow-2xs transition-colors disabled:opacity-40"
            >
              {pausing ? <Loader2 className="size-4 animate-spin text-[#881337]" /> : <IconPause color="#881337" />}
              {pausing ? "ĐANG TẠM DỪNG…" : "TẠM DỪNG"}
            </button>
            <button
              type="button"
              disabled={(runState !== "running" && runState !== "paused") || aborting || pausing}
              onClick={abortRun}
              className="inline-flex h-11 items-center justify-center gap-2 rounded-xl bg-[#fcdcdc] text-[#881337] hover:bg-rose-200 text-sm font-bold tracking-wide shadow-2xs transition-colors disabled:opacity-40"
            >
              {aborting ? <Loader2 className="size-4 animate-spin text-[#881337]" /> : <IconStop color="#881337" />}
              {aborting ? "ĐANG DỪNG KHẨN CẤP…" : "DỪNG KHẨN CẤP"}
            </button>
          </div>
          )}
        </div>
        <ScanResultSection
          results={results}
          filteredResults={filteredResults}
          onExportExcel={() => exportFile("xlsx")}
          onExportFile={exportFile}
          method={method}
          onOpenSaveModal={() => {
            const toSave =
              selectedRows.size > 0
                ? results.filter((r) => selectedRows.has(r.id))
                : results;
            if (!toSave || toSave.length === 0) {
              toast.warning(
                "Chưa có nhóm nào trong kết quả quét để lưu. Hãy quét trước!"
              );
              return;
            }
            setSaveModalOpen(true);
          }}
          selectedRows={selectedRows}
          resultQuery={resultQuery}
          onResultQueryChange={setResultQuery}
          filterMembers={filterMembers}
          onFilterMembersChange={setFilterMembers}
          filterKeyword={filterKeyword}
          onFilterKeywordChange={setFilterKeyword}
          keywordOptions={keywordOptions}
          allVisibleSelected={allVisibleSelected}
          onToggleAllRows={toggleAllRows}
          onSelectRows={setSelectedRows}
          onToggleRow={(id, checked) => {
            setSelectedRows((current) => {
              const next = new Set(current);
              if (checked) next.add(id);
              else next.delete(id);
              return next;
            });
          }}
        />
        <LiveLogConsole
          runState={runState}
          logs={logs}
        />
        <AccountSelectModal
          open={pickerOpen}
          onOpenChange={setPickerOpen}
          accounts={accounts}
          loading={accountsLoading}
          selectedUids={selectedUids}
          onRefresh={loadAccounts}
          onConfirm={(uids) => {
            setSelectedUids(uids);
            toast.success(`Đã chọn ${uids.length} tài khoản để quét nhóm.`);
          }}
        />
        <SaveSharedGroupModal
          isOpen={saveModalOpen}
          onClose={() => setSaveModalOpen(false)}
          groups={
            selectedRows.size > 0
              ? results.filter((r) => selectedRows.has(r.id))
              : results
          }
          onSaved={(catName) => {
            setHasSavedShared(true);
            setUnsavedChanges(false);
            pushLog(`Đã lưu các nhóm vào danh mục «${catName}»`, "success");
          }}
        />
      </div>
    </>
  );
}