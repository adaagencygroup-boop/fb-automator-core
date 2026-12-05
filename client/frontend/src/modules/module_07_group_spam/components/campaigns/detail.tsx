"use client";
import React, { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useRouter, useParams, useSearchParams } from "next/navigation";
import { ArrowLeft, Copy, ExternalLink, FileText, Pencil, RotateCcw } from "lucide-react";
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



import { toast } from "@/lib/toast";
import { PageHeader } from "../common";
import { groupCampaignRerunConfigQueryOptions, useGroupCampaignDetails, useOpenGroupHistoryRecord } from "../../queries/queries";
import QueryFeedback from "../QueryFeedback";
const RESULT_STYLES = {
  SUCCESS: { label: "Thành công", className: "bg-emerald-50 text-emerald-700" },
  PENDING_APPROVAL: { label: "Chờ duyệt", className: "bg-amber-50 text-amber-700" },
  SKIPPED: { label: "Đã bỏ qua", className: "bg-slate-100 text-slate-600" },
  CANCELLED: { label: "Đã hủy", className: "bg-slate-100 text-slate-600" },
  FAILED: { label: "Thất bại", className: "bg-rose-50 text-rose-700" },
};
function formatDateTime(value) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleString("vi-VN", {
    day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit",
  });
}
function resultTarget(item, actionType) {
  const isComment = String(item.action_type || actionType || "").toUpperCase() === "COMMENT";
  const hasPermalink = Boolean(item.has_permalink ?? /\/(?:posts|permalink)\/|story_fbid=|\/share\/[pv]\//i.test(item.result_url || ""));
  return {
    url: item.result_url || item.group_url,
    label: hasPermalink ? (isComment ? "Mở bình luận" : "Mở bài đăng") : "Mở nhóm",
  };
}
function CampaignDetailContent({ campaignId, onBack }: { campaignId: string | number; onBack?: () => void }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const detailQuery = useGroupCampaignDetails(campaignId, Boolean(campaignId));
  const openRecordMutation = useOpenGroupHistoryRecord();
  const campaign = detailQuery.data?.campaign || null;
  const details = detailQuery.data?.details || [];
  const [editLoading, setEditLoading] = useState(false);
  const [openingItemId, setOpeningItemId] = useState(null);
  const accountCount = new Set(details.map((item) => item.account_uid).filter(Boolean)).size;
  const handleBack = () => {
    if (onBack) return onBack();
    try {
      const storedReturn = JSON.parse(sessionStorage.getItem("module07-campaign-list-return") || "null");
      if (storedReturn?.campaignId === String(campaignId) && Date.now() - storedReturn.savedAt < 30 * 60 * 1000) {
        sessionStorage.removeItem("module07-campaign-list-return");
        router.back();
        return;
      }
    } catch {
    }
    router.push("/groups/campaigns");
  };
  const handleCopyUid = async (uid) => {
    if (!uid) return;
    try {
      await navigator.clipboard.writeText(uid);
      toast.success("Đã sao chép mã tài khoản.", "ĐÃ SAO CHÉP");
    } catch {
      toast.error("Không thể sao chép mã tài khoản. Vui lòng thử lại.", "LỖI SAO CHÉP");
    }
  };
  const handleOpenItem = async (item) => {
    if (!item?.id || openingItemId) return;
    setOpeningItemId(item.id);
    try {
      const response = await openRecordMutation.mutateAsync(item.id);
      toast.success(response?.message || `Đang mở kết quả bằng trình duyệt của tài khoản ${item.account_uid}.`, "ĐANG MỞ TRÌNH DUYỆT");
    } catch (error) {
      toast.error(error.message || "Không thể mở kết quả bằng trình duyệt của tài khoản.", "LỖI MỞ KẾT QUẢ");
    } finally {
      setOpeningItemId(null);
    }
  };
  const handleEdit = async () => {
    if (!campaign || editLoading) return;
    setEditLoading(true);
    try {
      const config = await queryClient.fetchQuery(groupCampaignRerunConfigQueryOptions(campaign.id));
      const savedThreads = config?.config?.settings?.threads;
      if (savedThreads === null || savedThreads === undefined || savedThreads === "" ||
          !Number.isInteger(Number(savedThreads)) || Number(savedThreads) < 1 || Number(savedThreads) > 10 ||
          typeof config?.config?.settings?.headless !== "boolean") {
        throw new Error("Cấu hình lượt chạy thiếu số luồng hoặc trạng thái trình duyệt. Không thể mở lại chính xác.");
      }
      sessionStorage.setItem("fb_rerun_campaign", JSON.stringify(config));
      router.push(campaign.action_type === "COMMENT" ? "/groups/comment" : "/groups/post");
    } catch (error) {
      toast.error(error.message || "Không thể mở cấu hình chiến dịch.", "LỖI CHỈNH SỬA");
    } finally {
      setEditLoading(false);
    }
  };
  return (
    <div className="space-y-3">
      <PageHeader
        heading={campaign?.name || "Chi tiết chiến dịch"}
        desc={campaign?.description || "Xem kết quả thực hiện theo từng tài khoản và nhóm Facebook."}
        action={(
          <div className="flex flex-wrap items-center gap-2">
            <Button type="button" variant="outline" size="sm" onClick={handleBack} className="gap-2">
              <ArrowLeft className="size-4" /> Danh sách chiến dịch
            </Button>
            {campaign && (
              <Button type="button" size="sm" onClick={handleEdit} disabled={editLoading} className="gap-2">
                {editLoading ? <RotateCcw className="size-4 animate-spin" /> : <Pencil className="size-4" />}
                {editLoading ? "Đang mở cấu hình..." : "Chỉnh sửa chiến dịch"}
              </Button>
            )}
          </div>
        )}
      />
      {!campaignId ? (
        <Card className="rounded-xl border-slate-200 bg-white p-8 text-center shadow-xs">
          <FileText className="mx-auto size-10 text-slate-300" />
          <h2 className="mt-3 text-sm font-semibold text-slate-700">Chưa chọn chiến dịch</h2>
          <p className="mt-1 text-sm text-slate-500">Mở một chiến dịch từ danh sách để xem kết quả.</p>
        </Card>
      ) : detailQuery.isLoading ? (
        <Card aria-label="Đang tải chi tiết chiến dịch" aria-busy="true" className="space-y-4 rounded-xl border-slate-200 bg-white p-5 shadow-xs">
          <Skeleton className="h-5 w-44" />
          {[1, 2, 3, 4].map((row) => <Skeleton key={row} className="h-14 w-full" />)}
        </Card>
      ) : !campaign ? (
        detailQuery.isError ? <QueryFeedback query={detailQuery} label="chi tiết chiến dịch" /> : (
          <Card className="rounded-xl border-slate-200 bg-white p-8 text-center shadow-xs">
            <FileText className="mx-auto size-10 text-slate-300" />
            <h2 className="mt-3 text-sm font-semibold text-slate-700">Không tìm thấy chiến dịch</h2>
            <p className="mt-1 text-sm text-slate-500">Chiến dịch có thể đã bị xóa hoặc không còn khả dụng.</p>
          </Card>
        )
      ) : (
        <>
          <Card className="grid gap-4 rounded-xl border-slate-200 bg-white p-4 shadow-xs sm:grid-cols-3 sm:p-5">
            <div><p className="text-xs text-slate-500">Loại chiến dịch</p><p className="mt-1 text-sm font-semibold text-slate-800">{campaign.action_type === "COMMENT" ? "Bình luận" : "Đăng bài"}</p></div>
            <div><p className="text-xs text-slate-500">Lượt chạy gần nhất</p><p className="mt-1 text-sm font-semibold text-slate-800">{formatDateTime(campaign.last_run_at || campaign.created_at)}</p></div>
            <div><p className="text-xs text-slate-500">Dữ liệu đã lưu</p><p className="mt-1 text-sm font-semibold text-slate-800">{accountCount} tài khoản · {details.length} kết quả</p></div>
          </Card>
          <QueryFeedback query={detailQuery} label="chi tiết chiến dịch" />
          <Card className="overflow-hidden rounded-xl border-slate-200 bg-white shadow-xs">
            <div className="border-b border-slate-100 px-4 py-4 sm:px-5">
              <h2 className="text-sm font-semibold text-slate-800">Kết quả thực hiện</h2>
              <p className="mt-1 text-xs text-slate-500">Các tác vụ đã lưu của chiến dịch. Mở kết quả bằng trình duyệt của tài khoản đã thực hiện.</p>
            </div>
            <div className="overflow-x-auto">
              <Table className="min-w-[1220px] text-sm">
                <TableHeader><TableRow className="hover:bg-transparent">
                  <TableHead className="w-16">STT</TableHead>
                  <TableHead className="min-w-[210px]">Tài khoản Facebook</TableHead>
                  <TableHead className="min-w-[180px]">Nhóm Facebook</TableHead>
                  <TableHead className="min-w-[150px]">Thời gian</TableHead>
                  <TableHead className="min-w-[130px]">Trạng thái</TableHead>
                  <TableHead className="min-w-[220px]">Kết quả</TableHead>
                  <TableHead className="w-[140px] text-right">Thao tác</TableHead>
                </TableRow></TableHeader>
                <TableBody>
                  {details.length === 0 ? (
                    <TableRow><TableCell colSpan={7} className="py-12 text-center">
                      <FileText className="mx-auto size-10 text-slate-300" />
                      <p className="mt-3 text-sm font-semibold text-slate-700">Chưa có kết quả thực hiện</p>
                      <p className="mt-1 text-xs text-slate-500">Kết quả sẽ xuất hiện khi chiến dịch hoàn thành tác vụ.</p>
                    </TableCell></TableRow>
                  ) : details.map((item, index) => {
                    const target = resultTarget(item, campaign.action_type);
                    const status = RESULT_STYLES[String(item.status)] || { label: "Đang chờ", className: "bg-slate-100 text-slate-600" };
                    return (
                      <TableRow key={item.id || index}>
                        <TableCell className="font-mono text-xs text-slate-500">{item.stt || index + 1}</TableCell>
                        <TableCell>
                          <p className="text-sm font-medium text-slate-800">{item.account_name || "Tài khoản Facebook"}</p>
                          <div className="mt-1 flex items-center gap-1 text-xs text-slate-500">
                            <span className="font-mono">{item.account_uid || "—"}</span>
                            {item.account_uid && <Button type="button" variant="ghost" size="icon" onClick={() => handleCopyUid(item.account_uid)} className="size-7" aria-label={`Sao chép mã tài khoản ${item.account_uid}`} title="Sao chép mã tài khoản"><Copy className="size-3.5" /></Button>}
                          </div>
                        </TableCell>
                        <TableCell className="text-sm text-slate-700">{item.group_name || "Nhóm Facebook"}</TableCell>
                        <TableCell className="whitespace-nowrap text-xs text-slate-500">{formatDateTime(item.created_at)}</TableCell>
                        <TableCell><span className={`inline-flex rounded-full px-2.5 py-1 text-xs font-medium ${status.className}`}>{status.label}</span></TableCell>
                        <TableCell className="max-w-sm text-xs leading-5 text-slate-600">{item.result_message || (target.url ? "Đã lưu đường dẫn kết quả" : "Chưa có thông tin kết quả")}</TableCell>
                        <TableCell className="text-right">
                          {target.url ? <Button type="button" variant="outline" size="sm" onClick={() => handleOpenItem(item)} disabled={Boolean(openingItemId) || item.status === "FAILED"} className="h-8 gap-1.5 whitespace-nowrap text-xs" title={`${target.label} bằng trình duyệt của tài khoản ${item.account_uid}`}>
                            {openingItemId === item.id ? <RotateCcw className="size-3.5 animate-spin" /> : <ExternalLink className="size-3.5" />}
                            {openingItemId === item.id ? "Đang mở..." : target.label}
                          </Button> : <span className="text-xs text-slate-400">Chưa có đường dẫn</span>}
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            </div>
          </Card>
        </>
      )}
    </div>
  );
}
export default function CampaignDetailModule({ campaignId, onBack }: { campaignId?: string | number | null; onBack?: () => void }) {
  const routeParams = useParams();
  const activeCampaignId = String(campaignId ?? routeParams?.id ?? "");
  return <CampaignDetailContent key={activeCampaignId || "empty"} campaignId={activeCampaignId} onBack={onBack} />;
}
export function CampaignDetailQueryPage() {
  const searchParams = useSearchParams();
  return <CampaignDetailModule campaignId={searchParams.get("id")} />;
}
