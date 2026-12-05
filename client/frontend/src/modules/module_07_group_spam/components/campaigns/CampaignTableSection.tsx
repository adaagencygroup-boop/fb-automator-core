"use client";
import React, { useMemo, useState } from "react";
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
import { Button as SharedButton } from "@/components/ui/button";
import { Card as SharedCard } from "@/components/ui/card";
import { Skeleton as SharedSkeleton } from "@/components/ui/skeleton";
import { Table as SharedTable, TableBody as SharedTableBody, TableCell as SharedTableCell, TableHead as SharedTableHead, TableHeader as SharedTableHeader, TableRow as SharedTableRow } from "@/components/ui/table";
const Button = SharedButton as any;
const Card = SharedCard as any;
const Skeleton = SharedSkeleton as any;
const Table = SharedTable as any;
const TableBody = SharedTableBody as any;
const TableCell = SharedTableCell as any;
const TableHead = SharedTableHead as any;
const TableHeader = SharedTableHeader as any;
const TableRow = SharedTableRow as any;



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
  DRAFT: { pill: "bg-slate-100 text-slate-600", dot: "bg-slate-400", label: "Bản nháp" },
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
  activeJobs = [],
  busyCampaignIds = new Set(),
  onBulkStart,
  onBulkPause,
  onBulkResume,
  onBulkStop,
  bulkCounts,
}) {
  const [selectedIds, setSelectedIds] = useState(() => new Set());
  const visibleIds = paginatedCampaigns.map((campaign) => String(campaign.id));
  const selectedCampaigns = useMemo(
    () => selectedIds.size ? campaigns.filter((campaign) => selectedIds.has(String(campaign.id))) : campaigns,
    [campaigns, selectedIds],
  );
  const selectedLiveJobs = activeJobs.filter((job) => selectedCampaigns.some((campaign) => String(campaign.id) === String(job.campaign_id)));
  const actionCounts = {
    start: Math.min(bulkCounts?.capacity || 0, selectedCampaigns.filter((campaign) => !activeJobs.some((job) => String(job.campaign_id) === String(campaign.id))).length),
    pause: selectedLiveJobs.filter((job) => String(job.status).toUpperCase() === "RUNNING").length,
    resume: selectedLiveJobs.filter((job) => String(job.status).toUpperCase() === "PAUSED").length,
    stop: selectedLiveJobs.filter((job) => ["QUEUED", "RUNNING", "PAUSED", "SCHEDULED"].includes(String(job.status).toUpperCase())).length,
  };
  const togglePageSelection = (checked) => setSelectedIds((current) => {
    const next = new Set(current);
    visibleIds.forEach((id) => checked ? next.add(id) : next.delete(id));
    return next;
  });
  const toggleCampaignSelection = (id, checked) => setSelectedIds((current) => {
    const next = new Set(current);
    if (checked) next.add(String(id));
    else next.delete(String(id));
    return next;
  });
  const hasExecutingJob = activeJobs.filter((job) => ["QUEUED", "RUNNING", "PAUSED", "STOPPING"].includes(String(job.status || "").toUpperCase())).length >= 3;
  return (
    <Card className="overflow-hidden rounded-xl border-slate-200 bg-white shadow-xs">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 bg-white px-4 py-3 sm:px-5">
        <p className="text-sm font-medium text-slate-600">Thao tác hàng loạt trên {selectedIds.size ? <><strong className="text-slate-700">{selectedIds.size}</strong> chiến dịch đã chọn</> : <>tất cả <strong className="text-slate-700">{campaigns.length}</strong> chiến dịch</>}</p>
        <div className="flex flex-wrap items-center gap-2">
          <Button type="button" size="sm" variant="success" disabled={!actionCounts.start || loading || busyCampaignIds.size > 0} onClick={() => onBulkStart(selectedCampaigns)} className="h-8 gap-1.5 px-3 text-xs">
            <Play className="size-3.5 fill-current" /> Chạy tất cả ({actionCounts.start})
          </Button>
          <Button type="button" size="sm" variant="outline" disabled={!actionCounts.pause || busyCampaignIds.size > 0} onClick={() => onBulkPause(selectedCampaigns)} className="h-8 gap-1.5 border-amber-200 bg-amber-50 px-3 text-xs text-amber-700 hover:bg-amber-100">
            <Pause className="size-3.5" /> Tạm dừng tất cả ({actionCounts.pause})
          </Button>
          <Button type="button" size="sm" variant="outline" disabled={!actionCounts.resume || busyCampaignIds.size > 0} onClick={() => onBulkResume(selectedCampaigns)} className="h-8 gap-1.5 border-blue-200 bg-blue-50 px-3 text-xs text-blue-700 hover:bg-blue-100">
            <RotateCcw className="size-3.5" /> Tiếp tục tất cả ({actionCounts.resume})
          </Button>
          <Button type="button" size="sm" variant="outline" disabled={!actionCounts.stop || busyCampaignIds.size > 0} onClick={() => onBulkStop(selectedCampaigns)} className="h-8 gap-1.5 border-rose-200 bg-rose-50 px-3 text-xs text-rose-700 hover:bg-rose-100">
            <Square className="size-3.5 fill-current" /> Dừng tất cả ({actionCounts.stop})
          </Button>
        </div>
      </div>
      <div className="overflow-x-auto">
      <Table className="min-w-[1180px] text-sm [&_td]:py-3 [&_th]:px-3">
        <TableHeader>
          <TableRow className="bg-slate-50/80 hover:bg-slate-50/80">
            <TableHead className="w-10 px-3"><input type="checkbox" aria-label="Chọn chiến dịch trong trang" checked={visibleIds.length > 0 && visibleIds.every((id) => selectedIds.has(id))} onChange={(event) => togglePageSelection(event.target.checked)} className="size-4 rounded border-slate-300 accent-blue-600" /></TableHead>
            <TableHead className="w-20">Mã</TableHead>
            <TableHead className="min-w-[220px]">Tên chiến dịch</TableHead>
            <TableHead className="min-w-[110px]">Loại</TableHead>
            <TableHead className="min-w-[125px]">Số tài khoản</TableHead>
            <TableHead className="min-w-[95px]">Lần chạy</TableHead>
            <TableHead className="min-w-[180px]">Ngày chạy</TableHead>
            <TableHead className="min-w-[140px]">Trạng thái</TableHead>
            <TableHead className="min-w-[180px] text-right">Thao tác</TableHead>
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
              <TableCell colSpan={9} className="py-12 text-center">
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
              const liveJob = activeJobs.find((job) => String(job.campaign_id || "") === String(camp.id)) || null;
              const liveStatus = String(liveJob?.status || "").toUpperCase();
              const isRunning = liveStatus === "RUNNING";
              const isPaused = liveStatus === "PAUSED";
              const isLive = Boolean(liveJob && ["RUNNING", "PAUSED", "QUEUED", "STOPPING", "SCHEDULED"].includes(liveStatus));
              const busy = busyCampaignIds.has(String(camp.id));
              return (
                <TableRow key={camp.id}>
                  <TableCell className="px-3"><input type="checkbox" aria-label={`Chọn chiến dịch ${camp.name}`} checked={selectedIds.has(String(camp.id))} onChange={(event) => toggleCampaignSelection(camp.id, event.target.checked)} className="size-4 rounded border-slate-300 accent-blue-600" /></TableCell>
                  <TableCell className="whitespace-nowrap font-medium text-slate-700 tabular-nums">
                    {campaignCode}
                  </TableCell>
                  <TableCell>
                    <span className="block max-w-[320px] truncate text-sm font-medium text-slate-700" title={camp.name}>
                      {camp.name}
                    </span>
                  </TableCell>
                  <TableCell className="whitespace-nowrap text-sm text-slate-700">
                    {camp.action_type === "POST" ? "Đăng bài" : "Bình luận"}
                  </TableCell>
                  <TableCell className="whitespace-nowrap font-medium text-slate-700 tabular-nums">
                    {camp.total_accounts_run}
                  </TableCell>
                  <TableCell className="whitespace-nowrap font-medium text-slate-700 tabular-nums">
                    {camp.total_runs}
                  </TableCell>
                  <TableCell className="whitespace-nowrap text-sm text-slate-700 tabular-nums">
                    {formatDateTime(camp.last_run_at)}
                  </TableCell>
                  <TableCell className="whitespace-nowrap">
                    <StatusPill status={liveJob?.status || camp.status} />
                  </TableCell>
                  <TableCell className="text-right">
                    <div className="inline-flex items-center justify-end gap-1">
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
                      <Button type="button" variant="ghost" size="icon" onClick={() => onView(camp)} className="size-8 text-slate-500 hover:text-slate-900" aria-label="Xem chi tiết" title="Xem chi tiết">
                        <Eye className="size-4" />
                      </Button>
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