"use client";
import { Filter, RotateCcw, Search, SlidersHorizontal } from "lucide-react";
import { Card as SharedCard } from "@/components/ui/card";
import { Checkbox as SharedCheckbox } from "@/components/ui/checkbox";
import { Button as SharedButton } from "@/components/ui/button";
import { Input as SharedInput } from "@/components/ui/input";
import SharedCustomSelect from "@/components/ui/custom-select";
const Card = SharedCard as any;
const Checkbox = SharedCheckbox as any;
const Button = SharedButton as any;
const Input = SharedInput as any;
const CustomSelect = SharedCustomSelect as any;




import type { GroupAccount } from "../types";
import type { ReactNode } from "react";
interface PageHeaderProps {
  heading: ReactNode;
  desc?: ReactNode;
  description?: ReactNode;
  button?: any;
  action?: any;
  className?: string;
}
export function PageHeader({
  heading,
  desc,
  description,
  button,
  action,
  className = "",
}: PageHeaderProps) {
  const finalDescription = desc ?? description;
  const finalAction = action ?? button;
  return (
    <div
      className={`flex flex-wrap items-start justify-between gap-4 ${className}`}
    >
      <div className="min-w-0 flex-1">
        <h1 className="text-xl font-bold tracking-tight text-slate-800 sm:text-2xl uppercase">
          {heading}
        </h1>
        {finalDescription && (
          <p className="mt-1 max-w-4xl text-sm leading-6 text-slate-500">
            {finalDescription}
          </p>
        )}
      </div>
      {finalAction && (
        <div className="shrink-0">
          {typeof finalAction === "object" &&
          "label" in finalAction &&
          !("$$typeof" in finalAction) ? (
            <Button
              type={finalAction.type || "button"}
              variant={finalAction.variant || "default"}
              size={finalAction.size || "sm"}
              disabled={finalAction.disabled}
              onClick={finalAction.onClick}
              className={finalAction.className || ""}
            >
              {finalAction.icon}
              {finalAction.label}
            </Button>
          ) : (
            finalAction
          )}
        </div>
      )}
    </div>
  );
}
const STAT_TONES = {
  primary: {
    title: "text-slate-600",
    iconBox: "bg-blue-50 text-primary",
    badge: "text-primary",
  },
  emerald: {
    title: "text-slate-600",
    iconBox: "bg-emerald-50 text-emerald-600",
    badge: "text-emerald-600",
  },
  rose: {
    title: "text-slate-600",
    iconBox: "bg-rose-50 text-rose-500",
    badge: "text-rose-500",
  },
};
interface StatCardProps {
  title: ReactNode;
  value: ReactNode;
  badge?: ReactNode;
  desc?: ReactNode;
  description?: ReactNode;
  icon?: ReactNode;
  tone?: string;
  className?: string;
}
export function StatCard({
  title,
  value,
  badge,
  desc,
  description,
  icon,
  tone = "primary",
  className = "",
}: StatCardProps) {
  const palette = STAT_TONES[tone] || STAT_TONES.primary;
  const finalDesc = desc ?? description;
  return (
    <div className={`min-w-0 h-full ${className}`}>
      <Card className="h-full rounded-xl border-slate-200 bg-white p-4 shadow-xs sm:p-5">
        <div className="flex items-center justify-between">
          <p className={`text-sm font-medium ${palette.title}`}>{title}</p>
          {icon && (
            <span
              className={`flex size-10 shrink-0 items-center justify-center rounded-lg ${palette.iconBox}`}
            >
              {icon}
            </span>
          )}
        </div>
        <div className="mt-2 flex items-baseline gap-2">
          <span className="text-3xl font-semibold tracking-tight text-slate-800">
            {value}
          </span>
          {badge && (
            <span className={`text-sm font-bold ${palette.badge}`}>
              {badge}
            </span>
          )}
        </div>
        {finalDesc && (
          <p className="mt-1 text-xs leading-5 text-slate-500">{finalDesc}</p>
        )}
      </Card>
    </div>
  );
}
interface SearchFilterCardProps {
  title?: ReactNode;
  searchValue?: string;
  onSearchChange?: (value: string) => void;
  searchPlaceholder?: string;
  fields?: any[];
  showCustomDate?: boolean;
  fromDate?: string;
  onFromDateChange?: (value: string) => void;
  toDate?: string;
  onToDateChange?: (value: string) => void;
  onSubmit?: (event: any) => void;
  onReset?: () => void;
  resetLabel?: string;
  submitLabel?: string;
  className?: string;
  children?: ReactNode;
}
export function SearchFilterCard({
  title = "Tìm kiếm và bộ lọc",
  searchValue = "",
  onSearchChange,
  searchPlaceholder = "Tìm kiếm...",
  fields = [],
  showCustomDate = false,
  fromDate = "",
  onFromDateChange,
  toDate = "",
  onToDateChange,
  onSubmit,
  onReset,
  resetLabel = "Đặt lại",
  className = "",
  children,
}: SearchFilterCardProps) {
  return (
    <Card
      className={`min-w-0 rounded-xl border-slate-200 bg-white p-4 shadow-xs sm:p-5 ${className}`}
    >
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (onSubmit) onSubmit(e);
        }}
        className="space-y-4"
      >
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <SlidersHorizontal className="text-primary" size={18} />
            <h2 className="text-base font-semibold text-slate-800">{title}</h2>
          </div>
        </div>
        {(onSearchChange || onReset) && (
          <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center">
            {onSearchChange && (
              <div className="relative flex-1">
                <Search className="absolute left-3.5 top-1/2 size-4 -translate-y-1/2 text-slate-400" />
                <Input
                  value={searchValue}
                  onChange={(e) => onSearchChange(e.target.value)}
                  placeholder={searchPlaceholder}
                  className="h-10 pl-10 text-sm text-slate-700 placeholder:text-slate-400 focus-visible:ring-1 focus-visible:ring-blue-500"
                />
              </div>
            )}
            {onReset && (
              <Button
                type="button"
                onClick={onReset}
                variant="outline"
                className="h-10 shrink-0 gap-1.5 border-slate-200 px-4 text-sm font-medium text-slate-700 hover:bg-slate-50"
              >
                <RotateCcw size={16} />
                {resetLabel}
              </Button>
            )}
          </div>
        )}
        {fields.length > 0 && (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            {fields.map((field) => (
              <div key={field.key || field.label}>
                {field.label && (
                  <label className="mb-1.5 block text-sm font-medium text-slate-600">
                    {field.label}
                  </label>
                )}
                <CustomSelect
                  value={field.value}
                  onChange={field.onChange}
                  options={field.options || []}
                  buttonClassName="h-10 border-slate-200 bg-white px-3 text-sm text-slate-700"
                  size="lg"
                />
              </div>
            ))}
          </div>
        )}
        {showCustomDate && (
          <div className="flex flex-wrap items-center gap-3 rounded-lg border border-slate-100 bg-slate-50/50 p-3">
            <span className="text-xs font-semibold text-slate-600">
              Từ ngày:
            </span>
            <Input
              type="date"
              value={fromDate}
              onChange={(e) => onFromDateChange?.(e.target.value)}
              className="h-8 w-40 text-xs"
            />
            <span className="text-xs font-semibold text-slate-600">
              Đến ngày:
            </span>
            <Input
              type="date"
              value={toDate}
              onChange={(e) => onToDateChange?.(e.target.value)}
              className="h-8 w-40 text-xs"
            />
          </div>
        )}
        {children}
      </form>
    </Card>
  );
}
interface SectionCardProps {
  number?: ReactNode;
  title: ReactNode;
  description?: ReactNode;
  aside?: ReactNode;
  children?: ReactNode;
  className?: string;
  contentClassName?: string;
}
export function SectionCard({
  number,
  title,
  description,
  aside,
  children,
  className = "",
  contentClassName = "p-4 sm:p-5",
}: SectionCardProps) {
  return (
    <Card
      className={`min-w-0 overflow-hidden rounded-xl border-slate-200 bg-white shadow-xs ${className}`}
    >
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 p-4 sm:flex-nowrap sm:gap-4 sm:px-5">
        <div className="flex min-w-0 items-center gap-3">
          {number && (
            <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-primary text-xs font-bold text-white">
              {number}
            </span>
          )}
          <div className="min-w-0">
            <h3 className="font-heading text-base font-semibold leading-6 text-slate-800">
              {title}
            </h3>
            {description && (
              <p className="mt-1 text-sm leading-5 text-slate-500">
                {description}
              </p>
            )}
          </div>
        </div>
        {aside && <div className="shrink-0">{aside}</div>}
      </div>
      <div className={contentClassName}>{children}</div>
    </Card>
  );
}
interface FieldProps {
  label: ReactNode;
  required?: boolean;
  htmlFor?: string;
  hint?: ReactNode;
  children?: ReactNode;
  className?: string;
}
export function Field({
  label,
  required = false,
  htmlFor,
  hint,
  children,
  className = "",
}: FieldProps) {
  const Label = htmlFor ? "label" : "span";
  return (
    <div className={`block space-y-1.5 ${className}`}>
      <Label
        htmlFor={htmlFor}
        className="block text-sm font-semibold text-slate-600"
      >
        {label} {required && <span className="text-slate-400">(bắt buộc)</span>}
      </Label>
      {children}
      {hint && <p className="text-xs leading-5 text-slate-500">{hint}</p>}
    </div>
  );
}
export function SelectField({
  value,
  onChange,
  children,
  className = "",
  disabled = false,
  ...props
}) {
  return (
    <select
      value={value}
      onChange={onChange}
      disabled={disabled}
      className={`h-9 w-full rounded-md border border-input bg-white px-3 text-xs text-slate-700 shadow-sm outline-none focus:border-primary focus:ring-2 focus:ring-primary/20 disabled:cursor-not-allowed disabled:bg-slate-50 disabled:text-slate-500 disabled:opacity-75 ${className}`}
      {...props}
    >
      {children}
    </select>
  );
}
export function CheckLabel({ checked, onCheckedChange, children }) {
  return (
    <label className="flex cursor-pointer items-center gap-2 text-sm font-medium text-slate-700">
      <Checkbox checked={checked} onCheckedChange={onCheckedChange} />
      {children}
    </label>
  );
}
export function initialsOf(name: string = "") {
  return (
    String(name)
      .trim()
      .split(/\s+/)
      .filter(Boolean)
      .slice(-2)
      .map((part) => part[0])
      .join("")
      .toUpperCase() || "FB"
  );
}
export function normalizeAccount(account: GroupAccount, index: number) {
  const name =
    account.profile_name ||
    account.name ||
    (account.uid
      ? `Tài khoản Facebook (${account.uid})`
      : `Tài khoản ${index + 1}`);
  const rawStatus = account.status
    ? String(account.status).toUpperCase()
    : null;
  const status =
    rawStatus === "LIVE"
      ? "LIVE"
      : rawStatus === "DIE"
        ? "DIE"
        : rawStatus || "UNKNOWN";
  const subtitle = account.email || account.mail || "Chưa có thư điện tử";
  return {
    ...account,
    id: account.id ?? index + 1,
    key: String(account.id ?? account.uid ?? index),
    name,
    uid: String(account.uid || "—"),
    status,
    email: subtitle,
  };
}
