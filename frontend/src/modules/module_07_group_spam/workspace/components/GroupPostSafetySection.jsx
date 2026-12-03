"use client";

import React from "react";
import { Input } from "@/components/ui/input";
import { CheckLabel, SectionCard } from "../../shared/components";

function NumericSetting({ label, value, onChange, onAfterBlur, min = 0, max, disabled, id, hideLabel = false }) {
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
        onBlur={() => {
          const clamped = String(Math.min(max, Math.max(min, Math.trunc(Number(value) || min))));
          onChange(clamped);
          onAfterBlur?.(clamped);
        }}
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
  stepNumber = "10",
}) {
  return (
    <SectionCard
      number={stepNumber}
      title="Bảo vệ tài khoản & Chống spam đăng bài"
      description="Chia lô nhóm độc lập, giãn cách khởi chạy, tương tác đệm và tự tạm dừng khi gặp lỗi liên tiếp."
      className="relative z-10"
    >
      <div className="grid gap-3 lg:grid-cols-2">
        <fieldset className="min-w-0">
          <legend className="mb-1.5 text-sm font-semibold text-slate-600">
            Lệch pha khởi chạy giữa các nick (giây)
          </legend>
          <div className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-2">
            <NumericSetting
              id="group-phase-min"
              label="Lệch pha tối thiểu (giây)"
              hideLabel
              value={phaseMin}
              onChange={setPhaseMin}
              onAfterBlur={(clamped) => {
                const curMax = Number(phaseMax);
                if (!Number.isNaN(curMax) && Number(clamped) > curMax) {
                  setPhaseMax(clamped);
                }
              }}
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
              onAfterBlur={(clamped) => {
                const curMin = Number(phaseMin);
                if (!Number.isNaN(curMin) && Number(clamped) < curMin) {
                  setPhaseMin(clamped);
                }
              }}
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
    </SectionCard>
  );
}
