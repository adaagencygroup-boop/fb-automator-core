"use client";
import React from "react";
import { ExternalLink, FileText, RotateCcw } from "lucide-react";
import { Button as SharedButton } from "@/components/ui/button";
import { Dialog as SharedDialog, DialogContent as SharedDialogContent, DialogFooter as SharedDialogFooter, DialogHeader as SharedDialogHeader, DialogTitle as SharedDialogTitle } from "@/components/ui/dialog";
const Button = SharedButton as any;
const Dialog = SharedDialog as any;
const DialogContent = SharedDialogContent as any;
const DialogFooter = SharedDialogFooter as any;
const DialogHeader = SharedDialogHeader as any;
const DialogTitle = SharedDialogTitle as any;

export default function HistoryDetailDialog({ item, openingRecordId = null, onOpenResult, onClose }) {
  return (
    <Dialog open={Boolean(item)} onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-md p-6">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2 text-sm font-bold text-slate-800">
            <FileText className="size-4 text-primary" />
            <span>Nội dung chi tiết tác vụ</span>
          </DialogTitle>
        </DialogHeader>
        {item && (
          <div className="space-y-3 py-2 text-xs">
            <div className="grid grid-cols-2 gap-2 rounded-md bg-slate-50 p-2.5 text-[11px] text-slate-600">
              <div>
                <span className="font-semibold text-slate-500">Tác vụ:</span>{" "}
                {item.action_type === "POST" ? "Đăng bài" : "Bình luận"}
              </div>
              <div>
                <span className="font-semibold text-slate-500">Chiến dịch:</span>{" "}
                {item.campaign_name || "--"}
              </div>
              <div>
                <span className="font-semibold text-slate-500">Tài khoản:</span>{" "}
                {item.account_uid}
              </div>
              <div>
                <span className="font-semibold text-slate-500">Nhóm:</span>{" "}
                {item.group_name}
              </div>
            </div>
            <div>
              <p className="mb-1 text-[11px] font-semibold text-slate-700">Nội dung đã gửi:</p>
              <div className="max-h-48 overflow-y-auto whitespace-pre-wrap rounded-md border border-slate-200 bg-white p-3 text-xs leading-relaxed text-slate-800">
                {item.content}
              </div>
            </div>
            {item.result_url && (() => {
              const isComment = String(item.action_type || "").toUpperCase() === "COMMENT";
              const openLabel = item.has_permalink
                ? (isComment ? "Mở bình luận" : "Mở bài đăng")
                : "Mở nhóm";
              return (
                <div className="pt-1">
                  <button
                    type="button"
                    onClick={() => onOpenResult?.(item)}
                    disabled={Boolean(openingRecordId) || item.status === "FAILED"}
                    className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-primary shadow-2xs transition-colors hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-50"
                    title={
                      item.has_permalink
                        ? `${openLabel} bằng trình duyệt của tài khoản ${item.account_uid}`
                        : `Chưa có đường dẫn ${isComment ? "bình luận" : "bài đăng"} riêng — mở trang nhóm bằng trình duyệt của tài khoản ${item.account_uid}`
                    }
                  >
                    {openingRecordId === item.id ? (
                      <RotateCcw className="size-3.5 animate-spin" />
                    ) : (
                      <ExternalLink className="size-3.5" />
                    )}
                    <span>{openingRecordId === item.id ? "Đang mở" : openLabel}</span>
                  </button>
                </div>
              );
            })()}
          </div>
        )}
        <DialogFooter className="mt-2">
          <Button type="button" variant="outline" size="sm" onClick={onClose}>
            Đóng
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}