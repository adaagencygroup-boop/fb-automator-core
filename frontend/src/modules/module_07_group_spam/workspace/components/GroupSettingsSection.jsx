"use client";

import React from "react";
import { Sparkles, Layers, Eye, EyeOff } from "lucide-react";
import { Input } from "@/components/ui/input";
import { SectionCard, Field } from "../../shared/components";
import SavedApiSelector from "../../shared/SavedApiSelector";

export default function GroupSettingsSection({
  apiSource,
  threads,
  setThreads,
  browserMode,
  setBrowserMode,
  selectedAccountCount = 0,
  settingsLoading,
  settingsFeedback,
  stepNumber = "3",
}) {
  const busy = settingsLoading;
  const maxThreads = Math.min(10, Math.max(1, selectedAccountCount));

  return (
    <SectionCard
      number={stepNumber}
      title="Cấu hình trình duyệt và kết nối trí tuệ nhân tạo"
      description="Chọn số lượng tài khoản chạy song song, cách hiển thị cửa sổ trình duyệt và kết nối viết nội dung tự động (nếu dùng)."
      className="relative z-20 !overflow-visible"
    >
      <div className="grid gap-3 lg:grid-cols-2">
        {/* Cột 1: Cấu hình Mô hình & Kết nối trí tuệ nhân tạo */}
        <div className="flex flex-col justify-between rounded-lg border border-slate-200 bg-slate-50/50 p-4">
          <div>
            <div className="mb-3 flex items-center gap-2">
              <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-purple-50 text-purple-600">
                <Sparkles className="size-4" />
              </span>
              <div className="min-w-0">
                <p className="text-base font-semibold text-slate-700">Kết nối trí tuệ nhân tạo</p>
                <p className="text-xs text-slate-500">Chỉ cần chọn khi bạn muốn hệ thống hỗ trợ viết nội dung tự động.</p>
              </div>
            </div>
            <SavedApiSelector source={apiSource} disabled={busy} showActions={false} required={false} />
          </div>
        </div>

        {/* Cột 2: Luồng chạy song song */}
        <div className="flex flex-col justify-between rounded-lg border border-slate-200 bg-slate-50/50 p-4">
          <div>
            <div className="mb-3 flex items-center gap-2">
              <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-blue-50 text-primary">
                <Layers size={16} />
              </span>
              <div className="min-w-0">
                <p className="text-base font-semibold text-slate-700">Chạy song song nhiều tài khoản</p>
                <p className="text-xs text-slate-400">Số tài khoản mở trình duyệt cùng một lúc</p>
              </div>
            </div>

            <div className="space-y-3">
              <Field label={`Số luồng chạy cùng lúc (từ 1 đến ${maxThreads})`} htmlFor="group-thread-count">
                <Input
                  id="group-thread-count"
                  type="number"
                  min="1"
                  max={maxThreads}
                  value={threads}
                  onChange={(event) => {
                    const nextValue = event.target.value;
                    if (nextValue === "") {
                      setThreads("");
                      return;
                    }
                    const nextThreads = Number(nextValue);
                    setThreads(String(Math.min(Math.max(1, nextThreads), maxThreads)));
                  }}
                  onBlur={() => setThreads(String(Math.min(maxThreads, Math.max(1, Math.trunc(Number(threads) || 1)))))}
                  disabled={busy}
                  placeholder={`Từ 1 đến ${maxThreads}`}
                  className="h-9 bg-white text-sm font-medium"
                />
                {selectedAccountCount > 10 && (
                  <p className="mt-1 text-[11px] text-slate-500">
                    Tối đa 10 tài khoản chạy song song; {selectedAccountCount - 10} tài khoản còn lại sẽ tự động xếp vào hàng đợi.
                  </p>
                )}
              </Field>
              <div>
                <p className="mb-2 text-xs font-semibold text-slate-700">Chế độ hiển thị trình duyệt</p>
                <div className="grid grid-cols-2 gap-2" role="group" aria-label="Chế độ hiển thị trình duyệt">
                  {[
                    { value: "hidden", label: "Ẩn trình duyệt", Icon: EyeOff },
                    { value: "visible", label: "Mở trình duyệt", Icon: Eye },
                  ].map(({ value, label, Icon }) => (
                    <button
                      key={value}
                      type="button"
                      aria-pressed={browserMode === value}
                      disabled={busy}
                      onClick={() => setBrowserMode(value)}
                      className={`flex min-h-10 items-center justify-center gap-2 rounded-xl border px-2 py-2 text-xs font-semibold transition-colors disabled:opacity-50 sm:text-sm ${browserMode === value
                        ? "border-primary bg-primary text-white shadow-sm"
                        : "border-primary/70 bg-white text-primary hover:bg-blue-50"
                        }`}
                    >
                      <Icon className="size-4 shrink-0" aria-hidden="true" />
                      {label}
                    </button>
                  ))}
                </div>
                <p className="mt-2 text-[11px] text-slate-500">
                  {browserMode === "hidden" ? "Chạy trình duyệt ẩn ở chế độ nền trong lúc thực hiện chiến dịch." : "Hiển thị cửa sổ trình duyệt để theo dõi trực tiếp từng tài khoản đang thao tác."}
                </p>
              </div>
            </div>
          </div>
        </div>
      </div>

      {settingsFeedback && (
        <p
          role={settingsFeedback.type === "error" ? "alert" : "status"}
          className={`mt-3 text-xs ${settingsFeedback.type === "error" ? "text-red-600" : "text-emerald-600"}`}
        >
          {settingsFeedback.message}
        </p>
      )}

    </SectionCard>
  );
}
