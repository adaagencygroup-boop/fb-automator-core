"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import {
  AlertCircle,
  ExternalLink,
  Globe,
  Info,
  KeyRound,
  Layers,
  Loader2,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  UserPlus,
} from "lucide-react";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { toast } from "@/lib/toast";
import { getSessionUserId } from "@/services/sessionIdentity.mjs";
import { useSession } from "@/components/SessionContext";
import {
  cachedTokenStatuses,
  readTokenCache,
  tokenCacheKey,
  tokenStorage,
} from "@/modules/module_05_page_manager/tokenStatusCache.mjs";
import useSyncAccounts from "@/modules/module_05_page_manager/useSyncAccounts";
import useWebFacebookConnection from "@/modules/module_05_page_manager/useWebFacebookConnection";
import { WebConnectionButton } from "@/modules/module_05_page_manager/WebFacebookConnection";
import {
  oauthByProfile,
  verifyTokens,
} from "@/modules/module_05_page_manager/service";
import { syncChatPagesByAccount } from "../service";

const AVATAR_COLORS = ["#1877F2", "#0084FF", "#087A62", "#4F46E5", "#0284C7"];

function avatarColor(seed) {
  let hash = 0;
  for (const ch of String(seed || "")) hash = (hash * 31 + ch.charCodeAt(0)) >>> 0;
  return AVATAR_COLORS[hash % AVATAR_COLORS.length];
}

function AccountAvatar({ src, name, uid }) {
  const [failed, setFailed] = useState(false);
  const initial = String(name || uid || "?").trim().charAt(0).toUpperCase() || "?";
  if (src && !failed) {
    return (
      <img
        src={src}
        alt=""
        referrerPolicy="no-referrer"
        onError={() => setFailed(true)}
        className="size-[26px] shrink-0 rounded-full object-cover border border-slate-200"
      />
    );
  }
  return (
    <span
      style={{ backgroundColor: avatarColor(name || uid) }}
      className="size-[26px] shrink-0 rounded-full flex items-center justify-center text-[11px] font-bold text-white"
    >
      {initial}
    </span>
  );
}

export default function AccountTokenModal({ open, onOpenChange, onSynced }) {
  const router = useRouter();
  const { user: sessionUser } = useSession();
  const sessionUserId = sessionUser?.id ?? getSessionUserId();

  const {
    accounts: accountList,
    loading: loadingAccounts,
    loaded: accountsLoaded,
    error: accountsError,
    load: loadAccounts,
  } = useSyncAccounts();

  const [accQuery, setAccQuery] = useState("");
  const [accStatusFilter, setAccStatusFilter] = useState("all");
  const [accLoginFilter, setAccLoginFilter] = useState("all");
  const [tokenStatusMap, setTokenStatusMap] = useState({});
  const [verifyingTokens, setVerifyingTokens] = useState(false);
  const [accountJobs, setAccountJobs] = useState({});

  const activeAccounts = useRef(new Set());
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const ownerKey = useMemo(() => String(sessionUserId || "default"), [sessionUserId]);
  const cacheKey = useMemo(() => tokenCacheKey(ownerKey), [ownerKey]);

  const rememberLive = useCallback(
    (uid) => {
      if (!uid) return;
      setTokenStatusMap((prev) => ({ ...prev, [uid]: "LIVE" }));
      try {
        const storage = tokenStorage();
        if (!storage) return;
        const cached = readTokenCache(storage, ownerKey);
        cached[uid] = { status: "LIVE", timestamp: Date.now() };
        storage.setItem(cacheKey, JSON.stringify(cached));
      } catch {
        /* ignore */
      }
    },
    [ownerKey, cacheKey],
  );

  const handleVerifyTokens = useCallback(
    async (uids = null, force = false) => {
      const targetUids = Array.isArray(uids) && uids.length
        ? uids
        : accountList.filter((a) => a.has_token).map((a) => a.uid);

      if (targetUids.length === 0) {
        if (force) toast.info("Chưa có tài khoản nào có Token để kiểm tra.");
        return;
      }

      setVerifyingTokens(true);
      setTokenStatusMap((prev) => {
        const next = { ...prev };
        for (const uid of targetUids) next[uid] = "CHECKING";
        return next;
      });

      try {
        const res = await verifyTokens({ uids: targetUids, force });
        if (!alive.current) return;
        const results = res?.results || res?.statuses || {};
        setTokenStatusMap((prev) => {
          const next = { ...prev };
          for (const uid of targetUids) {
            const item = results[uid];
            const st = typeof item === "string" ? item : item?.status;
            next[uid] = st || "ERROR";
          }
          return next;
        });
        try {
          const storage = tokenStorage();
          if (storage) {
            const cached = readTokenCache(storage, ownerKey);
            const now = Date.now();
            for (const uid of targetUids) {
              const item = results[uid];
              const st = typeof item === "string" ? item : item?.status;
              if (st) cached[uid] = { status: st, timestamp: now };
            }
            storage.setItem(cacheKey, JSON.stringify(cached));
          }
        } catch {
          /* ignore */
        }
      } catch (err) {
        if (!alive.current) return;
        toast.error(err?.message || "Không thể kiểm tra trạng thái Token.");
        setTokenStatusMap((prev) => {
          const next = { ...prev };
          for (const uid of targetUids) {
            if (next[uid] === "CHECKING") next[uid] = "ERROR";
          }
          return next;
        });
      } finally {
        if (alive.current) setVerifyingTokens(false);
      }
    },
    [accountList, ownerKey, cacheKey],
  );

  // Mở modal thì tải danh sách tài khoản Module 2 và đọc cache trạng thái token
  useEffect(() => {
    if (!open) return;
    loadAccounts(true);
  }, [open, loadAccounts]);

  useEffect(() => {
    if (!open || !accountList.length) return;
    const storage = tokenStorage();
    const map = cachedTokenStatuses(storage, ownerKey) || {};
    if (Object.keys(map).length) {
      setTokenStatusMap((prev) => ({ ...map, ...prev }));
    }
  }, [open, accountList, ownerKey]);

  // Cấp Token qua Chrome Profile -> lưu vào Module 2 -> tự động kéo Page vào Module 6
  const handleProfileOAuth = async (uid) => {
    if (!uid || activeAccounts.current.has(uid)) return;
    activeAccounts.current.add(uid);
    setAccountJobs((prev) => ({ ...prev, [uid]: { kind: "oauth", message: "Đang mở Chrome…" } }));
    try {
      toast.info(`Đang mở Chrome Profile của nick ${uid} để cấp Token mới từ Meta...`);
      const res = await oauthByProfile(
        { account_uid: uid, headless: false },
        (job) => {
          if (alive.current) {
            setAccountJobs((prev) => ({
              ...prev,
              [uid]: { kind: "oauth", message: job.message || job.status },
            }));
          }
        },
      );
      if (!alive.current) return;
      if (res?.success) {
        rememberLive(uid);
        loadAccounts(true);
        // Sau khi cấp Token lưu vào Module 2 thành công, đồng bộ ngay Page sang Module 6
        setAccountJobs((prev) => ({ ...prev, [uid]: { kind: "sync", message: "Đang nạp Page vào Chat…" } }));
        try {
          const chatRes = await syncChatPagesByAccount(uid);
          if (!alive.current) return;
          toast.success(
            chatRes?.message || res.message || `Đã cấp Token vào Quản lý tài khoản Facebook và lấy ${chatRes?.pages_count ?? 0} Page!`,
          );
          onSynced?.({ accountUid: uid, facebookUserId: chatRes?.facebook_user_id });
        } catch (syncErr) {
          toast.success(res.message || "Đã cấp Token thành công vào Quản lý tài khoản Facebook!");
          toast.error(syncErr?.message || "Token đã lưu vào Quản lý tài khoản Facebook nhưng đồng bộ Page sang Quản lý Chat Page bị lỗi.");
          onSynced?.({ accountUid: uid });
        }
      } else {
        toast.error(res?.detail || res?.message || "Cấp Token qua Chrome Profile thất bại.");
      }
    } catch (error) {
      if (!alive.current) return;
      toast.error(error?.message || "Không thể kết nối đến máy chủ để cấp Token.");
    } finally {
      activeAccounts.current.delete(uid);
      if (alive.current) {
        setAccountJobs((prev) => {
          const next = { ...prev };
          delete next[uid];
          return next;
        });
      }
    }
  };

  // Lấy Page riêng theo từng tài khoản vào Module 6
  const handleSyncAccountPages = async (uid) => {
    if (!uid || activeAccounts.current.has(uid)) return;
    activeAccounts.current.add(uid);
    setAccountJobs((prev) => ({ ...prev, [uid]: { kind: "sync", message: "Đang lấy Page…" } }));
    try {
      const res = await syncChatPagesByAccount(uid);
      if (!alive.current) return;
      if (res?.success) {
        rememberLive(uid);
        toast.success(res.message || `Đã lấy thành công ${res.pages_count ?? 0} Fanpage!`);
        onSynced?.({ accountUid: uid, facebookUserId: res.facebook_user_id });
      } else {
        toast.error(res?.detail || res?.message || "Lấy Fanpage theo tài khoản thất bại.");
      }
    } catch (error) {
      if (!alive.current) return;
      toast.error(error?.message || "Không thể lấy Fanpage của tài khoản này.");
    } finally {
      activeAccounts.current.delete(uid);
      if (alive.current) {
        setAccountJobs((prev) => {
          const next = { ...prev };
          delete next[uid];
          return next;
        });
      }
    }
  };

  const webConnection = useWebFacebookConnection(() => {
    loadAccounts(true);
    onSynced?.({});
  });

  const filteredAccounts = useMemo(() => {
    const q = accQuery.trim().toLowerCase();
    return accountList.filter((acc) => {
      if (accStatusFilter === "live" && acc.status !== "live") return false;
      if (accStatusFilter === "die" && acc.status !== "die") return false;
      if (accStatusFilter === "uncheck" && (acc.status === "live" || acc.status === "die")) return false;
      if (accLoginFilter === "logged_in" && acc.login_status !== "logged_in") return false;
      if (accLoginFilter === "not_logged_in" && acc.login_status === "logged_in") return false;
      if (!q) return true;
      return (
        String(acc.profile_name || "").toLowerCase().includes(q) ||
        String(acc.uid || "").toLowerCase().includes(q)
      );
    });
  }, [accountList, accQuery, accStatusFilter, accLoginFilter]);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-6xl w-full min-w-0 p-4 sm:p-6 rounded-2xl bg-white shadow-2xl flex flex-col max-h-[92vh] overflow-hidden">
        <DialogHeader className="pb-3 border-b border-slate-100 shrink-0">
          <div className="flex items-center justify-between">
            <DialogTitle className="text-lg font-bold text-slate-800 flex items-center gap-2">
              <span className="p-1.5 rounded-lg bg-blue-50 text-[#1877F2]">
                <Layers className="w-5 h-5" />
              </span>
              Cấp Token &amp; Lấy Page theo tài khoản
            </DialogTitle>
          </div>
        </DialogHeader>

        <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,7fr)_minmax(0,3fr)] gap-5 pt-2 flex-1 min-h-0 overflow-y-auto pr-1">
          {/* BẢNG DANH SÁCH TÀI KHOẢN MODULE 2 */}
          <div className="min-w-0 flex flex-col rounded-xl border border-slate-200/90 bg-slate-50/50 p-3.5 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-bold text-slate-700 uppercase tracking-wide flex items-center gap-1.5">
                <span className="flex size-4 items-center justify-center rounded-full bg-[#1877F2] text-[10px] text-white font-bold">
                  1
                </span>
                Danh sách tài khoản ({filteredAccounts.length}/{accountList.length})
              </span>
              <button
                type="button"
                onClick={() => handleVerifyTokens(null, true)}
                disabled={verifyingTokens}
                className="inline-flex items-center gap-1.5 px-2.5 py-1 text-[11px] font-semibold rounded-lg border border-blue-200 bg-blue-50 text-blue-700 hover:bg-blue-100 disabled:opacity-50 transition-colors shadow-2xs"
                title="Kiểm tra trạng thái sống/chết thực tế của toàn bộ Token qua Meta Graph API"
              >
                <RefreshCw
                  className={`w-3 h-3 ${verifyingTokens ? "animate-spin text-blue-600" : "text-blue-500"}`}
                />
                {verifyingTokens ? "Đang check Token..." : "Check Live Token"}
              </button>
            </div>

            {loadingAccounts && accountsLoaded && (
              <p role="status" className="text-xs text-slate-500">
                Đang làm mới danh sách…
              </p>
            )}
            {accountsError && (
              <div role="alert" className="text-xs text-red-600">
                {accountsError}{" "}
                <button
                  type="button"
                  disabled={loadingAccounts}
                  onClick={() => loadAccounts(true)}
                  className="underline disabled:opacity-50"
                >
                  Thử lại
                </button>
              </div>
            )}

            {/* BỘ LỌC TÀI KHOẢN */}
            <div className="grid grid-cols-12 gap-2">
              <div className="col-span-12 sm:col-span-6 min-w-0 relative">
                <Search className="w-3.5 h-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
                <input
                  type="text"
                  value={accQuery}
                  onChange={(e) => setAccQuery(e.target.value)}
                  placeholder="Tìm tên hoặc UID nick..."
                  className="w-full h-8 pl-8 pr-2 text-xs rounded-lg border border-slate-200 bg-white placeholder:text-slate-400 outline-none focus:border-[#1877F2]"
                />
              </div>
              <div className="col-span-6 sm:col-span-3 min-w-0">
                <select
                  value={accStatusFilter}
                  onChange={(e) => setAccStatusFilter(e.target.value)}
                  className="w-full h-8 px-2 text-[11px] font-medium rounded-lg border border-slate-200 bg-white text-slate-700 outline-none focus:border-[#1877F2]"
                >
                  <option value="all">Mọi trạng thái</option>
                  <option value="live">● Nick Live</option>
                  <option value="die">✕ Nick Die</option>
                  <option value="uncheck">○ Chưa check (--)</option>
                </select>
              </div>
              <div className="col-span-6 sm:col-span-3 min-w-0">
                <select
                  value={accLoginFilter}
                  onChange={(e) => setAccLoginFilter(e.target.value)}
                  className="w-full h-8 px-2 text-[11px] font-medium rounded-lg border border-slate-200 bg-white text-slate-700 outline-none focus:border-[#1877F2]"
                >
                  <option value="all">Mọi đăng nhập</option>
                  <option value="logged_in">● Đã login</option>
                  <option value="not_logged_in">○ Chưa login</option>
                </select>
              </div>
            </div>

            {/* BẢNG TÀI KHOẢN */}
            <div className="min-w-0 max-w-full rounded-lg border border-slate-200 bg-white overflow-hidden shadow-2xs">
              <div className="max-h-[360px] overflow-x-auto overflow-y-auto">
                <table aria-label="Tài khoản Facebook" className="w-full text-left border-collapse text-xs">
                  <thead className="sticky top-0 bg-slate-100/90 backdrop-blur-xs text-[10.5px] uppercase font-bold text-slate-500 border-b border-slate-200 z-10">
                    <tr>
                      <th className="py-2 px-3">Tài khoản</th>
                      <th className="py-2 px-2 text-center">TT Nick</th>
                      <th className="py-2 px-2 text-center">Đăng nhập</th>
                      <th className="py-2 px-2 text-center">Token</th>
                      <th className="py-2 px-2.5 text-right">Hành động</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {loadingAccounts && !accountsLoaded ? (
                      [0, 1, 2].map((row) => (
                        <tr key={row}>
                          <td colSpan={5} className="p-3">
                            <div className="h-8 animate-pulse rounded bg-slate-100" />
                          </td>
                        </tr>
                      ))
                    ) : filteredAccounts.length === 0 ? (
                      <tr>
                        <td colSpan={5} className="py-8 text-center text-slate-400">
                          {accountsError
                            ? "Danh sách tài khoản chưa tải được."
                            : "Không tìm thấy tài khoản nào phù hợp bộ lọc."}
                        </td>
                      </tr>
                    ) : (
                      filteredAccounts.map((acc) => {
                        const rawHasToken = Boolean(acc.has_token);
                        const tokenStatus = rawHasToken ? tokenStatusMap[acc.uid] : undefined;
                        const isCheckingToken = tokenStatus === "CHECKING";
                        const isLiveToken = tokenStatus === "LIVE";
                        const isExpiredToken = tokenStatus === "EXPIRED";
                        const isRateLimitedToken = tokenStatus === "RATE_LIMITED";
                        const job = accountJobs[acc.uid];
                        const isActionDisabled = Boolean(job) || verifyingTokens || isCheckingToken;

                        return (
                          <tr key={acc.uid} className="hover:bg-slate-50/80 transition-colors">
                            <td className="py-2 px-3">
                              <div className="flex items-center gap-2 min-w-0">
                                <AccountAvatar
                                  src={acc.avatar_url}
                                  name={acc.profile_name}
                                  uid={acc.uid}
                                />
                                <div className="min-w-0">
                                  <p
                                    className="font-semibold text-slate-800 truncate max-w-[140px]"
                                    title={acc.profile_name || acc.uid}
                                  >
                                    {acc.profile_name || "Tài khoản FB"}
                                  </p>
                                  <p className="text-[10px] text-slate-400 font-mono truncate">
                                    {acc.uid}
                                  </p>
                                </div>
                              </div>
                            </td>
                            <td className="py-2 px-2 text-center whitespace-nowrap">
                              {acc.status === "live" ? (
                                <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[10.5px] font-semibold bg-[#ECFDF5] border border-[#A7F3D0] text-[#047857]">
                                  <span className="w-1.5 h-1.5 rounded-full bg-[#10B981]" />
                                  Live
                                </span>
                              ) : acc.status === "die" ? (
                                <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[10.5px] font-semibold bg-[#FFF1F2] border border-[#FECDD3] text-[#BE123C]">
                                  <span className="w-1.5 h-1.5 rounded-full bg-[#F43F5E]" />
                                  Die
                                </span>
                              ) : (
                                <span className="text-[#94A3B8] text-[11px] font-medium">--</span>
                              )}
                            </td>
                            <td className="py-2 px-2 text-center whitespace-nowrap">
                              {acc.login_status === "logged_in" ? (
                                <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[10.5px] font-semibold bg-[#ECFDF5] border border-[#A7F3D0] text-[#047857]">
                                  <span className="w-1.5 h-1.5 rounded-full bg-[#10B981]" />
                                  Đã login
                                </span>
                              ) : acc.login_status === "failed" ? (
                                <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[10.5px] font-semibold bg-[#FFF1F2] border border-[#FECDD3] text-[#BE123C]">
                                  <span className="w-1.5 h-1.5 rounded-full bg-[#F43F5E]" />
                                  Lỗi login
                                </span>
                              ) : (
                                <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[10.5px] font-medium bg-[#F1F5F9] border border-[#E2E8F0] text-[#64748B]">
                                  <span className="w-1.5 h-1.5 rounded-full bg-[#94A3B8]" />
                                  Chưa
                                </span>
                              )}
                            </td>
                            <td className="py-2 px-2 text-center whitespace-nowrap">
                              {isCheckingToken ? (
                                <span className="inline-flex items-center gap-1 text-[10px] font-medium text-slate-500 bg-slate-100 px-2 py-0.5 rounded-full">
                                  <Loader2 className="w-2.5 h-2.5 animate-spin text-blue-500" /> Check...
                                </span>
                              ) : isRateLimitedToken ? (
                                <button
                                  type="button"
                                  onClick={() => handleVerifyTokens([acc.uid], true)}
                                  className="inline-flex items-center gap-0.5 text-[10px] font-bold text-amber-700 bg-amber-50 border border-amber-200 px-2 py-0.5 rounded-full hover:bg-amber-100"
                                >
                                  <AlertCircle className="w-2.5 h-2.5 text-amber-600" /> Rate Limit
                                </button>
                              ) : isLiveToken ? (
                                <button
                                  type="button"
                                  onClick={() => handleVerifyTokens([acc.uid], true)}
                                  className="inline-flex items-center gap-0.5 text-[10px] font-bold text-emerald-700 bg-emerald-50 border border-emerald-200 px-2 py-0.5 rounded-full hover:bg-emerald-100"
                                  title="Token đang hoạt động tốt (LIVE). Bấm để check lại."
                                >
                                  <ShieldCheck className="w-2.5 h-2.5 text-emerald-600" /> LIVE
                                </button>
                              ) : isExpiredToken ? (
                                <button
                                  type="button"
                                  onClick={() => handleVerifyTokens([acc.uid], true)}
                                  className="inline-flex items-center gap-0.5 text-[10px] font-bold text-rose-700 bg-rose-50 border border-rose-200 px-2 py-0.5 rounded-full hover:bg-rose-100"
                                  title="Token đã hết hạn hoặc bị Meta thu hồi."
                                >
                                  <ShieldAlert className="w-2.5 h-2.5 text-rose-600" /> HẾT HẠN
                                </button>
                              ) : rawHasToken ? (
                                <button
                                  type="button"
                                  onClick={() => handleVerifyTokens([acc.uid], true)}
                                  className="inline-flex items-center gap-0.5 text-[10px] font-medium text-blue-700 bg-blue-50 border border-blue-200 px-1.5 py-0.5 rounded-full hover:bg-blue-100"
                                >
                                  <RefreshCw className="w-2.5 h-2.5 text-blue-500" /> Chưa check
                                </button>
                              ) : (
                                <span className="inline-flex items-center gap-0.5 text-[10px] font-medium text-slate-400 bg-slate-50 border border-slate-200 px-1.5 py-0.5 rounded-full">
                                  Chưa có
                                </span>
                              )}
                            </td>
                            <td className="py-2 px-2.5 text-right whitespace-nowrap">
                              <div className="flex flex-nowrap items-center justify-end gap-1.5">
                                <button
                                  type="button"
                                  onClick={() => handleProfileOAuth(acc.uid)}
                                  disabled={isActionDisabled}
                                  className="h-7 px-2.5 rounded-md bg-blue-600 hover:bg-blue-700 font-medium text-[10.5px] text-white flex items-center gap-1.5 shadow-2xs transition-all disabled:opacity-50"
                                  title="Mở Chrome Profile để cấp Access Token mới cho Quản lý tài khoản Facebook và nạp Page vào Quản lý Chat Page"
                                >
                                  {job?.kind === "oauth" ? (
                                    <Loader2 className="w-3 h-3 animate-spin" />
                                  ) : (
                                    <KeyRound className="w-3 h-3 text-blue-100" />
                                  )}
                                  Cấp Token
                                </button>

                                {rawHasToken && !isExpiredToken ? (
                                  <button
                                    type="button"
                                    onClick={() => handleSyncAccountPages(acc.uid)}
                                    disabled={isActionDisabled}
                                    className="h-7 px-2.5 rounded-md border border-slate-200 bg-white hover:bg-slate-50 font-medium text-[10.5px] text-slate-700 flex items-center gap-1.5 transition-all disabled:opacity-50"
                                    title="Lấy toàn bộ Fanpage của tài khoản này vào Quản lý Chat Page"
                                  >
                                    <RefreshCw
                                      className={`w-3 h-3 ${
                                        job?.kind === "sync" ? "animate-spin text-blue-500" : "text-slate-500"
                                      }`}
                                    />
                                    Lấy Page
                                  </button>
                                ) : null}
                              </div>
                            </td>
                          </tr>
                        );
                      })
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </div>

          {/* CỘT PHẢI: KẾT NỐI FACEBOOK + QUẢN LÝ TÀI KHOẢN */}
          <div className="min-w-0 flex flex-col gap-3">
            <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-3.5 space-y-3">
              <h3 className="flex items-center gap-1.5 text-xs font-bold text-slate-800">
                <Globe className="w-4 h-4 shrink-0 text-slate-500" />
                Kết nối Facebook
              </h3>
              <p className="text-xs text-slate-600 leading-relaxed">
                Kết nối tài khoản Facebook để thêm các Page bạn quản lý.
              </p>
              <WebConnectionButton controller={webConnection} />
            </div>

            <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-3.5 space-y-2 text-xs">
              <h3 className="flex items-center gap-1.5 font-bold text-slate-800">
                <Info className="w-4 h-4 text-slate-500 shrink-0" />
                Thời hạn và quyền truy cập
              </h3>
              <p className="text-xs text-slate-600 leading-relaxed">
                Bấm <strong>Cấp Token</strong> sẽ lưu Access Token trực tiếp vào <strong>Quản lý tài khoản Facebook</strong> và tự động nạp Fanpage vào <strong>Quản lý Chat Page</strong>.
              </p>
            </div>

            <div className="min-w-0 rounded-xl border border-slate-200 bg-white p-3.5 space-y-3">
              <h3 className="flex items-center gap-1.5 text-xs font-bold text-slate-800">
                <UserPlus className="w-4 h-4 shrink-0 text-slate-500" />
                Quản lý tài khoản
              </h3>
              <p className="text-xs text-slate-600 leading-relaxed">
                Thêm và quản lý tài khoản Facebook ở <strong>Quản lý tài khoản Facebook</strong>.
              </p>
              <button
                type="button"
                onClick={() => {
                  onOpenChange(false);
                  router.push("/accounts");
                }}
                className="w-full min-h-10 px-3 py-2 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 flex items-center justify-center gap-2 transition-colors"
              >
                <span>Quản lý tài khoản</span>
                <ExternalLink className="w-3.5 h-3.5 text-slate-400" />
              </button>
            </div>
          </div>
        </div>

        <DialogFooter className="pt-3 border-t border-slate-100 shrink-0">
          <button
            type="button"
            onClick={() => onOpenChange(false)}
            className="px-4 py-2 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 transition-colors"
          >
            Đóng
          </button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
