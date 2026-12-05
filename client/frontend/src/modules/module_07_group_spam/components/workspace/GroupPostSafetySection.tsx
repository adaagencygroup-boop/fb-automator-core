"use client";
import React from "react";
import { Input as SharedInput } from "@/components/ui/input";
const Input = SharedInput as any;
import { CheckLabel, SectionCard } from "../common";
function NumericSetting({ label, value, onChange, onAfterBlur, min = 0, max, disabled, id, hideLabel = false }: { label: string; value: number | string; onChange: (value: string) => void; onAfterBlur?: (value: string) => void; min?: number; max: number; disabled?: boolean; id: string; hideLabel?: boolean }) {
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
  actionType = "POST",
}) {
  const isComment = actionType === "COMMENT";
  return (
    <SectionCard
      number={stepNumber}
      title={isComment ? "Bảo vệ tài khoản và hạn chế bình luận lặp" : "Bảo vệ tài khoản và chống spam khi đăng bài"}
      description={isComment
        ? "Giãn cách thời điểm bắt đầu giữa các tài khoản, tương tác tự nhiên trước khi bình luận và tự tạm dừng nếu liên tục gặp lỗi."
        : "Tự động chia nhỏ danh sách nhóm, giãn cách thời điểm bắt đầu giữa các tài khoản, tương tác tự nhiên trước khi đăng và tự tạm dừng nếu liên tục bị chặn."}
      className="relative z-10"
    >
      <div className="grid gap-3 lg:grid-cols-2">
        <fieldset className="min-w-0">
          <legend className="mb-1.5 text-sm font-semibold text-slate-600">
            Giãn cách thời điểm bắt đầu giữa các tài khoản (giây)
          </legend>
          <div className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-2">
            <NumericSetting
              id="group-phase-min"
              label="Thời gian giãn cách tối thiểu (giây)"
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
              label="Thời gian giãn cách tối đa (giây)"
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
          label={isComment ? "Tự động tạm dừng sau số lỗi bình luận liên tiếp" : "Tự động tạm dừng sau số lỗi bị chặn liên tiếp"}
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
          {isComment
            ? "Tương tác tự nhiên trước khi bình luận (lướt bảng tin từ 20 đến 40 giây và bấm thích từ 1 đến 2 bài viết)"
            : "Tương tác tự nhiên trước khi đăng (lướt bảng tin từ 20 đến 40 giây và bấm thích từ 1 đến 2 bài viết)"}
        </CheckLabel>
        <CheckLabel
          checked={Boolean(transformContent)}
          onCheckedChange={(checked) => setTransformContent?.(Boolean(checked))}
        >
          {isComment
            ? "Tự động làm mới nội dung và hình ảnh bình luận để hạn chế nội dung trùng lặp"
            : "Tự động làm mới nội dung và hình ảnh (trộn câu chữ ngẫu nhiên, thêm ký tự ẩn chống trùng lặp, xóa thông tin gốc và cắt nhẹ viền ảnh)"}
        </CheckLabel>
      </div>
    </SectionCard>
  );
}
