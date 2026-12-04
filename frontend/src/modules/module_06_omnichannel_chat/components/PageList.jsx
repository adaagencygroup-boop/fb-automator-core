"use client";

import { useEffect, useState } from "react";
import { API_BASE } from "@/config/constants";
import { cn } from "@/lib/utils";
import { useIncrementalList } from "@/lib/use-incremental-list";
import { PageListSkeleton } from "./Skeletons";

// Figma: Section - COLUMN 1: DANH SÁCH PAGE (1072:12082)

const FOCUS = "outline-none focus-visible:ring-2 focus-visible:ring-sky-500";

export function PageAvatar({ page, size = 32 }) {
  const style = { width: size, height: size };
  // stage 0: link CDN từ DB -> stage 1: tự gọi /api/facebook/pages/{id}/avatar để refresh -> stage 2: icon mặc định
  const [stage, setStage] = useState(page.avatar ? 0 : page.id ? 1 : 2);

  useEffect(() => {
    setStage(page.avatar ? 0 : page.id ? 1 : 2);
  }, [page.id, page.avatar]);

  if (stage === 0 && page.avatar) {
    return (
      <img
        src={page.avatar}
        alt=""
        style={style}
        referrerPolicy="no-referrer"
        onError={() => setStage(page.id ? 1 : 2)}
        className="shrink-0 rounded-full object-cover"
      />
    );
  }
  if (stage === 1 && page.id) {
    return (
      <img
        src={`${API_BASE}/api/facebook/pages/${encodeURIComponent(page.id)}/avatar`}
        alt=""
        style={style}
        referrerPolicy="no-referrer"
        onError={() => setStage(2)}
        className="shrink-0 rounded-full object-cover"
      />
    );
  }
  if (page.initials) {
    return (
      <span
        style={{ ...style, background: page.initials.bg, color: page.initials.fg }}
        className={cn(
          "shrink-0 rounded-full flex items-center justify-center font-bold",
          page.initials.small ? "text-[10px] leading-5" : "text-xs leading-4",
        )}
      >
        {page.initials.text}
      </span>
    );
  }
  // Page chưa có ảnh & chữ viết tắt -> icon mặc định (Figma: "Giao Tiếp Tiếng Anh")
  return (
    <span style={style} className="shrink-0 rounded-full bg-slate-200 flex items-center justify-center">
      <img src="/icons/icon_page_placeholder.svg" alt="" width={15} height={12} className="block" />
    </span>
  );
}

function PageStatus({ page, active }) {
  if (page.unread > 0) {
    return (
      <span
        aria-label={`${page.unread} chưa đọc`}
        className={cn(
          "shrink-0 rounded-full px-1.5 text-[11px] leading-5 font-bold text-white text-center",
          active ? "min-w-5" : "min-w-[18px]",
          active ? "bg-blue-600" : "bg-blue-500",
        )}
      >
        {page.unread}
      </span>
    );
  }
  return (
    <span className="shrink-0 w-4 h-2.5 pr-1.5" aria-label="Đang kết nối">
      <span className="block size-2.5 rounded-full bg-emerald-500" />
    </span>
  );
}

export default function PageList({
  pages,
  total,
  activePageId,
  onSelectPage,
  search,
  onSearchChange,
  onReset,
  resetting,
  onOpenTokenModal,
  accountOptions = [],
  selectedAccount = "ALL",
  onSelectAccount,
  pushEnabled = false,
  pushBusy = false,
  onTogglePush,
  loading = false,
  chatStatus = null,
  className,
}) {
  const { slice, sentinelRef, hasMore } = useIncrementalList(pages, 40);
  return (
    <section
      aria-label="Danh sách Page"
      className={cn("w-[317px] shrink-0 h-full flex flex-col bg-white border border-slate-200 rounded-xl drop-shadow-[0px_1px_1px_rgba(0,0,0,0.05)] overflow-hidden", className)}
    >
      {/* Action Buttons + tiêu đề + ô tìm kiếm */}
      <div className="flex flex-col gap-2.5 px-3 pt-3 pb-2 shrink-0">
        <div className="flex items-center gap-2">
          {onOpenTokenModal && (
            <button
              type="button"
              onClick={onOpenTokenModal}
              className={cn(
                "flex-1 min-w-0 flex items-center justify-center gap-1.5 px-2.5 py-[7px] rounded-md border border-blue-200 bg-blue-50 text-blue-600 text-xs leading-4 whitespace-nowrap transition-colors hover:bg-blue-100",
                FOCUS,
              )}
            >
              <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" className="shrink-0" aria-hidden="true">
                <path d="m15.5 7.5 2.3 2.3a1 1 0 0 0 1.4 0l2.1-2.1a1 1 0 0 0 0-1.4L19 4" />
                <path d="m21 2-9.6 9.6" />
                <circle cx="7.5" cy="15.5" r="5.5" />
              </svg>
              <span className="truncate">Cấp Token</span>
            </button>
          )}

          <button
            type="button"
            onClick={onReset}
            disabled={resetting || loading}
            className={cn(
              "flex-1 min-w-0 flex items-center justify-center gap-1.5 px-2.5 py-[7px] rounded-md border border-blue-200 bg-blue-50 text-blue-600 text-xs leading-4 whitespace-nowrap transition-colors hover:bg-blue-100 disabled:opacity-60",
              FOCUS,
            )}
          >
            <img
              src="/icons/icon_chat_reset.svg"
              alt=""
              width={11.25}
              height={10.5}
              className={cn("block shrink-0", (resetting || loading) && "animate-spin")}
            />
            <span className="truncate">{resetting ? "Đang xóa..." : "Reset dữ liệu"}</span>
          </button>
        </div>

        <button
          type="button"
          onClick={() => onSelectPage(null)}
          aria-pressed={activePageId === null}
          className={cn(
            "w-full flex items-center justify-center px-[13px] py-[7px] rounded-md border text-xs leading-4 transition-colors",
            activePageId === null
              ? "border-blue-600 bg-blue-600 text-white"
              : "border-blue-200 bg-blue-50 text-blue-600 hover:bg-blue-100",
            FOCUS,
          )}
        >
          Tất cả các trang
        </button>

        <h3 className="font-sans text-xs leading-4 font-bold tracking-[0.6px] text-slate-800 uppercase flex items-center justify-between gap-2">
          <span className="truncate">Danh sách Page {loading ? "" : `(${pages.length}${selectedAccount !== "ALL" ? `/${total}` : ""})`}</span>
          <div className="flex items-center gap-1.5 shrink-0">
            {loading && <span className="text-[11px] font-normal lowercase text-slate-400">Đang tải...</span>}
            {onTogglePush && (
              <button
                type="button"
                onClick={onTogglePush}
                disabled={pushBusy}
                title={pushEnabled ? "Thông báo đẩy đang BẬT (bấm để tắt)" : "Bật thông báo đẩy khi có tin nhắn/bình luận mới"}
                className={cn(
                  "inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10.5px] font-semibold normal-case tracking-normal border transition-colors disabled:opacity-50",
                  pushEnabled
                    ? "bg-emerald-50 border-emerald-200 text-emerald-700 hover:bg-emerald-100"
                    : "bg-slate-50 border-slate-200 text-slate-500 hover:bg-slate-100 hover:text-slate-700",
                  FOCUS,
                )}
              >
                <svg width="11" height="11" viewBox="0 0 24 24" fill={pushEnabled ? "currentColor" : "none"} stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9" />
                  <path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" />
                </svg>
                <span>{pushEnabled ? "Đang bật" : "Đẩy TB"}</span>
              </button>
            )}
          </div>
        </h3>

        {accountOptions.length > 0 && onSelectAccount && (
          <select
            aria-label="Lọc Page theo tài khoản"
            value={selectedAccount}
            onChange={(e) => onSelectAccount(e.target.value)}
            className={cn(
              "w-full h-8 px-2.5 rounded-md border border-slate-200 bg-slate-50 text-xs font-medium text-slate-700 transition-colors hover:border-slate-300",
              FOCUS,
            )}
          >
            <option value="ALL">Tất cả tài khoản ({total} Page)</option>
            {accountOptions.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label} ({opt.count})
              </option>
            ))}
          </select>
        )}

        <label className="relative block">
          <span className="sr-only">Tìm Page</span>
          <img
            src="/icons/icon_search.svg"
            alt=""
            width={12}
            height={12}
            className="absolute left-3 top-[13px] block pointer-events-none"
          />
          <input
            type="search"
            value={search}
            onChange={(e) => onSearchChange(e.target.value)}
            placeholder="Tìm Page..."
            className="w-full rounded-lg border border-slate-200 bg-slate-50 pl-[33px] pr-[13px] py-[9px] text-xs leading-4 text-slate-800 placeholder:text-slate-400 outline-none transition-colors focus:border-sky-400 focus:bg-white focus:ring-2 focus:ring-sky-100"
          />
        </label>
      </div>

      {/* Scrollable Page List Items */}
      {loading ? (
        <PageListSkeleton />
      ) : (
      <ul className="flex-1 min-h-0 overflow-y-auto px-2 pb-2 flex flex-col gap-0.5">
        {loading ? (
          <li className="flex-1 py-12 flex flex-col items-center justify-center text-center gap-2">
            <div className="size-5 border-2 border-blue-600 border-t-transparent rounded-full animate-spin" />
            <span className="text-xs text-slate-500 font-medium">Đang tải dữ liệu...</span>
          </li>
        ) : pages.length === 0 ? (
          search.trim() ? (
            <li className="px-3 py-6 text-center text-xs text-slate-400">Không tìm thấy Page phù hợp.</li>
          ) : chatStatus && !chatStatus.has_accounts ? (
            <li className="px-3 py-8 text-center flex flex-col items-center gap-2">
              <span className="text-xs text-slate-600 font-semibold">Chưa có tài khoản Facebook ở Module 2</span>
              <span className="text-[11px] text-slate-400">Hãy thêm tài khoản tại Quản lý tài khoản để bắt đầu đồng bộ Page.</span>
              <a
                href="/accounts"
                className="mt-1.5 inline-flex items-center px-3 py-1.5 rounded-lg bg-blue-600 text-white text-xs font-semibold hover:bg-blue-700 transition-colors"
              >
                Thêm tài khoản
              </a>
            </li>
          ) : chatStatus && chatStatus.has_accounts && !chatStatus.has_pages ? (
            <li className="px-3 py-8 text-center flex flex-col items-center gap-2">
              <span className="text-xs text-slate-600 font-semibold">Tài khoản chưa có Fanpage nào</span>
              <span className="text-[11px] text-slate-400">Tài khoản đã import nhưng chưa tạo hoặc chưa được cấp quyền quản lý Page.</span>
            </li>
          ) : (
            <li className="px-3 py-6 text-center text-xs text-slate-400">Không tìm thấy Page phù hợp.</li>
          )
        ) : null}
        {slice.map((page) => {
          const active = page.id === activePageId;
          return (
            <li key={page.id}>
              <button
                type="button"
                onClick={() => onSelectPage(page.id)}
                aria-current={active ? "true" : undefined}
                className={cn(
                  "w-full flex items-center justify-between gap-2 p-2 rounded-lg border text-left transition-colors",
                  active ? "bg-blue-50 border-blue-100" : "border-transparent hover:bg-slate-50",
                  FOCUS,
                )}
              >
                <span className="flex items-center gap-2.5 min-w-0">
                  <PageAvatar page={page} />
                  <span
                    className={cn(
                      "truncate text-xs leading-4 font-bold",
                      active ? "text-slate-900" : "text-slate-700",
                    )}
                  >
                    {page.name}
                  </span>
                </span>
                <PageStatus page={page} active={active} />
              </button>
            </li>
          );
        })}
        {hasMore && <li ref={sentinelRef} aria-hidden="true" className="h-4 shrink-0" />}
      </ul>
      )}
    </section>
  );
}
