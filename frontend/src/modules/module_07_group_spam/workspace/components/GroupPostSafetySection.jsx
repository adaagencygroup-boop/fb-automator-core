"use client";

import React from "react";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { SectionCard } from "../../shared/components";

function NumericSetting({ label, value, onChange, min = 0, max, disabled, id, hideLabel = false }) {
  return (
    <label htmlFor={id} className="block min-w-0 text-sm font-semibold text-slate-600">
      <span className={hideLabel ? "sr-only" : "mb-1.5 block"}>{label}</span>
      <Input
        id={id}
        type="number"
        min={min}
        max={max}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        onBlur={() => onChange(String(Math.min(max, Math.max(min, Math.trunc(Number(value) || min)))))}
        disabled={disabled}
        className="h-9 bg-white text-center text-sm font-medium"
      />
    </label>
  );
}

function ToggleSetting({ checked, onChange, disabled, children, id }) {
  return (
    <div className={`flex items-start gap-2.5 text-sm text-slate-700 ${disabled ? "opacity-60" : ""}`}>
      <Checkbox
        id={id}
        checked={checked}
        onCheckedChange={onChange}
        disabled={disabled}
        className="mt-0.5"
      />
      <label htmlFor={id} className={disabled ? "cursor-not-allowed leading-5" : "cursor-pointer leading-5"}>{children}</label>
    </div>
  );
}

export default function GroupPostSafetySection({
  phaseMin,
  setPhaseMin,
  phaseMax,
  setPhaseMax,
  failureLimit,
  setFailureLimit,
  warmInteraction,
  setWarmInteraction,
  transformContent,
  setTransformContent,
  isLocked = false,
  stepNumber = "10",
}) {
  return (
    <SectionCard
      number={stepNumber}
      title="Bảo vệ tài khoản & Chống spam đăng bài"
      description="Chia lô group độc lập, biến đổi kỹ thuật text/hash ảnh, tương tác đệm và cầu dao tự tạm dừng."
      className="relative z-10"
    >
      <div className="grid gap-3 lg:grid-cols-2">
        <fieldset className="min-w-0">
          <legend className="mb-1.5 text-sm font-semibold text-slate-600">Lệch pha khởi chạy giữa các nick (giây)</legend>
          <div className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-2">
            <NumericSetting
              id="group-phase-min"
              label="Lệch pha tối thiểu (giây)"
              hideLabel
              value={phaseMin}
              onChange={setPhaseMin}
              min={0}
              max={3600}
              disabled={isLocked}
            />
            <span className="text-sm text-slate-400" aria-hidden="true">–</span>
            <NumericSetting
              id="group-phase-max"
              label="Lệch pha tối đa (giây)"
              hideLabel
              value={phaseMax}
              onChange={setPhaseMax}
              min={0}
              max={3600}
              disabled={isLocked}
            />
          </div>
        </fieldset>
        <NumericSetting
          id="group-failure-limit"
          label="Cầu dao tạm dừng sau (lỗi chặn liên tiếp)"
          value={failureLimit}
          onChange={setFailureLimit}
          min={1}
          max={20}
          disabled={isLocked}
        />
      </div>
      <div className="mt-4 space-y-2.5">
        <ToggleSetting id="group-warm-interaction" checked={warmInteraction} onChange={setWarmInteraction} disabled={isLocked}>
          Tương tác đệm trước khi đăng (lướt bảng tin 20–40s + thả like 1–2 bài)
        </ToggleSetting>
        <ToggleSetting id="group-transform-content" checked={transformContent} onChange={setTransformContent} disabled={isLocked}>
          Biến đổi kỹ thuật nội dung & hash ảnh (Spin Text, ký tự ẩn chống trùng, xóa EXIF / crop nhẹ)
        </ToggleSetting>
      </div>
    </SectionCard>
  );
}
