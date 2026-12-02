"use client";

import React from "react";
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

export default function GroupPostSafetySection({
  phaseMin,
  setPhaseMin,
  phaseMax,
  setPhaseMax,
  failureLimit,
  setFailureLimit,
  isLocked = false,
  stepNumber = "10",
}) {
  return (
    <SectionCard
      number={stepNumber}
      title="Bảo vệ tài khoản & Chống spam đăng bài"
      description="Giãn cách khởi chạy giữa các tài khoản và tự dừng một tài khoản sau nhiều lỗi liên tiếp."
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
      <p role="note" className="mt-4 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-900">
        Tương tác tự động và biến đổi nội dung chưa được hỗ trợ trong worker, nên không hiển thị như tùy chọn đang hoạt động.
      </p>
    </SectionCard>
  );
}
