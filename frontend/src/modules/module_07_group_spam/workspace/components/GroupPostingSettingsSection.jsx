"use client";

import React, { useState } from "react";
import { CalendarDays, Clock3, Plus, X } from "lucide-react";
import { Input } from "@/components/ui/input";
import CustomSelect from "@/components/ui/custom-select";
import { SectionCard, CheckLabel } from "../../shared/components";

const addDaysToDateInput = (offset) => {
  const d = new Date();
  d.setDate(d.getDate() + offset);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

const formatDateVi = (dateStr) => {
  if (!dateStr || !/^\d{4}-\d{2}-\d{2}$/.test(dateStr)) return dateStr || "";
  const [y, m, d] = dateStr.split("-");
  return `${d}/${m}/${y}`;
};

const formatIsoDateTimeVi = (isoStr) => {
  if (!isoStr) return "Chưa xác định";
  const parsed = new Date(isoStr);
  if (Number.isNaN(parsed.getTime())) return isoStr;
  return parsed.toLocaleString("vi-VN", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
};

export default function GroupPostingSettingsSection({
  scheduleEnabled,
  setScheduleEnabled,
  onToggleSchedule,
  scheduleDate,
  setScheduleDate,
  minScheduleDate,
  delayMin,
  setDelayMin,
  delayMax,
  setDelayMax,
  delayUnit,
  setDelayUnit,
  scheduleTimes,
  setScheduleTimes,
  commentsPerGroup,
  setCommentsPerGroup,
  selectedAccountCount = 0,
  activeGroupsCount = 0,
  scheduledJobs = [],
  onCancelScheduledJob,
  cancellingScheduledId = null,
  isLocked = false,
  stepNumber = "7",
  showCommentLimit = true,
  contentType = "post",
}) {
  const [duplicateTimeWarning, setDuplicateTimeWarning] = useState(false);
  const hasDuplicateTimes = new Set(scheduleTimes.filter(Boolean)).size !== scheduleTimes.filter(Boolean).length;
  const minDelay = delayUnit === "minutes" ? 1 : 10;
  const maxDelay = 60;
  const limitDelay = (value, setter) => {
    if (value === "") return setter("");
    const parsed = Number(value);
    setter(Number.isFinite(parsed) ? String(Math.min(maxDelay, parsed)) : "");
  };
  const normalizeDelay = (value, setter) => {
    const parsed = Number(value);
    setter(Number.isFinite(parsed) ? String(Math.min(maxDelay, Math.max(minDelay, parsed))) : String(minDelay));
  };
  const changeDelayUnit = (nextUnit) => {
    if (nextUnit === delayUnit) return;
    setDelayMin(nextUnit === "minutes" ? "1" : "10");
    setDelayMax("60");
    setDelayUnit(nextUnit);
  };
  const addScheduleTime = () => {
    const [hours, minutes] = (scheduleTimes.at(-1) || "08:00").split(":").map(Number);
    const total = (hours * 60 + minutes + 60) % 1440;
    const next = `${String(Math.floor(total / 60)).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}`;
    if (scheduleTimes.includes(next)) {
      setDuplicateTimeWarning(true);
      return;
    }
    setDuplicateTimeWarning(false);
    setScheduleTimes((current) => [...current, next]);
  };
  const actionLabel = contentType === "comment" ? "bình luận" : "đăng bài";
  return (
    <SectionCard
      number={stepNumber}
      title={`Thời gian giãn cách và lịch ${actionLabel}`}
      description={`Thiết lập thời gian nghỉ giữa các lượt ${actionLabel} và chọn thời điểm bắt đầu chiến dịch.`}
      aside={(
        <span className={`rounded-full border px-2.5 py-1 text-xs font-medium uppercase ${scheduleEnabled
          ? "border-blue-200 bg-blue-50 text-primary"
          : "border-slate-200 bg-slate-50 text-slate-500"
          }`}
        >
          {scheduleEnabled ? "Đã bật hẹn giờ" : "Chạy ngay"}
        </span>
      )}
    >
      <div className="grid gap-3 lg:grid-cols-2">
        <div className="rounded-lg border border-slate-200 bg-slate-50/50 p-4">
          <div className="mb-3 flex items-center justify-between gap-3">
            <div className="flex min-w-0 items-center gap-2">
              <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-blue-50 text-primary">
                <Clock3 size={16} />
              </span>
              <div className="min-w-0">
                <p className="text-base font-semibold text-slate-700">Thời gian nghỉ giữa các lượt {actionLabel}</p>
                <p className="text-xs text-slate-400">Hệ thống sẽ chờ ngẫu nhiên trong khoảng này trước khi chuyển sang nhóm tiếp theo</p>
              </div>
            </div>
            <div className="w-[100px] shrink-0">
              <CustomSelect
                value={delayUnit}
                onChange={changeDelayUnit}
                options={[
                  { value: "seconds", label: "Giây" },
                  { value: "minutes", label: "Phút" },
                ]}
                disabled={isLocked}
                size="sm"
                buttonClassName="h-8 border-slate-200 bg-white px-2.5 text-xs font-medium text-slate-600"
              />
            </div>
          </div>

          <div className="grid grid-cols-[1fr_auto_1fr] items-end gap-2">
            <label className="space-y-1.5">
              <span className="block text-xs font-medium text-slate-500">Từ</span>
              <Input
                type="number"
                min={minDelay}
                max={maxDelay}
                step={delayUnit === "minutes" ? "0.1" : "1"}
                value={delayMin}
                onChange={(event) => limitDelay(event.target.value, setDelayMin)}
                onBlur={() => normalizeDelay(delayMin, setDelayMin)}
                disabled={isLocked}
                className="h-9 bg-white text-center text-xs"
              />
            </label>
            <span className="pb-2 text-sm text-slate-400">–</span>
            <label className="space-y-1.5">
              <span className="block text-xs   font-medium text-slate-500">
                Đến ({delayUnit === "minutes" ? "phút" : "giây"})
              </span>
              <Input
                type="number"
                min={minDelay}
                max={maxDelay}
                step={delayUnit === "minutes" ? "0.1" : "1"}
                value={delayMax}
                onChange={(event) => limitDelay(event.target.value, setDelayMax)}
                onBlur={() => normalizeDelay(delayMax, setDelayMax)}
                disabled={isLocked}
                className="h-9 bg-white text-center text-xs"
              />
            </label>
          </div>
        </div>

        <div className="rounded-lg border border-slate-200 bg-slate-50/50 p-4">
          <div className="mb-3 flex items-center justify-between gap-3">
            <div className="flex min-w-0 items-center gap-2">
              <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-blue-50 text-primary">
                <CalendarDays className="size-4" />
              </span>
              <div className="min-w-0">
                <p className="text-base font-semibold text-slate-700">Thời điểm bắt đầu</p>
                <p className="text-xs text-slate-400">Chọn ngày và khung giờ tự động chạy</p>
              </div>
            </div>
            <div className={isLocked ? "pointer-events-none opacity-60" : ""}>
              <CheckLabel checked={scheduleEnabled} onCheckedChange={onToggleSchedule || setScheduleEnabled}>
                Hẹn giờ
              </CheckLabel>
            </div>
          </div>

          <div className={`transition-opacity ${scheduleEnabled ? "opacity-100" : "pointer-events-none opacity-40"}`}>
            {typeof setScheduleDate === "function" && (
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-md border border-slate-200/80 bg-white px-3 py-2">
                <span className="text-xs font-medium text-slate-600">Ngày chạy</span>
                <div className="flex flex-wrap items-center gap-1.5">
                  {[
                    { label: "Hôm nay", value: addDaysToDateInput(0) },
                    { label: "Ngày mai", value: addDaysToDateInput(1) },
                  ].map((preset) => {
                    const active = scheduleDate === preset.value;
                    return (
                      <button
                        key={preset.label}
                        type="button"
                        disabled={isLocked || !scheduleEnabled}
                        onClick={() => setScheduleDate(preset.value)}
                        className={`rounded-md border px-2.5 py-1 text-xs font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${active ? "border-blue-300 bg-blue-50 text-primary" : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"}`}
                      >
                        {preset.label}
                      </button>
                    );
                  })}
                  <Input
                    type="date"
                    aria-label="Ngày chạy"
                    min={minScheduleDate || addDaysToDateInput(0)}
                    value={scheduleDate || addDaysToDateInput(0)}
                    disabled={isLocked || !scheduleEnabled}
                    onChange={(event) => setScheduleDate(event.target.value)}
                    className="h-8 w-36 bg-white text-xs"
                  />
                </div>
              </div>
            )}
            <div className="mb-2 flex items-center justify-between gap-2">
              <span className="text-xs font-medium text-slate-500">Khung giờ chạy ({scheduleTimes.length})</span>
              <button type="button" disabled={isLocked || !scheduleEnabled || scheduleTimes.length >= 12} onClick={addScheduleTime} className="inline-flex items-center gap-1 rounded-md border border-blue-200 bg-blue-50 px-2 py-1 text-xs font-semibold text-primary hover:bg-blue-100 disabled:cursor-not-allowed disabled:opacity-50">
                <Plus size={14} /> Thêm khung giờ
              </button>
            </div>
            <div className="grid gap-2 sm:grid-cols-2">
              {scheduleTimes.map((time, index) => (
                <div key={index} className="flex items-center gap-1.5">
                  <label className="relative min-w-0 flex-1">
                    <span className="sr-only">Khung giờ {index + 1}</span>
                    <Clock3 className="absolute left-3 top-1/2 size-3.5 -translate-y-1/2 text-slate-400" />
                    <Input type="time" disabled={isLocked || !scheduleEnabled} value={time} aria-invalid={Boolean(time && scheduleTimes.some((item, itemIndex) => itemIndex !== index && item === time))} onChange={(event) => {
                      const nextTime = event.target.value;
                      if (nextTime && scheduleTimes.some((item, itemIndex) => itemIndex !== index && item === nextTime)) {
                        setScheduleTimes((current) => [...current]);
                        setDuplicateTimeWarning(true);
                        return;
                      }
                      setDuplicateTimeWarning(false);
                      setScheduleTimes((current) => current.map((item, itemIndex) => itemIndex === index ? nextTime : item));
                    }} className={`h-9 bg-white pl-9 text-xs ${time && scheduleTimes.some((item, itemIndex) => itemIndex !== index && item === time) ? "border-red-400" : ""}`} />
                  </label>
                  <button type="button" aria-label={`Xóa khung giờ ${index + 1}`} disabled={isLocked || !scheduleEnabled || scheduleTimes.length === 1} onClick={() => { setDuplicateTimeWarning(false); setScheduleTimes((current) => current.filter((_, itemIndex) => itemIndex !== index)); }} className="flex size-9 shrink-0 items-center justify-center rounded-md border border-slate-200 bg-white text-slate-400 hover:text-red-600 disabled:cursor-not-allowed disabled:opacity-40">
                    <X size={15} />
                  </button>
                </div>
              ))}
            </div>
            {scheduleEnabled && (duplicateTimeWarning || hasDuplicateTimes) && <p role="alert" className="mt-2 text-xs text-red-600">Khung giờ này đã được chọn. Vui lòng chọn giờ khác.</p>}
            {scheduleEnabled && (
              <p className="mt-2 text-xs text-slate-400">
                Chiến dịch sẽ chạy một lượt tại mỗi khung giờ đã chọn vào ngày {formatDateVi(scheduleDate || addDaysToDateInput(0))} (giờ địa phương).
              </p>
            )}
          </div>
        </div>
      </div>
      {contentType === "post" && (
        <p className="mt-3 rounded-lg border border-blue-100 bg-blue-50/50 p-4 text-sm text-slate-700" role="status">
          <span className="font-semibold">Số nhóm dự kiến cho mỗi tài khoản: </span>
          {selectedAccountCount && activeGroupsCount
            ? `${Math.floor(activeGroupsCount / selectedAccountCount)}${activeGroupsCount % selectedAccountCount ? ` đến ${Math.ceil(activeGroupsCount / selectedAccountCount)}` : ""} nhóm (tự tính từ ${activeGroupsCount} nhóm chia cho ${selectedAccountCount} tài khoản).`
            : "Hãy chọn tài khoản và nhóm để xem số nhóm được phân bổ tự động."}
          {selectedAccountCount && activeGroupsCount
            ? selectedAccountCount > 1 && scheduleEnabled && scheduleTimes.length > 1
              ? " Các tài khoản sẽ luân phiên đổi lô nhóm ở những khung giờ tiếp theo."
              : " Mỗi tài khoản sẽ thực hiện phần nhóm của mình trong khung giờ này."
            : ""}
        </p>
      )}
      {contentType === "comment" && showCommentLimit && (
        <label className="mt-3 block rounded-lg border border-slate-200 bg-slate-50/50 p-4 text-sm font-semibold text-slate-700">
          Số bài viết bình luận ở mỗi nhóm (từ 1 đến 20)
          <Input
            type="number"
            min="1"
            max="20"
            value={commentsPerGroup}
            onChange={(event) => setCommentsPerGroup(event.target.value)}
            onBlur={() => setCommentsPerGroup(String(Math.min(20, Math.max(1, Math.trunc(Number(commentsPerGroup) || 1)))))}
            disabled={isLocked}
            className="mt-2 h-9 w-28 bg-white text-center"
          />
          <span className="mt-2 block text-xs font-normal text-slate-500">Mỗi lượt sẽ chọn những bài viết khác nhau trong nhóm; bài viết đã bình luận ở khung giờ trước sẽ được bỏ qua.</span>
        </label>
      )}
      {scheduledJobs.length > 0 && (
        <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50/60 p-4">
          <div className="mb-2 flex items-center justify-between gap-2">
            <p className="text-sm font-semibold text-slate-800">Lịch hẹn đang chờ chạy ({scheduledJobs.length})</p>
            <span className="text-xs text-slate-500">Tự động chạy kể cả khi bạn tạo chiến dịch khác</span>
          </div>
          <div className="space-y-2">
            {scheduledJobs.map((item) => {
              const slotCount = Array.isArray(item.schedule_times) ? item.schedule_times.length : 1;
              const itemActionLabel = String(item.action_type || "POST").toUpperCase() === "COMMENT" ? "Bình luận" : "Đăng bài";
              const cancelling = cancellingScheduledId === item.job_id;
              return (
                <div key={item.job_id} className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-amber-200/80 bg-white px-3 py-2 text-xs">
                  <div className="min-w-0 flex-1">
                    <p className="truncate font-semibold text-slate-800">
                      {item.campaign_name || `Chiến dịch #${item.run_number || 1}`}
                      <span className="ml-2 rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-600">{itemActionLabel}</span>
                    </p>
                    <p className="mt-0.5 text-slate-500">
                      Lượt kế tiếp: {formatIsoDateTimeVi(item.next_run_at || item.schedule_times?.[0])} · {slotCount} khung giờ
                    </p>
                  </div>
                  {typeof onCancelScheduledJob === "function" && (
                    <button
                      type="button"
                      disabled={cancelling}
                      onClick={() => onCancelScheduledJob(item.job_id)}
                      className="rounded-md border border-red-200 bg-red-50 px-2.5 py-1 text-xs font-medium text-red-700 hover:bg-red-100 disabled:cursor-not-allowed disabled:opacity-50"
                    >
                      {cancelling ? "Đang hủy..." : "Hủy lịch"}
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

    </SectionCard>
  );
}
