import Link from "next/link";
import { Field } from "./components";
import CustomSelect from "@/components/ui/custom-select";
import { Button } from "@/components/ui/button";
import { modelLabel } from "./aiModels";

export default function SavedApiSelector({ source, disabled = false, onChange, showActions = true, required = true }) {
  const configuredApis = (source.apis || []).filter((item) => item.configured);
  const options = configuredApis.map((item) => ({
    value: item.id,
    label: `${modelLabel(item.model)} (${item.hint})`,
  }));

  return (
    <div className="space-y-2">
      {source.loading ? (
        <p role="status" className="text-xs text-slate-500">Đang tải API đã cấu hình...</p>
      ) : configuredApis.length > 0 ? (
        <Field label="API đã cấu hình" required={required}>
          <CustomSelect
            value={source.selected?.id || ""}
            onChange={(val) => {
              source.select(val);
              onChange?.();
            }}
            options={options}
            placeholder="Chọn API trong Hồ sơ cá nhân"
            disabled={disabled}
            size="md"
          />
        </Field>
      ) : !source.error && (
        <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs text-amber-800">
          Chưa có API khả dụng. <Link href="/profile" className="font-semibold underline hover:text-amber-950">Thêm API trong Hồ sơ cá nhân</Link> để tạo nội dung AI.
        </div>
      )}
      {source.selectedId && !source.selected && !source.loading && configuredApis.length > 0 && (
        <p role="alert" className="text-xs text-amber-600">API đã chọn không còn khả dụng. Vui lòng chọn lại.</p>
      )}
      {source.error && (
        <div role="alert" className="flex flex-wrap items-center gap-2 text-xs text-red-600">
          <span>Không tải được cấu hình API: {source.error}</span>
          <button type="button" onClick={source.refresh} className="font-semibold underline hover:text-red-700">Tải lại</button>
        </div>
      )}
      {showActions && (
        <div className="flex items-center gap-3">
          <Link href="/profile" className="text-xs text-blue-600 hover:underline">
            Quản lý API trong Hồ sơ cá nhân
          </Link>
          <Button type="button" variant="outline" size="sm" onClick={source.refresh} disabled={disabled || source.loading}>
            Tải lại
          </Button>
        </div>
      )}
    </div>
  );
}
