"use client";

import React from "react";
import {
  ChevronLeft,
  ChevronRight,
  Eye,
  FileText,
  Layers,
  Pause,
  Play,
  Pencil,
  RotateCcw,
  Square,
  Trash2,
  Users,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";

function formatDateTime(timeStr) {
  if (!timeStr) return "--/--/---- --:--";
  try {
    const dt = new Date(timeStr);
    if (Number.isNaN(dt.getTime())) return timeStr;
    return dt.toLocaleString("vi-VN", {
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    });
  } catch {
    return timeStr;
  }
}

const STATUS_STYLES = {
  RUNNING: { pill: "bg-blue-50 text-blue-700", dot: "bg-blue-500", label: "Đang chạy" },
  QUEUED: { pill: "bg-amber-50 text-amber-700", dot: "bg-amber-500", label: "Đang khởi động" },
  PAUSED: { pill: "bg-orange-50 text-orange-700", dot: "bg-orange-500", label: "Đang tạm dừng" },
  STOPPING: { pill: "bg-amber-50 text-amber-700", dot: "bg-amber-500", label: "Đang dừng" },
  SCHEDULED: { pill: "bg-violet-50 text-violet-700", dot: "bg-violet-500", label: "Đã lên lịch" },
  STOPPED: { pill: "bg-slate-100 text-slate-600", dot: "bg-slate-400", label: "Đã dừng" },
  CANCELLED: { pill: "bg-slate-100 text-slate-600", dot: "bg-slate-400", label: "Đã hủy" },
  PARTIAL: { pill: "bg-amber-50 text-amber-700", dot: "bg-amber-500", label: "Hoàn tất một phần" },
  COMPLETED: {
    pill: "bg-emerald-50 text-emerald-600",
    dot: "bg-emerald-500",
    label: "Thành công",
  },
  FAILED: {
    pill: "bg-rose-50 text-rose-600",
    dot: "bg-rose-500",
    label: "Thất bại",
  },
};

function StatusPill({ status }) {
  const normalized = String(status || "").toUpperCase();
  const style = STATUS_STYLES[normalized] || STATUS_STYLES.FAILED;
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-sm font-medium ${style.pill}`}>
      <span className={`size-1.5 rounded-full ${style.dot}`} />
      {style.label}
    </span>
  );
}

export default function CampaignTableSection({
  campaigns,
  paginatedCampaigns,
  loading,
  currentPage,
  totalPages,
  itemsPerPage,
  onPageChange,
  onView,
  onStart,
  onTogglePause,
  onStop,
  onEdit,
  onDelete,
  activeJob,
  busyCampaignId,
}) {
  const hasExecutingJob = Boolean(activeJob && ["QUEUED", "RUNNING", "PAUSED", "STOPPING"].includes(String(activeJob.status || "").toUpperCase()));
  return (
    <Card className="overflow-hidden rounded-xl border-slate-200 bg-white shadow-xs">
      <div className="overflow-x-auto">
      <Table>
        <TableHeader>
          <TableRow className="hover:bg-transparent">
            <TableHead className="w-[88px]">Mã</TableHead>
            <TableHead className="min-w-[200px]">Tên chiến dịch</TableHead>
            <TableHead>Loại</TableHead>
            <TableHead>Số tài khoản</TableHead>
            <TableHead>Lần chạy</TableHead>
            <TableHead>Ngày chạy</TableHead>
            <TableHead>Trạng thái</TableHead>
            <TableHead className="text-right">Thao tác</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {loading ? (
            Array.from({ length: 5 }, (_, idx) => (
              <TableRow key={`camp-skeleton-${idx}`}>
                <TableCell><Skeleton className="h-4 w-12" /></TableCell>
                <TableCell><Skeleton className="h-4 w-44" /></TableCell>
                <TableCell><Skeleton className="h-4 w-16" /></TableCell>
                <TableCell><Skeleton className="h-4 w-10" /></TableCell>
                <TableCell><Skeleton className="h-4 w-10" /></TableCell>
                <TableCell><Skeleton className="h-4 w-28" /></TableCell>
                <TableCell><Skeleton className="h-6 w-24 rounded-full" /></TableCell>
                <TableCell className="text-right">
                  <div className="inline-flex items-center justify-end gap-3">
                    <Skeleton className="size-5 rounded" />
                    <Skeleton className="size-5 rounded" />
                    <Skeleton className="size-5 rounded" />
                  </div>
                </TableCell>
              </TableRow>
            ))
          ) : campaigns.length === 0 ? (
            <TableRow>
              <TableCell colSpan={8} className="py-12 text-center">
                <div className="flex flex-col items-center justify-center">
                  <FileText className="size-10 text-slate-300" />
                  <p className="mt-3 text-sm font-semibold text-slate-700">
                    Không tìm thấy chiến dịch nào
                  </p>
                  <p className="mt-1 max-w-sm text-xs text-slate-400">
                    Chưa có chiến dịch nào được tạo và phát sinh lượt chạy, hoặc không khớp với bộ lọc hiện tại.
                  </p>
                </div>
              </TableCell>
            </TableRow>
          ) : (
            paginatedCampaigns.map((camp, index) => {
              const codeIndex = (currentPage - 1) * itemsPerPage + index + 1;
              const campaignCode = `CD${String(codeIndex).padStart(3, "0")}`;
              const liveJob = String(activeJob?.campaign_id || "") === String(camp.id) ? activeJob : null;
              const liveStatus = String(liveJob?.status || "").toUpperCase();
              const isRunning = liveStatus === "RUNNING";
              const isPaused = liveStatus === "PAUSED";
              const isLive = Boolean(liveJob && ["RUNNING", "PAUSED", "QUEUED", "STOPPING", "SCHEDULED"].includes(liveStatus));
              const busy = busyCampaignId === camp.id;

              return (
                <TableRow key={camp.id}>
                  <TableCell className="font-mono font-bold text-blue-600">
                    {campaignCode}
                  </TableCell>
                  <TableCell>
                    <span className="font-heading text-sm font-bold text-slate-900">
                      {camp.name}
                    </span>
                  </TableCell>
                  <TableCell className="capitalize">
                    {camp.action_type === "POST" ? "Đăng bài" : "Bình luận"}
                  </TableCell>
                  <TableCell className="whitespace-nowrap text-slate-600 ">
                    <strong className="text-slate-700 ">{camp.total_accounts_run}</strong>
                  </TableCell>
                  <TableCell className="whitespace-nowrap text-slate-600">
                    <span className="inline-flex items-center gap-1">
                      <b>    {camp.total_runs}</b>
                    </span>
                  </TableCell>
                  <TableCell className="whitespace-nowrap text-slate-600">
                    {formatDateTime(camp.last_run_at)}
                  </TableCell>
                  <TableCell className="whitespace-nowrap">
                    <StatusPill status={liveJob?.status || camp.status} />
                  </TableCell>
                  <TableCell className="text-right">
                    <div className="inline-flex items-center justify-end gap-1">
                      <Button type="button" variant="ghost" size="icon" onClick={() => onView(camp)} className="size-8 text-slate-500 hover:text-slate-900" aria-label="Xem chi tiết" title="Xem chi tiết">
                        <Eye className="size-4" />
                      </Button>
                      {isRunning || isPaused ? (
                        <Button type="button" variant="ghost" size="icon" disabled={busy} onClick={() => onTogglePause(camp, liveJob)} className={`size-8 ${isPaused ? "text-emerald-600 hover:text-emerald-700" : "text-amber-600 hover:text-amber-700"}`} aria-label={isPaused ? "Tiếp tục chiến dịch" : "Tạm dừng chiến dịch"} title={isPaused ? "Tiếp tục chiến dịch" : "Tạm dừng chiến dịch"}>
                          {isPaused ? <Play className="size-4" /> : <Pause className="size-4" />}
                        </Button>
                      ) : (
                        <Button type="button" variant="ghost" size="icon" disabled={busy || isLive || hasExecutingJob} onClick={() => onStart(camp)} className="size-8 text-blue-600 hover:text-blue-700" aria-label="Bắt đầu chiến dịch" title={hasExecutingJob ? "Một chiến dịch khác đang chạy" : "Bắt đầu chiến dịch"}>
                          {busy ? <RotateCcw className="size-4 animate-spin" /> : <Play className="size-4" />}
                        </Button>
                      )}
                      {isLive && liveStatus !== "STOPPING" && (
                        <Button type="button" variant="ghost" size="icon" disabled={busy} onClick={() => onStop(camp, liveJob)} className="size-8 text-rose-600 hover:text-rose-700" aria-label="Dừng hẳn chiến dịch" title="Dừng hẳn chiến dịch">
                          <Square className="size-4" />
                        </Button>
                      )}
                      <Button type="button" variant="ghost" size="icon" disabled={busy || isLive || hasExecutingJob} onClick={() => onEdit(camp)} className="size-8 text-slate-600 hover:text-slate-900" aria-label="Chỉnh sửa chiến dịch" title={hasExecutingJob ? "Dừng chiến dịch đang chạy trước khi chỉnh sửa" : "Chỉnh sửa chiến dịch"}>
                        <Pencil className="size-4" />
                      </Button>
                      <Button type="button" variant="ghost" size="icon" disabled={busy || isLive} onClick={() => onDelete(camp)} className="size-8 text-rose-500 hover:text-rose-700" aria-label="Xóa chiến dịch" title={isLive ? "Không thể xóa khi chiến dịch còn hoạt động" : "Xóa chiến dịch"}>
                        <Trash2 className="size-4" />
                      </Button>
                    </div>
                  </TableCell>
                </TableRow>
              );
            })
          )}
        </TableBody>
      </Table>
      </div>
      {campaigns.length > 0 && (
        <div className="flex flex-col items-center justify-between gap-4 border-t border-slate-100 px-4 py-3 sm:flex-row sm:px-5">
          <p className="text-xs text-slate-500">
            Hiển thị <strong className="text-slate-800">{(currentPage - 1) * itemsPerPage + 1}</strong> –{" "}
            <strong className="text-slate-800">
              {Math.min(currentPage * itemsPerPage, campaigns.length)}
            </strong>{" "}
            của <strong className="text-slate-800">{campaigns.length}</strong> chiến dịch
          </p>

          <div className="flex items-center gap-1.5">
            <Button
              type="button"
              variant="outline"
              size="icon"
              disabled={currentPage === 1}
              onClick={() => onPageChange(Math.max(1, currentPage - 1))}
              className="size-8 border-slate-200 text-slate-500 hover:bg-slate-50"
            >
              <ChevronLeft className="size-4" />
            </Button>

            {Array.from({ length: totalPages }).map((_, i) => {
              const pageNumber = i + 1;
              if (totalPages > 5 && pageNumber > 3 && pageNumber < totalPages) {
                if (pageNumber === 4) {
                  return (
                    <span key="ellipsis" className="px-1 text-xs text-slate-400">
                      ...
                    </span>
                  );
                }
                return null;
              }

              return (
                <Button
                  key={pageNumber}
                  type="button"
                  variant={currentPage === pageNumber ? "default" : "outline"}
                  size="sm"
                  onClick={() => onPageChange(pageNumber)}
                  className={`size-8 p-0 text-xs font-semibold ${currentPage === pageNumber
                    ? "bg-blue-600 text-white hover:bg-blue-700"
                    : "border-slate-200 text-slate-600 hover:bg-slate-50"
                    }`}
                >
                  {pageNumber}
                </Button>
              );
            })}

            <Button
              type="button"
              variant="outline"
              size="icon"
              disabled={currentPage === totalPages}
              onClick={() => onPageChange(Math.min(totalPages, currentPage + 1))}
              className="size-8 border-slate-200 text-slate-500 hover:bg-slate-50"
            >
              <ChevronRight className="size-4" />
            </Button>
          </div>
        </div>
      )}
    </Card>
  );
}
