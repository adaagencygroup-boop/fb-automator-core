import Link from "next/link";
import { Field } from "./common";
import { Button as SharedButton } from "@/components/ui/button";
import SharedCustomSelect from "@/components/ui/custom-select";
const CustomSelect = SharedCustomSelect as any;
const Button = SharedButton as any;

import { modelLabel } from "../models";
export default function SavedApiSelector({ source, disabled = false, onChange, showActions = true, required = true }: { source: any; disabled?: boolean; onChange?: () => void; showActions?: boolean; required?: boolean }) {
  const configuredApis = (source.apis || []).filter((item) => item.configured);
  const options = configuredApis.map((item) => ({
    value: item.id,
    label: `${modelLabel(item.model)} (${item.hint})`,
  }));
  return (
    <div className="space-y-2">
      {source.loading ? (
        <p role="status" className="text-xs text-slate-500">Đang tải danh sách kết nối đã cấu hình...</p>
      ) : configuredApis.length > 0 ? (
        <Field label="Kết nối đã cấu hình" required={required}>
          <CustomSelect
            value={source.selected?.id || ""}
            onChange={(val) => {
              source.select(val);
              onChange?.();
            }}
            options={options}
            placeholder="Chọn kết nối trong Hồ sơ cá nhân"
            disabled={disabled}
            size="md"
          />
        </Field>
      ) : !source.error && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs text-amber-800">
          Chưa có kết nối khả dụng. <Link href="/profile" className="font-semibold underline hover:text-amber-950">Thêm khóa kết nối trong Hồ sơ cá nhân</Link> để tạo nội dung tự động.
        </div>
      )}
      {source.selectedId && !source.selected && !source.loading && configuredApis.length > 0 && (
        <p role="alert" className="text-xs text-amber-600">Kết nối đã chọn không còn khả dụng. Vui lòng chọn lại.</p>
      )}
      {source.error && (
        <div role="alert" className="flex flex-wrap items-center gap-2 text-xs text-red-600">
          <span>Không tải được cấu hình kết nối: {source.error}</span>
          <button type="button" onClick={source.refresh} className="font-semibold underline hover:text-red-700">Tải lại</button>
        </div>
      )}
      {showActions && (
        <div className="flex items-center gap-3">
          <Link href="/profile" className="text-xs text-blue-600 hover:underline">
            Quản lý kết nối trong Hồ sơ cá nhân
          </Link>
          <Button type="button" variant="outline" size="sm" onClick={source.refresh} disabled={disabled || source.loading}>
            Tải lại
          </Button>
        </div>
      )}
    </div>
  );
}
