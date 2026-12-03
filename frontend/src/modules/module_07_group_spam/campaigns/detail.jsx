"use client";

import React, { useState } from "react";
import { useRouter, useParams } from "next/navigation";
import {
  ArrowLeft,
  Copy,
  ExternalLink,
  RotateCcw,
  FileText,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { toast } from "@/lib/toast";
import {
  getGroupCampaignRerunConfig,
  openGroupHistoryRecord,
} from "../service";
import { useGroupCampaignDetails } from "../shared/queries";
import QueryFeedback from "../shared/QueryFeedback";

function formatDateOnly(timeStr) {
  if (!timeStr) return "--/--/----";
  try {
    const dt = new Date(timeStr);
    return dt.toLocaleDateString("vi-VN", {
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
    });
  } catch {
    return timeStr;
  }
}

function useCampaignDetailState(campaignId, enabled = true) {
  const router = useRouter();
  const detailQuery = useGroupCampaignDetails(campaignId, enabled);
  const loading = detailQuery.isLoading;
  const campaign = enabled ? detailQuery.data?.campaign || null : null;
  const details = enabled ? detailQuery.data?.details || [] : [];
  const [rerunLoading, setRerunLoading] = useState(false);
  const [openingItemId, setOpeningItemId] = useState(null);

  const handleCopyUid = (uid) => {
    if (!uid) return;
    navigator.clipboard.writeText(uid);
    toast.success(`Đã sao chép mã tài khoản ${uid} vào bộ nhớ tạm!`, "ĐÃ SAO CHÉP");
  };

  const handleOpenItem = async (item) => {
    if (!item?.id || openingItemId) return;
    const isComment = String(item.action_type || campaign?.action_type || "").toUpperCase() === "COMMENT";
    const hasPermalink = Boolean(
      item.has_permalink ?? /\/(?:posts|permalink)\/|story_fbid=|\/share\/[pv]\//i.test(item.result_url || ""),
    );
    const targetLabel = hasPermalink ? (isComment ? "bình luận" : "bài đăng") : "nhóm";
    setOpeningItemId(item.id);
    try {
      const response = await openGroupHistoryRecord(item.id);
      toast.success(
        response?.message || `Đang mở ${targetLabel} bằng trình duyệt của tài khoản ${item.account_uid}`,
        "ĐANG MỞ TRÌNH DUYỆT",
      );
    } catch (error) {
      toast.error(
        error.message || `Không thể mở ${targetLabel} bằng trình duyệt của tài khoản`,
        isComment ? "LỖI MỞ BÌNH LUẬN" : "LỖI MỞ BÀI ĐĂNG",
      );
    } finally {
      setOpeningItemId(null);
    }
  };

  const handleRerun = async (onComplete) => {
    if (!campaign) return;
    setRerunLoading(true);
    try {
      toast.info(`Đang nạp cấu hình chạy lại cho "${campaign.name}"...`, "CHẠY LẠI");
      const rerunData = await getGroupCampaignRerunConfig(campaign.id);
      const savedThreads = rerunData?.config?.settings?.threads;
      if (savedThreads === null || savedThreads === undefined || savedThreads === "" ||
          !Number.isInteger(Number(savedThreads)) || Number(savedThreads) < 1 || Number(savedThreads) > 10 ||
          typeof rerunData.config.settings.headless !== "boolean") {
        throw new Error("Cấu hình lượt chạy thiếu số luồng hoặc trạng thái trình duyệt. Không thể chạy lại chính xác.");
      }
      sessionStorage.setItem("fb_rerun_campaign", JSON.stringify(rerunData));

      if (String(campaign.action_type || "").toUpperCase() === "COMMENT") {
        router.push("/groups/comment");
      } else {
        router.push("/groups/post");
      }
      if (onComplete) onComplete();
    } catch (err) {
      toast.error(err.message || "Không thể nạp cấu hình chạy lại", "LỖI CHẠY LẠI");
    } finally {
      setRerunLoading(false);
    }
  };

  return { loading, campaign, details, detailQuery, rerunLoading, openingItemId, handleCopyUid, handleOpenItem, handleRerun };
}

function CampaignDetailBody({
  loading,
  campaign,
  details,
  detailQuery,
  rerunLoading,
  openingItemId,
  onCopyUid,
  onOpenItem,
  onRerun,
  onClose,
  showHeader = true,
}) {
  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center py-20 text-slate-400">
        <RotateCcw className="size-6 animate-spin text-blue-600" />
        <p className="mt-3 text-xs font-medium">Đang tải thông tin chiến dịch...</p>
      </div>
    );
  }

  if (!campaign && detailQuery?.isError) {
    return <QueryFeedback query={detailQuery} />;
  }

  if (!campaign) {
    return (
      <div className="py-14 text-center text-slate-400">
        <FileText className="mx-auto size-10 text-slate-300" />
        <p className="mt-3 text-sm font-semibold text-slate-700">Không tìm thấy thông tin chiến dịch</p>
        <p className="mt-1 text-xs">Chiến dịch này có thể đã bị xóa hoặc không tồn tại.</p>
        {onClose && (
          <Button type="button" variant="outline" size="sm" onClick={onClose} className="mt-4 text-xs">
            Đóng
          </Button>
        )}
      </div>
    );
  }

  const accountCount = new Set(details.map((item) => item.account_uid)).size || details.length || 0;

  return (
    <div className="space-y-5">
      {detailQuery && <QueryFeedback query={detailQuery} />}
      {showHeader && (
        <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-start">
          <div>
            <h2 className="font-heading text-xl font-bold tracking-tight text-slate-900">
              {campaign.name}
            </h2>
            <p className="mt-1 text-xs text-slate-400">
              Ngày chạy:{" "}
              <span className="font-medium text-slate-600">
                {formatDateOnly(campaign.last_run_at || campaign.created_at || details[0]?.created_at)}
              </span>
            </p>
          </div>
          <span className="inline-flex items-center rounded-full border border-emerald-100/80 bg-emerald-50 px-3 py-1 text-xs font-semibold text-emerald-600">
            {accountCount} tài khoản đã chọn
          </span>
        </div>
      )}

      <div className={`flex items-center justify-between ${showHeader ? "border-t border-slate-100 pt-5" : ""}`}>
        <h3 className="text-sm font-bold text-slate-900">Danh sách tài khoản</h3>
        <span className="text-xs font-normal text-slate-400">Cuộn để xem thêm</span>
      </div>

      <div className="max-h-[420px] space-y-3 overflow-y-auto pr-1">
        {details.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-200 p-8 text-center text-xs text-slate-400">
            Chưa có dữ liệu tác vụ nào được lưu lại cho chiến dịch này.
          </div>
        ) : (
          details.map((item, idx) => {
            const itemUrl = item.result_url || item.group_url;

            return (
              <div
                key={item.id || idx}
                className="rounded-xl border border-slate-200/90 bg-white p-4 transition-all hover:border-slate-300 hover:shadow-2xs"
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold text-slate-900">
                    Số thứ tự {item.stt || idx + 1}
                  </span>

                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => onCopyUid(item.account_uid)}
                    className="h-7 cursor-pointer gap-1.5 rounded-lg border-slate-200 bg-white px-2.5 text-[11px] font-medium text-slate-700 shadow-2xs hover:bg-slate-50 hover:text-blue-600"
                  >
                    <Copy className="size-3 text-slate-400" />
                    Sao chép mã tài khoản
                  </Button>
                </div>

                <div className="mt-2 space-y-1 text-xs text-slate-600">
                  <p>
                    <span className="font-normal text-slate-500">Mã tài khoản:</span>{" "}
                    <span className="font-mono font-medium text-slate-800">{item.account_uid}</span>
                    {item.account_name ? ` (${item.account_name})` : ""}
                  </p>
                  <p>
                    <span className="font-normal text-slate-500">Tên nhóm:</span>{" "}
                    <span className="font-medium text-slate-800">{item.group_name || "Nhóm Facebook"}</span>
                  </p>
                </div>

                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2.5">
                  <span className="max-w-[75%] truncate font-mono text-[11px] text-blue-600 hover:underline">
                    {itemUrl || "https://facebook.com/groups/..."}
                  </span>

                  {itemUrl ? (() => {
                    const isComment = String(item.action_type || campaign?.action_type || "").toUpperCase() === "COMMENT";
                    const hasPermalink = Boolean(
                      item.has_permalink ?? /\/(?:posts|permalink)\/|story_fbid=|\/share\/[pv]\//i.test(item.result_url || ""),
                    );
                    const openLabel = hasPermalink ? (isComment ? "Mở bình luận" : "Mở bài đăng") : "Mở nhóm";
                    return (
                      <button
                        type="button"
                        onClick={() => onOpenItem?.(item)}
                        disabled={Boolean(openingItemId) || item.status === "FAILED"}
                        className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-blue-600 shadow-2xs transition-colors hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                        title={
                          hasPermalink
                            ? `${openLabel} bằng trình duyệt của tài khoản ${item.account_uid}`
                            : `Chưa có đường dẫn ${isComment ? "bình luận" : "bài đăng"} riêng — mở trang nhóm bằng trình duyệt của tài khoản ${item.account_uid}`
                        }
                      >
                        {openingItemId === item.id ? (
                          <RotateCcw className="size-3.5 animate-spin" />
                        ) : (
                          <ExternalLink className="size-3.5" />
                        )}
                        <span>{openingItemId === item.id ? "Đang mở" : openLabel}</span>
                      </button>
                    );
                  })() : (
                    <span className="text-[11px] italic text-slate-400">Chưa có đường dẫn</span>
                  )}
                </div>
              </div>
            );
          })
        )}
      </div>

      <p className="text-xs font-normal text-slate-400">
        Danh sách hiển thị toàn bộ nhóm và đường dẫn đã thực hiện của từng tài khoản. Bấm nút mở để xem bằng trình duyệt của đúng tài khoản đã thực hiện.
      </p>

      <div className="pt-1">
        <Button
          type="button"
          onClick={onRerun}
          disabled={rerunLoading}
          className="h-11 w-full cursor-pointer gap-2 rounded-xl bg-blue-600 text-sm font-semibold text-white shadow-xs transition-all hover:bg-blue-700 active:scale-[0.99]"
        >
          <RotateCcw className={`size-4 ${rerunLoading ? "animate-spin" : ""}`} />
          {rerunLoading ? "Đang nạp cấu hình..." : "Chạy lại chiến dịch này"}
        </Button>
      </div>
    </div>
  );
}

export function CampaignDetailDialog({ open, onOpenChange, campaignId }) {
  const { loading, campaign, details, detailQuery, rerunLoading, openingItemId, handleCopyUid, handleOpenItem, handleRerun } =
    useCampaignDetailState(campaignId, open);
  const accountCount = new Set(details.map((item) => item.account_uid)).size || details.length || 0;

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] max-w-3xl overflow-y-auto p-6 sm:max-w-4xl">
        <DialogHeader className="border-b border-slate-100 pb-4 pr-8">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2.5">
              <DialogTitle className="font-heading text-xl font-bold tracking-tight text-slate-900">
                {campaign?.name || "Chi tiết chiến dịch"}
              </DialogTitle>
              {campaign && (
                <span className="rounded-lg border border-slate-200/80 bg-slate-50/80 px-2.5 py-0.5 text-xs font-medium text-slate-600">
                  {campaign.action_type === "COMMENT" ? "Bình luận" : "Đăng bài"}
                </span>
              )}
            </div>
            {campaign && (
              <span className="inline-flex items-center rounded-full border border-emerald-100/80 bg-emerald-50 px-3 py-1 text-xs font-semibold text-emerald-600">
                {accountCount} tài khoản đã chọn
              </span>
            )}
          </div>
          <DialogDescription className="text-xs text-slate-400">
            {campaign
              ? `Ngày chạy: ${formatDateOnly(campaign.last_run_at || campaign.created_at || details[0]?.created_at)}`
              : "Thông tin chi tiết các nhóm và tài khoản đã thực hiện"}
          </DialogDescription>
        </DialogHeader>

        <CampaignDetailBody
          loading={loading}
          detailQuery={detailQuery}
          campaign={campaign}
          details={details}
          rerunLoading={rerunLoading}
          openingItemId={openingItemId}
          onCopyUid={handleCopyUid}
          onOpenItem={handleOpenItem}
          onRerun={() => handleRerun(() => onOpenChange(false))}
          onClose={() => onOpenChange(false)}
          showHeader={false}
        />
      </DialogContent>
    </Dialog>
  );
}

export default function CampaignDetailModule({ campaignId, onBack }) {
  const router = useRouter();
  const routeParams = useParams();
  const activeCampaignId = campaignId || routeParams?.id;

  const { loading, campaign, details, detailQuery, rerunLoading, openingItemId, handleCopyUid, handleOpenItem, handleRerun } =
    useCampaignDetailState(activeCampaignId, true);

  const handleClose = () => {
    if (onBack) onBack();
    else router.push("/groups/campaigns");
  };

  return (
    <div className="space-y-3 pb-12">
      <div className="space-y-3">
        <div className="flex items-center gap-3">
          <div className="flex size-10 items-center justify-center rounded-lg bg-blue-50">
            <svg width="20" height="16" viewBox="0 0 20 16" fill="none" xmlns="http://www.w3.org/2000/svg" className="shrink-0">
              <path d="M1 3V13C1 14.1038 1.89617 15 3 15H17C18.1038 15 19 14.1038 19 13V5C19 3.89617 18.1038 3 17 3H11L9 1H3C1.89617 1 1 1.89617 1 3V3" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" stroke="#2563EB" />
            </svg>
          </div>
          <div>
            <h1 className="font-heading text-xl font-bold tracking-tight text-slate-900 sm:text-2xl">
              Quản lý chiến dịch nhóm Facebook
            </h1>
            <p className="mt-0.5 text-xs text-slate-500">
              Tra cứu, xem chi tiết kết quả và chạy lại các chiến dịch đã thực hiện.
            </p>
          </div>
        </div>

        <div className="flex items-center justify-between pt-1">
          <button
            type="button"
            onClick={handleClose}
            className="group inline-flex cursor-pointer items-center gap-1.5 text-xs font-semibold text-slate-600 transition-colors hover:text-blue-600"
          >
            <ArrowLeft className="size-4 transition-transform group-hover:-translate-x-0.5" />
            <span>Quay lại</span>
          </button>

          {campaign && (
            <span className="rounded-lg border border-slate-200/80 bg-slate-50/80 px-3.5 py-1 text-xs font-medium text-slate-600">
              {campaign.action_type === "COMMENT" ? "Bình luận" : "Đăng bài"}
            </span>
          )}
        </div>
      </div>

      <Card className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs sm:p-5">
        <CampaignDetailBody
          loading={loading}
          detailQuery={detailQuery}
          campaign={campaign}
          details={details}
          rerunLoading={rerunLoading}
          openingItemId={openingItemId}
          onCopyUid={handleCopyUid}
          onOpenItem={handleOpenItem}
          onRerun={() => handleRerun(onBack)}
          onClose={handleClose}
        />
      </Card>
    </div>
  );
}
