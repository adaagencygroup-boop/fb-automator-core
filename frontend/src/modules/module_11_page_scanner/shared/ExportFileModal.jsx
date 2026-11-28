"use client";

/**
 * Hộp thoại "Xuất file" dùng chung (theo mẫu Module 12 — quét bài viết):
 * chọn định dạng Excel (.xlsx) / CSV (.csv) / Danh sách UID (.txt) + phạm vi dữ liệu.
 * Hộp thoại "Lưu thành" được mở NGAY khi bấm Tải xuống (trước khi tải dữ liệu) để trình duyệt
 * không chặn picker vì mất user activation — người dùng luôn được chọn thư mục lưu.
 */
import React, { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Download, FileSpreadsheet, FileText, Hash, Loader2, X } from "lucide-react";
import { toast } from "@/lib/toast";
import { pickSaveTarget, writeSaveTarget } from "./saveFile.mjs";

const pad = (n) => String(n).padStart(2, "0");

/** "Đại học Phenikaa (K20)" → "Dai_hoc_Phenikaa_K20" */
export function safeFileName(name, fallback = "Export") {
  const clean = String(name || "")
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/đ/g, "d")
    .replace(/Đ/g, "D")
    .replace(/[^a-zA-Z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .slice(0, 60);
  return clean || fallback;
}

export function fileStamp(date = new Date()) {
  return `${date.getFullYear()}${pad(date.getMonth() + 1)}${pad(date.getDate())}_${pad(date.getHours())}${pad(date.getMinutes())}`;
}

/** CSV có BOM + CRLF; ô chứa , " hoặc xuống dòng được bọc nháy kép. */
export function buildCsv(headers, rows) {
  const esc = (val) => {
    const str = val == null ? "" : String(val);
    return /[",\r\n]/.test(str) ? `"${str.replace(/"/g, '""')}"` : str;
  };
  return "﻿" + [headers, ...rows].map((r) => r.map(esc).join(",")).join("\r\n");
}

/** Mỗi dòng 1 giá trị, bỏ trống & bỏ trùng. */
export function buildLineText(values) {
  const seen = new Set();
  const out = [];
  (values || []).forEach((v) => {
    const s = String(v ?? "").trim();
    if (s && !seen.has(s)) {
      seen.add(s);
      out.push(s);
    }
  });
  return out.join("\r\n");
}

const MIME = {
  xlsx: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  csv: "text/csv",
  txt: "text/plain",
};
const PICKER_TYPES = {
  xlsx: [{ description: "Tệp Excel", accept: { [MIME.xlsx]: [".xlsx"] } }],
  csv: [{ description: "Tệp CSV", accept: { [MIME.csv]: [".csv"] } }],
  txt: [{ description: "Tệp văn bản", accept: { [MIME.txt]: [".txt"] } }],
};

async function buildBlob(format, { headers, rows, widths, sheetName }, lineValues) {
  if (format === "txt") return new Blob([buildLineText(lineValues)], { type: `${MIME.txt};charset=utf-8` });
  if (format === "csv") return new Blob([buildCsv(headers, rows)], { type: `${MIME.csv};charset=utf-8` });
  const XLSX = await import("xlsx");
  const sheet = XLSX.utils.aoa_to_sheet([headers, ...rows]);
  sheet["!cols"] = headers.map((h, i) => ({ wch: widths?.[i] || Math.min(60, Math.max(8, String(h).length + 2)) }));
  const book = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(book, sheet, String(sheetName || "Sheet1").slice(0, 31));
  const data = XLSX.write(book, { bookType: "xlsx", type: "array" });
  return new Blob([data], { type: MIME.xlsx });
}

/**
 * Props:
 * - scopes: [{ id, label, count?, getRows: () => rows | Promise<rows> }] — count = 0 thì khoá lựa chọn đó.
 * - toTable(rows) → { headers, rows, widths? } — bảng cho .xlsx/.csv (giá trị UID nên là chuỗi).
 * - lineOf(row) → giá trị cho .txt (UID / ID page / link…).
 * - txtLabel: nhãn định dạng .txt.
 */
export default function ExportFileModal({
  open,
  onClose,
  title = "Xuất dữ liệu",
  scopes = [],
  defaultScope,
  toTable,
  lineOf,
  txtLabel = "Danh sách UID (.txt)",
  baseName = "Export",
  sheetName = "Du lieu",
  noun = "dòng",
}) {
  const [mounted, setMounted] = useState(false);
  const [format, setFormat] = useState("xlsx");
  const [scope, setScope] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => setMounted(true), []);

  const usable = scopes.filter((s) => s.count == null || s.count > 0);
  useEffect(() => {
    if (!open) return;
    const pref = usable.find((s) => s.id === defaultScope) || usable[0];
    setScope(pref?.id ?? null);
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => e.key === "Escape" && !busy && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, busy, onClose]);

  const formats = [
    { id: "xlsx", label: "Excel (.xlsx)", Icon: FileSpreadsheet, color: "text-emerald-600" },
    { id: "csv", label: "CSV (.csv)", Icon: FileText, color: "text-blue-600" },
    { id: "txt", label: txtLabel, Icon: Hash, color: "text-violet-600" },
  ];

  const run = async () => {
    const sc = scopes.find((s) => s.id === scope);
    if (!sc) {
      toast.warning("Chưa có dữ liệu để xuất.", { key: "m11-export-file" });
      return;
    }
    if (sc.count === 0) {
      toast.warning("Phạm vi này chưa có dữ liệu để xuất.", { key: "m11-export-file" });
      return;
    }
    setBusy(true);
    try {
      // Mở hộp thoại lưu trước mọi await chậm (giữ user activation của cú click)
      const target = await pickSaveTarget({
        suggestedName: `${safeFileName(sc.fileName || baseName)}_${fileStamp()}.${format}`,
        types: PICKER_TYPES[format],
      });
      if (target.cancelled) {
        toast.info("Đã huỷ xuất file.", { title: "XUẤT FILE", key: "m11-export-file" });
        return;
      }
      const rows = (await sc.getRows()) || [];
      if (!rows.length) {
        toast.warning("Không có dữ liệu nào để xuất với lựa chọn này.", { key: "m11-export-file" });
        return;
      }
      const blob = await buildBlob(
        format,
        format === "txt" ? {} : { ...toTable(rows), sheetName },
        format === "txt" ? rows.map(lineOf) : null,
      );
      const res = await writeSaveTarget(target, blob);
      const n = rows.length.toLocaleString("vi-VN");
      if (res.status === "saved") {
        toast.success(`Đã xuất ${n} ${noun} ra file "${res.fileName}".`, { title: "XUẤT FILE THÀNH CÔNG", key: "m11-export-file" });
      } else {
        toast.info(`Đã gửi file "${res.fileName}" (${n} ${noun}) cho trình duyệt — kiểm tra thư mục Tải xuống.`, {
          title: "XUẤT FILE",
          key: "m11-export-file",
        });
      }
      onClose();
    } catch (err) {
      const msg = String(err?.message || "");
      toast.error(
        /EBUSY|EPERM|permission|locked|NoModificationAllowed/i.test(msg)
          ? "Không thể ghi file: tệp đang được mở trong Excel. Vui lòng đóng tệp hoặc chọn tên khác."
          : msg || "Xuất file thất bại.",
        { key: "m11-export-file" },
      );
    } finally {
      setBusy(false);
    }
  };

  if (!open || !mounted) return null;
  return createPortal(
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 backdrop-blur-xs animate-in fade-in duration-150"
      onMouseDown={(e) => e.target === e.currentTarget && !busy && onClose()}
    >
      <div role="dialog" aria-modal="true" aria-label={title} className="w-full max-w-lg rounded-2xl bg-white shadow-2xl animate-in zoom-in-95 duration-150">
        <div className="flex items-center justify-between border-b border-slate-100 px-6 py-4">
          <h3 className="text-base font-bold text-slate-900">{title}</h3>
          <button type="button" onClick={onClose} disabled={busy} aria-label="Đóng" className="flex size-8 items-center justify-center rounded-lg text-slate-400 hover:bg-slate-100 hover:text-slate-600 disabled:opacity-50">
            <X className="size-4" />
          </button>
        </div>
        <div className="space-y-5 px-6 py-5">
          <div className="space-y-2">
            <p className="text-xs font-bold uppercase tracking-wide text-slate-500">Định dạng</p>
            <div className="grid gap-2">
              {formats.map(({ id, label, Icon, color }) => (
                <label
                  key={id}
                  className={`flex cursor-pointer items-center gap-3 rounded-xl border px-3 py-2.5 transition-colors ${
                    format === id ? "border-[#2563EB] bg-[#EFF6FF]" : "border-slate-200 hover:bg-slate-50"
                  }`}
                >
                  <input type="radio" className="accent-[#2563EB]" checked={format === id} onChange={() => setFormat(id)} />
                  <Icon className={`size-4 ${color}`} />
                  <span className="text-sm font-semibold text-slate-800">{label}</span>
                </label>
              ))}
            </div>
          </div>
          <div className="space-y-2">
            <p className="text-xs font-bold uppercase tracking-wide text-slate-500">Phạm vi</p>
            <div className="grid gap-1.5">
              {scopes.map((s) => {
                const disabled = s.count === 0;
                return (
                  <label key={s.id} className={`flex items-center gap-2.5 text-sm ${disabled ? "cursor-not-allowed text-slate-400" : "cursor-pointer text-slate-700"}`}>
                    <input type="radio" className="accent-[#2563EB]" disabled={disabled} checked={scope === s.id} onChange={() => setScope(s.id)} />
                    <span>
                      {s.label}
                      {s.count != null ? <b className="ml-1 font-semibold">({s.count.toLocaleString("vi-VN")})</b> : null}
                    </span>
                  </label>
                );
              })}
            </div>
          </div>
        </div>
        <div className="flex justify-end gap-2 border-t border-slate-100 px-6 py-4">
          <button type="button" onClick={onClose} disabled={busy} className="h-9 rounded-lg border border-slate-200 px-4 text-sm font-semibold text-slate-600 hover:bg-slate-50 disabled:opacity-50">
            Hủy
          </button>
          <button
            type="button"
            onClick={run}
            disabled={busy || !usable.length}
            className="inline-flex h-9 items-center gap-2 rounded-lg bg-[#2563EB] px-4 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-60"
          >
            {busy ? <Loader2 className="size-4 animate-spin" /> : <Download className="size-4" />}
            Tải xuống
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}
