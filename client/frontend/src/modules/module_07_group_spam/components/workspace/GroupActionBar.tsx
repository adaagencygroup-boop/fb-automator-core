"use client";
import React from "react";
import { Check, Info, Pause, Play, Save, Square, PlusCircle } from "lucide-react";
import { Card as SharedCard } from "@/components/ui/card";
import { Button as SharedButton } from "@/components/ui/button";
const Card = SharedCard as any;
const Button = SharedButton as any;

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
    <Card className="sticky bottom-0 z-20 flex flex-col items-stretch justify-between gap-3 border-slate-200 bg-white/95 px-4 py-3 shadow-[0_-8px_24px_rgba(15,23,42,0.08)] backdrop-blur sm:px-5 xl:flex-row xl:items-center">
      <div className="flex min-w-0 items-center gap-3">
        <span className={`flex size-8 shrink-0 items-center justify-center rounded-full ${isActive ? "bg-blue-50 text-primary" : "bg-emerald-50 text-emerald-600"}`}>
          {isActive ? <Info size={18} /> : <Check size={18} />}
        </span>
        <div className="min-w-0">
          <p className="text-sm font-semibold text-slate-700">{statusLabel}</p>
          <p className="text-xs text-slate-500">{runState === "idle" ? "Hệ thống sẽ thông báo các bước còn thiếu khi bạn nhấn Bắt đầu." : "Theo dõi tiến trình trong nhật ký hoạt động."}</p>
        </div>
      </div>
      <div className="grid w-full min-w-0 grid-cols-2 gap-2 sm:flex sm:flex-wrap sm:gap-3 xl:w-auto xl:shrink-0">
        {runState === "pending" && typeof onCreateAnother === "function" && (
          <Button
            type="button"
            variant="outline"
            onClick={onCreateAnother}
            className="col-span-2 h-auto min-h-10 min-w-0 gap-2 whitespace-normal px-3 py-2 text-sm sm:min-h-9 sm:flex-none sm:whitespace-nowrap"
          >
            <PlusCircle className="size-4 shrink-0" /> <span>Tạo chiến dịch khác</span>
          </Button>
        )}
        <Button
          type="button"
          variant="destructive"
          disabled={runState === "idle"}
          onClick={onStop}
          className="h-auto min-h-10 min-w-0 gap-2 whitespace-normal px-3 py-2 text-sm sm:min-h-9 sm:flex-none sm:whitespace-nowrap"
        >
          <Square className="size-4 shrink-0 fill-current" /> <span>{stopLabel}</span>
        </Button>
        <Button type="button" variant="outline" disabled={!['running', 'paused'].includes(runState)} onClick={onPause} className="h-auto min-h-10 min-w-0 gap-2 whitespace-normal border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-700 hover:bg-amber-100 sm:min-h-9 sm:flex-none sm:whitespace-nowrap">
          {isPaused ? <Play className="size-4 shrink-0" /> : <Pause className="size-4 shrink-0" />}<span>{isPaused ? "Tiếp tục" : "Tạm dừng"}</span>
        </Button>
        <Button type="button" variant="outline" disabled={isSaving} onClick={onSave} className="h-auto min-h-10 min-w-0 gap-2 whitespace-normal border-blue-200 bg-blue-50 px-3 py-2 text-sm text-blue-700 hover:bg-blue-100 sm:min-h-9 sm:flex-none sm:whitespace-nowrap">
          <Save className="size-4 shrink-0" /><span>{isSaving ? "Đang lưu..." : "Lưu chiến dịch"}</span>
        </Button>
        <Button
          type="button"
          variant="success"
          disabled={!canStart}
          onClick={onStart}
          className="h-auto min-h-10 min-w-0 gap-2 whitespace-normal px-3 py-2 text-sm sm:min-h-9 sm:flex-none sm:whitespace-nowrap"
        >
          <Play className="size-4 shrink-0 fill-current" /> <span>{isComment ? "Bắt đầu bình luận" : "Bắt đầu đăng bài"}</span>
        </Button>
      </div>
    </Card>
  );
}