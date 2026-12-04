"use client";

import React, { useEffect } from "react";
import { createPortal } from "react-dom";
import { Layers, X, Copy, ExternalLink, Play, Loader2 } from "lucide-react";
import { toast } from "@/lib/toast";
import { renderTypeBadge, renderStatusBadge } from "./HistoryDataTable";

// Tên hiển thị cho các tham số cấu hình phiên (backend lưu theo khoá tiếng Anh)
const CONFIG_LABELS = {
  accounts: "Số tài khoản",
  posts: "Số bài viết",
  delay: "Khoảng nghỉ giữa các lần quét",
};

export default function SessionDetailModal({
  isOpen,
  onClose,
  session,
  detailModalTab,
  onTabChange,
  onResume,
  resumingId = null,
  mounted = true,
}) {
  // ESC key listener to close modal
  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.key === "Escape" && isOpen) {
        onClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, onClose]);

  if (!mounted || !isOpen || !session) return null;

  const currentTab = ["results", "logs"].includes(detailModalTab) ? detailModalTab : "overview";
  const sessionLogs = Array.isArray(session.logs) ? session.logs : [];
  const LOG_TONE = {
    SUCCESS: "text-emerald-400",
    WARNING: "text-amber-400",
    ERROR: "text-rose-400",
  };

  return createPortal(
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/65 p-4 backdrop-blur-md animate-in fade-in duration-200 select-none"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="relative w-full max-w-2xl rounded-2xl bg-white shadow-2xl border border-slate-200/90 overflow-hidden animate-in fade-in zoom-in-95 duration-200 flex flex-col max-h-[85vh] select-text">
        {/* Modal Header */}
        <div className="flex items-start justify-between gap-4 border-b border-slate-100 px-6 py-4 bg-[#F8FAFC]">
          <div className="flex items-start gap-3 min-w-0">
            <div className="size-10 rounded-xl bg-blue-50 border border-blue-200 flex items-center justify-center text-[#2563EB] shrink-0">
              <Layers className="size-5" />
            </div>
            <div className="flex flex-col gap-1.5 min-w-0">
              <h3 className="text-sm font-bold text-slate-900 whitespace-nowrap">
                Chi tiết phiên{" "}
                <span className="font-mono text-[12px] font-semibold text-slate-500">#{session.id}</span>
              </h3>
              <div className="flex flex-wrap items-center gap-1.5 [&>span]:whitespace-nowrap">
                {renderTypeBadge(session.type)}
                {renderStatusBadge(session.status)}
              </div>
              <p className="text-[11px] text-slate-500">
                Khởi tạo lúc: {session.startTime} • Thời lượng: {session.duration || "—"}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {session.resumable && onResume && (
              <button
                type="button"
                onClick={() => onResume(session)}
                disabled={Boolean(resumingId)}
                title={`Quét nốt ${session.remainingItems} bài viết còn thiếu của phiên này (cùng nick & cấu hình)`}
                className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg bg-amber-600 px-3 h-8 text-xs font-semibold text-white hover:bg-amber-700 disabled:opacity-60"
              >
                {resumingId === session.id ? <Loader2 className="size-3.5 animate-spin" /> : <Play className="size-3.5" />}
                Chạy tiếp · còn {session.remainingItems}
              </button>
            )}
            <button
              type="button"
              onClick={onClose}
              className="size-8 rounded-lg border border-slate-200 flex items-center justify-center text-slate-400 hover:text-slate-700 hover:bg-slate-100 transition-colors cursor-pointer"
              title="Đóng cửa sổ"
            >
              <X className="size-4" />
            </button>
          </div>
        </div>

        {/* Modal Nav Tabs */}
        <div className="flex items-center gap-6 px-6 border-b border-slate-100 bg-white text-xs font-semibold">
          <button
            type="button"
            onClick={() => onTabChange("overview")}
            className={`py-3.5 border-b-2 transition-colors cursor-pointer ${
              currentTab === "overview"
                ? "border-[#2563EB] text-[#2563EB]"
                : "border-transparent text-slate-500 hover:text-slate-900"
            }`}
          >
            Tổng quan & Cấu hình
          </button>
          <button
            type="button"
            onClick={() => onTabChange("results")}
            className={`py-3.5 border-b-2 transition-colors cursor-pointer ${
              currentTab === "results"
                ? "border-[#2563EB] text-[#2563EB]"
                : "border-transparent text-slate-500 hover:text-slate-900"
            }`}
          >
            Bài viết ({session.sampleResults?.length || 0})
          </button>
          <button
            type="button"
            onClick={() => onTabChange("logs")}
            className={`py-3.5 border-b-2 transition-colors cursor-pointer ${
              currentTab === "logs"
                ? "border-[#2563EB] text-[#2563EB]"
                : "border-transparent text-slate-500 hover:text-slate-900"
            }`}
          >
            Nhật ký ({sessionLogs.length})
          </button>
        </div>

        {/* Modal Body */}
        <div className="p-6 overflow-y-auto space-y-4 flex-1 text-xs">
          {/* TAB 1: OVERVIEW */}
          {currentTab === "overview" && (
            <div className="space-y-4">
              {/* Account & Target Card */}
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="rounded-xl border border-slate-200/80 p-4 bg-[#F8FAFC]/50 space-y-2">
                  <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                    Tài khoản thực thi
                  </span>
                  <div className="flex items-center gap-3 pt-1">
                    <div
                      className={`size-9 rounded-full flex items-center justify-center text-white text-xs font-bold ${
                        session.account?.avatarBg || "bg-blue-600"
                      }`}
                    >
                      {session.account?.avatarText || "FB"}
                    </div>
                    <div className="flex flex-col min-w-0">
                      <span className="font-bold text-slate-900 truncate">
                        {session.account?.name || "Tài khoản quét"}
                      </span>
                      <span className="text-[11px] text-slate-500 font-mono">
                        UID: {session.account?.uid || "—"}
                      </span>
                    </div>
                  </div>
                </div>

                <div className="rounded-xl border border-slate-200/80 p-4 bg-[#F8FAFC]/50 space-y-2">
                  <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                    Bài viết quét
                  </span>
                  <div className="pt-1">
                    <p className="font-bold text-slate-900 text-sm truncate" title={session.target}>
                      {session.target}
                    </p>
                    <p className="text-[11px] text-slate-500 mt-0.5 truncate" title={session.title}>
                      {session.title}
                    </p>
                  </div>
                </div>
              </div>

              {/* Progress & Result Box */}
              <div className="rounded-xl border border-slate-200/80 p-4 bg-white space-y-3">
                <div className="flex items-center justify-between">
                  <span className="font-bold text-slate-900">
                    Kết quả thu thập: {Number(session.progress?.likes || 0).toLocaleString("vi-VN")} Like ·{" "}
                    {Number(session.progress?.comments || 0).toLocaleString("vi-VN")} bình luận
                    <span className="ml-2 font-medium text-slate-500">
                      (đã quét xong {session.progress?.done || 0} / {session.progress?.target || 0} bài viết)
                    </span>
                  </span>
                  <span className="font-bold text-[#2563EB]">
                    {session.progress?.percentage || 0}%
                  </span>
                </div>
                <div className="h-2 w-full rounded-full bg-slate-100 overflow-hidden">
                  <div
                    className="h-full bg-[#2563EB] rounded-full transition-all"
                    style={{
                      width: `${session.progress?.percentage || 0}%`,
                    }}
                  />
                </div>
              </div>

              {/* Config Grid */}
              <div className="rounded-xl border border-slate-200/80 p-4 bg-white space-y-2.5">
                <h4 className="font-bold text-slate-900 pb-2 border-b border-slate-100">
                  Cấu hình tham số phiên quét
                </h4>
                <div className="grid grid-cols-2 gap-y-2 text-[11px]">
                  {Object.entries(session.config || {}).map(([key, val]) => (
                    <div key={key} className="flex flex-col">
                      <span className="text-slate-500">{CONFIG_LABELS[key] || key}</span>
                      <span className="font-semibold text-slate-800">
                        {typeof val === "boolean" ? (val ? "Bật" : "Tắt") : String(val)}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          {/* TAB 3: LOGS */}
          {currentTab === "logs" && (
            <div className="space-y-3">
              <div className="flex items-center justify-between pb-2 border-b border-slate-100">
                <span className="text-xs font-semibold text-slate-500">
                  Nhật ký thực thi đã lưu của phiên ({sessionLogs.length} dòng cuối):
                </span>
                <button
                  type="button"
                  onClick={() => {
                    navigator.clipboard.writeText(
                      sessionLogs.map((l) => `[${l.time || ""}] [${l.level || ""}] ${l.message || ""}`).join("\n")
                    );
                    toast.success("Đã copy nhật ký vào Clipboard!");
                  }}
                  className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#2563EB] hover:underline cursor-pointer"
                >
                  <Copy className="size-3" />
                  <span>Copy nhật ký</span>
                </button>
              </div>
              <div className="max-h-[380px] overflow-y-auto rounded-xl bg-[#0F172A] p-3 font-mono text-[11px] leading-5">
                {sessionLogs.length === 0 ? (
                  <p className="text-slate-400">Chưa có nhật ký cho phiên này.</p>
                ) : (
                  sessionLogs.map((line, idx) => (
                    <div key={idx} className="flex gap-2">
                      <span className="shrink-0 text-slate-500">{line.time || "--:--:--"}</span>
                      <span className={`break-words ${LOG_TONE[String(line.level || "").toUpperCase()] || "text-slate-300"}`}>
                        {line.message}
                      </span>
                    </div>
                  ))
                )}
              </div>
            </div>
          )}

          {/* TAB 2: SAMPLE RESULTS */}
          {currentTab === "results" && (
            <div className="space-y-3">
              <div className="flex items-center justify-between pb-2 border-b border-slate-100">
                <span className="text-xs font-semibold text-slate-500">
                  Các bài viết của phiên và số tương tác đã quét được:
                </span>
                <button
                  type="button"
                  onClick={() => {
                    navigator.clipboard.writeText(
                      JSON.stringify(session.sampleResults || [], null, 2)
                    );
                    toast.success("Đã copy danh sách bài viết vào Clipboard!");
                  }}
                  className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#2563EB] hover:underline cursor-pointer"
                >
                  <Copy className="size-3" />
                  <span>Copy danh sách</span>
                </button>
              </div>

              <div className="space-y-2 max-h-[380px] overflow-y-auto">
                {!session.sampleResults || session.sampleResults.length === 0 ? (
                  <div className="p-6 text-center text-slate-400">
                    Phiên này không lưu danh sách bài viết.
                  </div>
                ) : (
                  session.sampleResults.map((res, idx) => (
                    <div
                      key={idx}
                      className="p-3 rounded-lg border border-slate-200/80 bg-[#F8FAFC]/50 hover:bg-white transition-colors flex items-center justify-between"
                    >
                      <div className="flex flex-col min-w-0 pr-2">
                        <span className="font-bold text-slate-900 truncate">
                          {res.name || res.title || res.group_name}
                        </span>
                        <span className="text-[11px] text-slate-500">
                          {res.members ||
                            res.members_label ||
                            res.privacy ||
                            "—"}
                        </span>
                      </div>
                      {(res.url || res.href) && (
                        <a title="Mở trên Facebook"
                          href={res.url || res.href}
                          target="_blank"
                          rel="noreferrer"
                          className="size-7 rounded-md border border-slate-300 flex items-center justify-center text-slate-500 hover:text-blue-600 hover:bg-blue-50 transition-colors shrink-0 cursor-pointer"
                        >
                          <ExternalLink className="size-3.5" />
                        </a>
                      )}
                    </div>
                  ))
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>,
    document.body
  );
}
