"use client";

import React from "react";
import { ShieldCheck } from "lucide-react";
import { Input } from "@/components/ui/input";
import { CheckLabel } from "../../shared/components";

function NumericSetting({ label, value, onChange, min = 0, max, disabled, id, hideLabel = false }) {
  return (
    <label htmlFor={id} className="block min-w-0 text-xs font-medium text-slate-600">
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
  warmInteraction = true,
  setWarmInteraction,
  transformContent = true,
  setTransformContent,
  isLocked = false,
}) {
  return (
    <section
      aria-label="Bảo vệ tài khoản & Chống spam đăng bài"
      className="relative z-10 rounded-xl border border-slate-200 bg-white p-5 shadow-xs"
    >
      <div className="mb-4 flex items-center gap-3">
        <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-emerald-50 text-emerald-600">
          <ShieldCheck className="size-4" />
        </span>
        <div className="min-w-0">
          <h3 className="text-base font-semibold text-slate-800">
            Bảo vệ tài khoản &amp; Chống spam đăng bài
          </h3>
          <p className="text-xs text-slate-500">
            Chia lô group độc lập, biến đổi kỹ thuật text/hash ảnh, tương tác đệm và cầu dao tự tạm dừng.
          </p>
        </div>
      </div>

      <div className="grid gap-3 lg:grid-cols-2">
        <fieldset className="min-w-0">
          <legend className="mb-1.5 text-xs font-medium text-slate-600">
            Lệch pha khởi chạy giữa các nick (giây)
          </legend>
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

      <div className={`mt-4 space-y-2.5 ${isLocked ? "pointer-events-none opacity-60" : ""}`}>
        <CheckLabel
          checked={Boolean(warmInteraction)}
          onCheckedChange={(checked) => setWarmInteraction?.(Boolean(checked))}
        >
          Tương tác đệm trước khi đăng (lướt bảng tin 20–40s + thả like 1–2 bài)
        </CheckLabel>
        <CheckLabel
          checked={Boolean(transformContent)}
          onCheckedChange={(checked) => setTransformContent?.(Boolean(checked))}
        >
          Biến đổi kỹ thuật nội dung &amp; hash ảnh (Spin Text, ký tự ẩn chống trùng, xóa EXIF / crop nhẹ)
        </CheckLabel>
      </div>
    </section>
  );
}
