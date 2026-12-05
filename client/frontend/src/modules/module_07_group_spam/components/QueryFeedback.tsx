"use client";
import { Button as SharedButton } from "@/components/ui/button";
const Button = SharedButton as any;
export default function QueryFeedback({ query, label = "dữ liệu" }) {
  if (query.isError) {
    return (
      <div role="alert" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
        <p>{query.error?.message || `Không thể tải ${label}.`}{query.data ? " Đang hiển thị dữ liệu đã tải trước đó." : ""}</p>
        <Button type="button" variant="outline" size="sm" onClick={() => query.refetch()} disabled={query.isFetching}>Thử lại</Button>
      </div>
    );
  }
  if (query.isFetching && query.data) return <p role="status" className="text-xs text-slate-500">Đang cập nhật {label}...</p>;
  return null;
}