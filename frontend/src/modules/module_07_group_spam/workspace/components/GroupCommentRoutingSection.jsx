"use client";

import React from "react";
import { Layers } from "lucide-react";
import { Input } from "@/components/ui/input";
import { SectionCard } from "../../shared/components";

const ROUTING_MODES = [
  {
    id: "balanced_rotation",
    title: "Luồng 1: Chia đều & Xoay vòng khung giờ",
    description: "Xáo trộn group 1 lần đầu ngày, chia đều cho các nick và tự đảo lô theo từng khung giờ.",
  },
  {
    id: "shared_dedupe",
    title: "Luồng 2: Chạy chung & Lọc trùng toàn cục",
    description: "Tất cả nick cùng quét toàn bộ group, tự khóa post_id để nick sau bỏ qua bài đã comment.",
  },
  {
    id: "recent_first",
    title: "Luồng 3: Săn bài mới ưu tiên thời gian",
    description: "Quét nhanh các group, chỉ comment tối đa 1 bài mới nhất trong giới hạn phút.",
  },
  {
    id: "paired_seeding",
    title: "Luồng 4: Seeding Chim mồi & Trả lời chéo",
    description: "Ghép cặp Nick Chim Chinh (comment mồi) và Nick Phụ (vào trả lời chéo sau độ trễ).",
  },
];

export default function GroupCommentRoutingSection({
  routingMode = "balanced_rotation",
  setRoutingMode,
  commentsPerGroup,
  setCommentsPerGroup,
  showCommentLimit = true,
  isLocked = false,
  stepNumber = "8",
  contentType = "comment",
}) {
  const actionLabel = contentType === "post" ? "đăng bài" : "bình luận";
  return (
    <SectionCard
      number={stepNumber}
      title={`Chế độ điều phối ${actionLabel} (4 Luồng)`}
      description="Chọn chiến lược phân bổ group, chống trùng bài viết hoặc seeding trả lời chéo."
      className="relative z-10"
    >
      <div className="grid gap-3 lg:grid-cols-2" role="group" aria-label={`Chiến lược điều phối ${actionLabel}`}>
        {ROUTING_MODES.map((mode) => {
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
              <span className={`block text-sm font-semibold ${selected ? "text-primary" : "text-slate-800"}`}>{mode.title}</span>
              <span className="mt-1 block text-xs leading-5 text-slate-500">{mode.description}</span>
            </button>
          );
        })}
      </div>

      {showCommentLimit && <label className="mt-4 block text-sm font-semibold text-slate-600 lg:w-[calc(50%_-_6px)]" htmlFor="group-comments-per-group">
        Số bài bình luận tối đa mỗi nhóm (posts_per_group)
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
