"use client";

import React from "react";
import { Layers } from "lucide-react";
import { Input } from "@/components/ui/input";
import { SectionCard } from "../../shared/components";

export const COMMENT_ROUTING_MODES = [
  {
    id: "balanced_rotation",
    title: "Luồng 1: Chia đều & Xoay vòng khung giờ",
    description: "Xáo trộn group đầu ngày, chia đều phần dư và xoay vòng lô nhóm ở các khung giờ tiếp theo.",
  },
  {
    id: "shared_dedupe",
    title: "Luồng 2: Chạy chung & Lọc trùng toàn cục",
    description: "Mỗi nick quét toàn bộ group theo thứ tự riêng; bỏ qua bài đang hoặc đã được nick khác bình luận.",
  },
  {
    id: "recent_first",
    title: "Luồng 3: Săn bài viết mới đăng (Ưu tiên tốc độ phủ)",
    description: "Chia nhau quét nhóm, bình luận đúng 1 bài mới nhất trong giới hạn phút rồi chuyển nhóm.",
  },
];

export default function GroupCommentRoutingSection({
  routingMode = "balanced_rotation",
  setRoutingMode,
  commentsPerGroup,
  setCommentsPerGroup,
  recentPostMinutes = "30",
  setRecentPostMinutes,
  showCommentLimit = true,
  isLocked = false,
  stepNumber = "8",
  contentType = "comment",
}) {
  const actionLabel = contentType === "post" ? "đăng bài" : "bình luận";
  const modes = contentType === "post" ? COMMENT_ROUTING_MODES.slice(0, 2) : COMMENT_ROUTING_MODES;
  const isRecent = routingMode === "recent_first";
  return (
    <SectionCard
      number={stepNumber}
      title={`Chế độ điều phối ${actionLabel} (${modes.length} Luồng)`}
      description={contentType === "post"
        ? "Chia đều nhóm giữa các tài khoản hoặc cho mỗi tài khoản chạy toàn bộ nhóm đã chọn."
        : "Chọn chiến lược chia nhóm, lọc trùng bài viết và ưu tiên bài mới."}
      className="relative z-10"
    >
      <div className="grid gap-3 lg:grid-cols-2" role="group" aria-label={`Chiến lược điều phối ${actionLabel}`}>
        {modes.map((mode) => {
          const postMode = contentType === "post" ? {
            balanced_rotation: {
              title: "Luồng 1: Chia đều & xoay vòng khung giờ",
              description: "Chia đều nhóm cho các tài khoản; ở khung giờ sau, các tài khoản lần lượt nhận lô nhóm kế tiếp.",
            },
            shared_dedupe: {
              title: "Luồng 2: Mỗi tài khoản chạy toàn bộ nhóm",
              description: "Mỗi tài khoản đăng vào toàn bộ nhóm đã chọn theo thứ tự riêng.",
            },
          }[mode.id] : null;
          const selected = routingMode === mode.id;
          return (
            <button
              key={mode.id}
              type="button"
              aria-pressed={selected}
              disabled={isLocked}
              onClick={() => setRoutingMode(mode.id)}
              className={`min-h-[72px] rounded-lg border px-3 py-2.5 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/40 disabled:cursor-not-allowed disabled:opacity-60 ${
                selected
                  ? "border-primary bg-blue-50/70 shadow-sm"
                  : "border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50"
              }`}
            >
              <span className={`block text-sm font-semibold ${selected ? "text-primary" : "text-slate-800"}`}>{postMode?.title || mode.title}</span>
              <span className="mt-1 block text-xs leading-5 text-slate-500">{postMode?.description || mode.description}</span>
            </button>
          );
        })}
      </div>

      {showCommentLimit && isRecent && (
        <div className="mt-4 grid gap-3 lg:grid-cols-2">
          <label className="block text-sm font-semibold text-slate-600" htmlFor="group-recent-post-minutes">
            Chỉ lấy bài đăng trong vòng (phút)
            <Input
              id="group-recent-post-minutes"
              type="number"
              min="1"
              max="1440"
              value={recentPostMinutes}
              onChange={(event) => setRecentPostMinutes(event.target.value)}
              onBlur={() => setRecentPostMinutes(String(Math.min(1440, Math.max(1, Math.trunc(Number(recentPostMinutes) || 30)))))}
              disabled={isLocked}
              className="mt-1.5 h-9 bg-white text-sm"
            />
          </label>
          <p className="self-end rounded-lg border border-blue-100 bg-blue-50/50 px-3 py-2 text-xs leading-5 text-slate-600">
            Mỗi nhóm chỉ bình luận 1 bài mới nhất. Bỏ qua nhóm không có bài hợp lệ hoặc không xác định được thời gian đăng.
          </p>
        </div>
      )}
      {showCommentLimit && !isRecent && <label className="mt-4 block text-sm font-semibold text-slate-600 lg:w-[calc(50%_-_6px)]" htmlFor="group-comments-per-group">
        {routingMode === "shared_dedupe" ? "Số bài bình luận tối đa mỗi nhóm / tài khoản" : "Số bài bình luận tối đa mỗi nhóm"}
        <span className="relative mt-1.5 block">
          <Layers className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-slate-400" aria-hidden="true" />
          <Input
            id="group-comments-per-group"
            type="number"
            min="1"
            max="20"
            value={commentsPerGroup}
            onChange={(event) => setCommentsPerGroup(event.target.value)}
            onBlur={() => setCommentsPerGroup(String(Math.min(20, Math.max(1, Math.trunc(Number(commentsPerGroup) || 1)))))}
            disabled={isLocked}
            className="h-9 bg-white pl-9 text-sm"
          />
        </span>
      </label>}
    </SectionCard>
  );
}
