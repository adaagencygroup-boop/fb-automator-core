"use client";

import React from "react";
import { Check, Info, Pause, Play, Save, Square, PlusCircle } from "lucide-react";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";

export default function GroupActionBar({
  runState = "idle",
  canStart = false,
  onStart,
  onStop,
  onPause,
  onSave,
  isPaused = false,
  isSaving = false,
  onCreateAnother,
  contentType = "post",
}) {
  const isComment = contentType === "comment";
  const isActive = ["pending", "starting", "running", "paused", "stopping"].includes(runState);
  const statusLabel = runState === "pending" ? "Chiến dịch đang chờ đến giờ chạy" : runState === "starting" ? "Đang khởi động chiến dịch" : runState === "running" ? "Chiến dịch đang chạy" : runState === "paused" ? "Chiến dịch đang tạm dừng" : runState === "stopping" ? "Đang dừng chiến dịch" : "Bắt đầu khi bạn đã nhập đủ thông tin";
  const stopLabel = runState === "pending" ? "Hủy lịch hẹn" : "Dừng hẳn";
  return (
    <Card className="sticky bottom-0 z-20 flex flex-col items-stretch justify-between gap-3 border-slate-200 bg-white/95 px-4 py-3 shadow-[0_-8px_24px_rgba(15,23,42,0.08)] backdrop-blur sm:flex-row sm:items-center sm:px-5">
      <div className="flex items-center gap-3">
        <span className={`flex size-8 shrink-0 items-center justify-center rounded-full ${isActive ? "bg-blue-50 text-primary" : "bg-emerald-50 text-emerald-600"}`}>
          {isActive ? <Info size={18} /> : <Check size={18} />}
        </span>
        <div>
          <p className="text-sm font-semibold text-slate-700">{statusLabel}</p>
          <p className="text-xs text-slate-500">{runState === "idle" ? "Hệ thống sẽ thông báo các bước còn thiếu khi bạn nhấn Bắt đầu." : "Theo dõi tiến trình trong nhật ký hoạt động."}</p>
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
        <Button type="button" variant="outline" disabled={!['running', 'paused'].includes(runState)} onClick={onPause} className="flex-1 border-amber-200 bg-amber-50 px-3 text-xs text-amber-700 hover:bg-amber-100 sm:flex-none sm:text-sm">
          {isPaused ? <Play className="mr-2" size={16} /> : <Pause className="mr-2" size={16} />}{isPaused ? "Tiếp tục" : "Tạm dừng"}
        </Button>
        <Button type="button" variant="outline" disabled={isSaving} onClick={onSave} className="flex-1 border-blue-200 bg-blue-50 px-3 text-xs text-blue-700 hover:bg-blue-100 sm:flex-none sm:text-sm">
          <Save className="mr-2" size={16} />{isSaving ? "Đang lưu..." : "Lưu chiến dịch"}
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
