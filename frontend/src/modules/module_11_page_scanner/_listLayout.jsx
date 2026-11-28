"use client";

import React from "react";
import {
  Search,
  Download,
  ChevronLeft,
  ChevronRight,
  ChevronDown,
  Loader2,
  FolderInput,
  Trash2,
} from "lucide-react";
import Link from "next/link";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Checkbox } from "@/components/ui/checkbox";

/** Header trang DS theo Figma */
export function ListPageHeader({ title, subtitle, actionHref, actionLabel, actions }) {
  return (
    <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0">
      <h1 className="font-heading text-xl font-bold text-slate-900">{title}</h1>
      <p className="mt-1 text-xs text-slate-500">
        {subtitle}
        {actionHref && actionLabel ? (
          <>
            {" "}
            <Link href={actionHref} className="text-primary hover:underline">
              {actionLabel}
            </Link>
          </>
        ) : null}
      </p>
      </div>
      {actions ? <div className="flex shrink-0 items-center gap-2">{actions}</div> : null}
    </div>
  );
}

/** Cột trái: danh mục / page */
export function ListSidePanel({
  title,
  totalLabel,
  search,
  onSearchChange,
  searchPlaceholder = "Tìm tên hoặc ID…",
  headerRight,
  className = "",
  children,
}) {
  return (
    <Card className={`flex h-[640px] max-h-[calc(100vh-180px)] min-h-[360px] w-full flex-col overflow-hidden border-slate-200 shadow-sm lg:w-[280px] lg:shrink-0 ${className}`}>
      <div className="shrink-0 border-b border-slate-100 px-4 py-3">
        <div className="flex items-center justify-between gap-2">
          <div>
            <h3 className="text-[11px] font-bold uppercase tracking-wide text-slate-700">{title}</h3>
            {totalLabel ? <p className="mt-0.5 text-[10px] text-slate-400">{totalLabel}</p> : null}
          </div>
          {headerRight}
        </div>
        <div className="relative mt-2.5">
          <Search className="absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-slate-400" />
          <Input
            value={search}
            onChange={(e) => onSearchChange(e.target.value)}
            placeholder={searchPlaceholder}
            className="h-8 pl-8 text-[11px]"
          />
        </div>
      </div>
      <div className="min-h-0 flex-1 space-y-0.5 overflow-y-auto overscroll-contain p-2">{children}</div>
    </Card>
  );
}

export function SideListItem({
  active,
  onClick,
  title,
  subtitle,
  badge,
  avatar,
  menu, // tuỳ chọn: nút ⋮ (CategoryMenuButton) — đặt nổi bên phải, ngoài nút chọn
}) {
  const item = (
    <button
      type="button"
      onClick={onClick}
      className={`flex w-full items-start gap-2.5 rounded-lg px-2.5 py-2 text-left transition ${
        active ? "bg-primary/10 ring-1 ring-primary/30" : "hover:bg-slate-50"
      } ${menu ? "pr-9" : ""}`}
    >
      {avatar}
      <div className="min-w-0 flex-1">
        <div className="truncate text-[12px] font-semibold text-slate-800">{title}</div>
        {subtitle ? <div className="mt-0.5 truncate text-[10px] text-slate-400">{subtitle}</div> : null}
      </div>
      {badge != null ? (
        <span className="shrink-0 rounded-full bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-600">
          {badge}
        </span>
      ) : null}
    </button>
  );
  if (!menu) return item;
  return (
    <div className="relative">
      {item}
      <div className="absolute right-1 top-1/2 -translate-y-1/2">{menu}</div>
    </div>
  );
}

/**
 * Mục cột trái dạng gọn (1 dòng ~36px): [icon nhỏ] Tên … [badge][⋮].
 * Cột badge luôn thẳng hàng: chỗ của nút ⋮ (w-6) luôn được giữ, kể cả khi mục không có menu.
 * menu: render-prop (active) => node — vd <CategoryMenuButton revealOnHover={!active} />.
 */
export function SideNavItem({ active, onClick, title, tooltip, badge, icon, menu }) {
  return (
    <div className="group relative">
      <button
        type="button"
        onClick={onClick}
        title={tooltip || (typeof title === "string" ? title : undefined)}
        aria-current={active ? "true" : undefined}
        className={`flex h-9 w-full items-center gap-2 rounded-md pl-2.5 pr-8 text-left transition ${
          active
            ? "bg-primary/10 text-slate-900"
            : "text-slate-700 hover:bg-slate-50"
        }`}
      >
        {active ? <span aria-hidden className="absolute inset-y-1.5 left-0 w-[3px] rounded-r bg-primary" /> : null}
        {icon ? <span className="flex size-5 shrink-0 items-center justify-center">{icon}</span> : null}
        <span className={`min-w-0 flex-1 truncate text-[12px] ${active ? "font-semibold" : "font-medium"}`}>{title}</span>
        {badge != null ? (
          <span
            className={`shrink-0 rounded-full px-1.5 py-0.5 text-[10px] font-semibold tabular-nums ${
              active ? "bg-primary/15 text-primary" : "bg-slate-100 text-slate-600"
            }`}
          >
            {badge}
          </span>
        ) : null}
      </button>
      {menu ? <div className="absolute right-1 top-1/2 flex w-6 -translate-y-1/2 justify-center">{menu(active)}</div> : null}
    </div>
  );
}

/** Nhóm có tiêu đề thu gọn được: ▾ TÊN (số). Thu gọn → ẩn nội dung. */
export function SideSection({ title, count, open = true, onToggle, children }) {
  return (
    <div className="pt-1.5">
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        className="flex w-full items-center gap-1 rounded px-1.5 py-1 text-[9px] font-bold uppercase tracking-wide text-slate-400 hover:text-slate-600"
      >
        <ChevronDown className={`size-3 transition-transform ${open ? "" : "-rotate-90"}`} />
        <span>{title}</span>
        {count != null ? <span className="font-semibold normal-case text-slate-400">({count})</span> : null}
      </button>
      {open ? <div className="mt-0.5 space-y-0.5">{children}</div> : null}
    </div>
  );
}

/** Đường kẻ chia nhóm trong cột trái */
export function SideDivider() {
  return <div className="mx-1 my-1.5 border-t border-slate-100" />;
}

/** Thanh chọn hàng (Figma: N đang tick · Chuyển danh mục · Xuất · Xóa (N)) */
export function SelectionBar({
  count,
  onExport,
  onMoveCategory,
  onDelete,
  moveLabel = "Chuyển danh mục",
  exportDisabled = false,
  moveDisabled = false,
  deleteDisabled = false,
}) {
  if (!count) return null;
  return (
    <div className="mb-3 flex flex-wrap items-center gap-2 rounded-lg border border-blue-200 bg-blue-50 px-3 py-2">
      <span className="text-[11px] font-semibold text-blue-700">
        {count.toLocaleString("vi-VN")} đang được tick chọn
      </span>
      <div className="ml-auto flex items-center gap-1.5">
        {onMoveCategory ? (
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="h-7 gap-1 border-blue-200 bg-white text-[11px]"
            onClick={onMoveCategory}
            disabled={moveDisabled}
          >
            <FolderInput className="size-3.5" /> {moveLabel}
          </Button>
        ) : null}
        {onExport ? (
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="h-7 gap-1 border-emerald-200 bg-emerald-50 text-[11px] text-emerald-700"
            onClick={onExport}
            disabled={exportDisabled}
          >
            <Download className="size-3.5" /> Xuất
          </Button>
        ) : null}
        {onDelete ? (
          <Button
            type="button"
            size="sm"
            variant="outline"
            className="h-7 gap-1 border-red-200 bg-red-50 text-[11px] text-red-600 hover:bg-red-100"
            onClick={onDelete}
            disabled={deleteDisabled}
          >
            <Trash2 className="size-3.5" /> Xóa ({count.toLocaleString("vi-VN")})
          </Button>
        ) : null}
      </div>
    </div>
  );
}

/** onPageSizeChange (tuỳ chọn): hiện ô chọn số dòng / trang trước dòng "Hiển thị …" */
export function ListPagination({ page, pageSize, total, onPageChange, onPageSizeChange, pageSizeOptions = [10, 15, 20, 50, 100] }) {
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const sizes = pageSizeOptions.includes(pageSize) ? pageSizeOptions : [...pageSizeOptions, pageSize].sort((a, b) => a - b);
  return (
    <div className="flex items-center justify-between border-t border-slate-100 px-5 py-3">
      <div className="flex items-center gap-3 text-[11px] text-slate-400">
        {onPageSizeChange ? (
          <label className="flex items-center gap-1.5 text-slate-500">
            Hàng mỗi trang:
            <select
              value={pageSize}
              onChange={(e) => onPageSizeChange(Number(e.target.value) || pageSize)}
              className="h-7 rounded border border-slate-200 bg-white px-2 text-[11px] font-semibold text-slate-700 outline-none"
            >
              {sizes.map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
          </label>
        ) : null}
        <span>
          Hiển thị {total === 0 ? 0 : (page - 1) * pageSize + 1} - {Math.min(page * pageSize, total)} của{" "}
          {total.toLocaleString("vi-VN")}
        </span>
      </div>
      <div className="flex items-center gap-1">
        <Button type="button" variant="outline" size="icon" className="size-7" disabled={page <= 1} onClick={() => onPageChange(page - 1)}>
          <ChevronLeft className="size-3.5" />
        </Button>
        <span className="px-2 text-[11px] font-semibold text-slate-600">
          {page}/{totalPages}
        </span>
        <Button
          type="button"
          variant="outline"
          size="icon"
          className="size-7"
          disabled={page >= totalPages}
          onClick={() => onPageChange(page + 1)}
        >
          <ChevronRight className="size-3.5" />
        </Button>
      </div>
    </div>
  );
}

export function TableLoading({ colSpan }) {
  return (
    <tr>
      <td colSpan={colSpan} className="py-14 text-center text-slate-400">
        <Loader2 className="mx-auto mb-2 size-6 animate-spin text-primary" />
        Đang tải…
      </td>
    </tr>
  );
}

export function TableEmpty({ colSpan, message }) {
  return (
    <tr>
      <td colSpan={colSpan} className="py-14 text-center text-slate-400">
        {message}
      </td>
    </tr>
  );
}

export function MasterDetail({ side, children }) {
  return (
    <div className="flex flex-col gap-4 lg:flex-row lg:items-start">
      {side}
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}

export { Checkbox };
