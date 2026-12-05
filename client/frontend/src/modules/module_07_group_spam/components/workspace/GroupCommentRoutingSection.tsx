"use client";
import React from "react";
import { Layers } from "lucide-react";
import { Input as SharedInput } from "@/components/ui/input";
const Input = SharedInput as any;
import { SectionCard } from "../common";
export const COMMENT_ROUTING_MODES = [
  {
    id: "balanced_rotation",
    title: "Chế độ 1: Chia đều và xoay vòng theo khung giờ",
    description: "Xáo trộn danh sách nhóm rồi chia đều cho các tài khoản; sang khung giờ tiếp theo, các tài khoản lần lượt đổi sang phần nhóm kế tiếp.",
  },
  {
    id: "shared_dedupe",
    title: "Chế độ 2: Chạy toàn bộ nhóm và tránh trùng bài",
    description: "Mỗi tài khoản duyệt toàn bộ danh sách nhóm theo thứ tự riêng; tự động bỏ qua bài viết đã có tài khoản khác bình luận.",
  },
  {
    id: "recent_first",
    title: "Chế độ 3: Ưu tiên bài viết mới đăng gần đây",
    description: "Các tài khoản chia nhau quét nhóm, chỉ bình luận một bài viết mới nhất trong khoảng thời gian đã chọn rồi chuyển sang nhóm khác.",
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
      title={`Cách phân bổ nhóm để ${actionLabel} (${modes.length} chế độ)`}
      description={contentType === "post"
        ? "Chọn giữa việc chia đều nhóm cho các tài khoản hoặc để mỗi tài khoản đăng hết toàn bộ nhóm đã chọn."
        : "Chọn cách phân bổ danh sách nhóm giữa các tài khoản, tránh trùng lặp bình luận hoặc ưu tiên bài viết mới."}
      className="relative z-10"
    >
      <div className="grid gap-3 lg:grid-cols-2" role="group" aria-label={`Cách phân bổ nhóm để ${actionLabel}`}>
        {modes.map((mode) => {
          const postMode = contentType === "post" ? {
            balanced_rotation: {
              title: "Chế độ 1: Chia đều và xoay vòng theo khung giờ",
              description: "Chia đều danh sách nhóm cho các tài khoản; nếu hẹn nhiều khung giờ, các tài khoản sẽ luân phiên nhận phần nhóm tiếp theo.",
            },
            shared_dedupe: {
              title: "Chế độ 2: Mỗi tài khoản đăng vào toàn bộ nhóm",
              description: "Mỗi tài khoản sẽ tự đăng bài lần lượt vào tất cả các nhóm đã chọn theo thứ tự ngẫu nhiên.",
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
        {routingMode === "shared_dedupe" ? "Số bài viết bình luận tối đa cho mỗi nhóm trên từng tài khoản" : "Số bài viết bình luận tối đa ở mỗi nhóm"}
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
