"use client";

import React from "react";
import { Info, Square, Play, PlusCircle } from "lucide-react";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";

export default function GroupActionBar({
  runState = "idle",
  canStart = false,
  onStart,
  onStop,
  onCreateAnother,
  contentType = "post",
}) {
  const isComment = contentType === "comment";
  const statusLabel = runState === "pending" ? "Chiến dịch đang chờ đến giờ chạy" : runState === "starting" ? "Đang khởi động chiến dịch" : runState === "running" ? "Chiến dịch đang chạy" : "Kiểm tra cấu hình chiến dịch";
  const stopLabel = runState === "pending" ? "Hủy lịch hẹn" : isComment ? "Dừng bình luận" : "Dừng đăng bài";
  return (
    <Card className="sticky bottom-0 z-20 flex flex-col items-stretch justify-between gap-4 border-slate-200 bg-white/95 px-4 py-4 shadow-[0_-8px_24px_rgba(15,23,42,0.08)] backdrop-blur sm:flex-row sm:items-center sm:px-6">
      <div className="flex items-center gap-3">
        <span className="flex size-9 shrink-0 items-center justify-center rounded-full bg-blue-50 text-primary">
          <Info size={20} />
        </span>
        <div>
          <p className="text-sm font-semibold text-slate-700">{statusLabel}</p>
          <p className="text-xs text-slate-500">{runState === "idle" ? "Nhấn bắt đầu để kiểm tra thông tin và chạy chiến dịch." : "Theo dõi tiến trình trong nhật ký hoạt động."}</p>
        </div>
      </div>
      <div className="flex w-full flex-wrap gap-2 sm:w-auto sm:gap-3">
        {runState === "pending" && typeof onCreateAnother === "function" && (
          <Button
            type="button"
            variant="outline"
            onClick={onCreateAnother}
            className="flex-1 px-3 text-xs sm:flex-none sm:text-sm"
          >
            <PlusCircle className="mr-2" size={16} /> Tạo chiến dịch khác
          </Button>
        )}
        <Button
          type="button"
          variant="destructive"
          disabled={runState === "idle"}
          onClick={onStop}
          className="flex-1 px-3 text-xs sm:flex-none sm:text-sm"
        >
          <Square className="mr-2 fill-current" size={16} /> {stopLabel}
        </Button>
        <Button
          type="button"
          variant="success"
          disabled={!canStart}
          onClick={onStart}
          className="flex-1 px-3 text-xs sm:flex-none sm:text-sm"
        >
          <Play className="mr-2 fill-current" size={16} /> {isComment ? "Bắt đầu bình luận" : "Bắt đầu đăng bài"}
        </Button>
      </div>
    </Card>
  );
}
