"use client";
import { useEffect, useState } from "react";
import { CloudDownload, CloudUpload, DatabaseBackup, RefreshCw, ShieldCheck, Trash2 } from "lucide-react";
import { createUserBackup, deleteUserBackup, getUserBackupStatus, restoreUserBackup } from "./service";
function formatBytes(bytes) {
  const n = Number(bytes || 0);
  if (!Number.isFinite(n) || n <= 0) return "0 B";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(2)} MB`;
}
function formatDateTime(value) {
  if (!value) return "Chưa rõ";
  const d = new Date(value);
  if (!Number.isFinite(d.getTime())) return String(value);
  return d.toLocaleString("vi-VN", { timeZone: "Asia/Ho_Chi_Minh" });
}
const SUMMARY_LABELS = [
  ["accounts", "Tài khoản FB"],
  ["pages", "Fanpage"],
  ["group_spam_campaigns", "Chiến dịch nhóm"],
  ["scanned_groups", "Nhóm đã quét"],
  ["scanned_pages", "Page đã quét"],
  ["scanned_profiles", "Profile đã quét"],
];
export default function BackupRestoreSection() {
  const [status, setStatus] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [notice, setNotice] = useState(null);
  async function loadStatus({ silent = false } = {}) {
    if (!silent) setLoading(true);
    try {
      const data = await getUserBackupStatus();
      setStatus(data || { exists: false });
    } catch (error) {
      setNotice({ error: true, text: error.message || "Không thể kiểm tra bản sao lưu." });
    } finally {
      if (!silent) setLoading(false);
    }
  }
  useEffect(() => {
    Promise.resolve().then(() => loadStatus());
  }, []);
  async function handleCreateBackup() {
    if (status?.exists) {
      const ok = window.confirm(
        "Mỗi tài khoản chỉ giữ 1 bản sao lưu trên máy chủ. Tạo bản sao lưu mới sẽ ghi đè bản hiện có. Tiếp tục?"
      );
      if (!ok) return;
    }
    setBusy("create");
    setNotice(null);
    try {
      const data = await createUserBackup();
      setStatus(data || { exists: true });
      setNotice({ text: "Đã sao lưu dữ liệu cục bộ và cài đặt lên máy chủ thành công." });
    } catch (error) {
      setNotice({ error: true, text: error.message || "Sao lưu thất bại." });
    } finally {
      setBusy("");
    }
  }
  async function handleRestoreBackup() {
    if (!status?.exists) return;
    const ok = window.confirm(
      "Khôi phục sẽ thay thế toàn bộ cơ sở dữ liệu cục bộ và file cấu hình/API key AI hiện tại bằng bản sao lưu trên máy chủ. Bạn chắc chắn muốn tiếp tục?"
    );
    if (!ok) return;
    setBusy("restore");
    setNotice(null);
    try {
      const res = await restoreUserBackup();
      const accCount = res?.summary?.accounts ?? 0;
      const reAcc = res?.reencrypt?.accounts_updated ?? 0;
      const reKey = res?.reencrypt?.m07_keys_updated ?? 0;
      const extra =
        reAcc || reKey
          ? ` Đã tự động đồng bộ mã hóa phần cứng mới (${reAcc} tài khoản, ${reKey} key AI).`
          : "";
      setNotice({
        text: `Đã khôi phục dữ liệu thành công (${accCount} tài khoản FB).${extra}`,
      });
    } catch (error) {
      setNotice({ error: true, text: error.message || "Khôi phục thất bại." });
    } finally {
      setBusy("");
    }
  }
  async function handleDeleteBackup() {
    if (!status?.exists) return;
    const ok = window.confirm("Xóa bản sao lưu hiện có trên máy chủ? Thao tác này không thể hoàn tác.");
    if (!ok) return;
    setBusy("delete");
    setNotice(null);
    try {
      await deleteUserBackup();
      setStatus({ exists: false });
      setNotice({ text: "Đã xóa bản sao lưu trên máy chủ." });
    } catch (error) {
      setNotice({ error: true, text: error.message || "Xóa bản sao lưu thất bại." });
    } finally {
      setBusy("");
    }
  }
  const summary = status?.meta?.summary || {};
  const isBusy = Boolean(busy);
  return (
    <section className="rounded-xl border border-[#e2e8f5] bg-white p-5 shadow-sm">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
        <div>
          <h3 className="text-sm font-semibold">5. Sao lưu &amp; Khôi phục dữ liệu</h3>
          <p className="mt-1 text-xs text-slate-500">
            Lưu trữ dữ liệu SQLite cục bộ, cài đặt và API key AI lên máy chủ để khôi phục khi cài lại Windows hoặc đổi máy. Mỗi tài khoản lưu 1 bản sao lưu (ghi đè khi tạo mới, tối đa 100 MB, không gồm file upload/profile Chrome).
          </p>
        </div>
        <button
          type="button"
          onClick={() => loadStatus()}
          disabled={loading || isBusy}
          className="inline-flex items-center gap-1.5 rounded-lg border border-[#dce4f3] bg-white px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-50 disabled:opacity-50"
        >
          <RefreshCw size={13} className={loading ? "animate-spin" : ""} />
          Kiểm tra
        </button>
      </div>
      {notice && (
        <p
          role={notice.error ? "alert" : "status"}
          className={`mb-4 rounded-lg p-3 text-sm ${
            notice.error ? "bg-red-50 text-red-700" : "bg-emerald-50 text-emerald-700"
          }`}
        >
          {notice.text}
        </p>
      )}
      <div className="rounded-xl border border-[#e6ecf7] bg-[#f8faff] p-4">
        {loading ? (
          <p className="text-xs text-slate-500">Đang kiểm tra trạng thái bản sao lưu trên máy chủ...</p>
        ) : status?.exists ? (
          <div className="space-y-3">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="flex items-start gap-3">
                <span className="rounded-xl bg-blue-100 p-2.5 text-blue-600">
                  <DatabaseBackup size={20} />
                </span>
                <div>
                  <p className="text-xs font-semibold text-slate-800">
                    Bản sao lưu đám mây sẵn sàng khôi phục
                  </p>
                  <p className="mt-0.5 text-xs text-slate-500">
                    Cập nhật lúc:{" "}
                    <span className="font-medium text-slate-700">
                      {formatDateTime(status.updated_at)}
                    </span>{" "}
                    · Dung lượng:{" "}
                    <span className="font-medium text-slate-700">
                      {formatBytes(status.size_bytes)}
                    </span>
                  </p>
                  {status.sha256 && (
                    <p className="mt-0.5 font-mono text-[11px] text-slate-400">
                      SHA-256: {String(status.sha256).slice(0, 16)}…
                    </p>
                  )}
                </div>
              </div>
              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-1 text-[11px] font-medium text-emerald-700">
                <ShieldCheck size={13} /> Đã đồng bộ
              </span>
            </div>
            {Object.keys(summary).length > 0 && (
              <div className="flex flex-wrap gap-2 border-t border-[#e6ecf7] pt-3">
                {SUMMARY_LABELS.filter(([k]) => summary[k] !== undefined).map(([key, label]) => (
                  <span
                    key={key}
                    className="rounded-lg border border-[#e2e8f5] bg-white px-2.5 py-1 text-xs text-slate-600"
                  >
                    {label}: <strong className="text-slate-900">{summary[key]}</strong>
                  </span>
                ))}
              </div>
            )}
          </div>
        ) : (
          <div className="flex items-center gap-3 text-xs text-slate-500">
            <DatabaseBackup size={18} className="shrink-0 text-slate-400" />
            <span>
              Chưa có bản sao lưu nào trên máy chủ. Hãy bấm <strong>Sao lưu ngay</strong> để bảo vệ dữ liệu cục bộ của bạn.
            </span>
          </div>
        )}
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-3">
        <button
          type="button"
          onClick={handleCreateBackup}
          disabled={loading || isBusy}
          className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
        >
          <CloudUpload size={14} />
          {busy === "create"
            ? "Đang sao lưu..."
            : status?.exists
            ? "Cập nhật bản sao lưu"
            : "Sao lưu ngay"}
        </button>
        <button
          type="button"
          onClick={handleRestoreBackup}
          disabled={loading || isBusy || !status?.exists}
          className="inline-flex items-center gap-2 rounded-lg border border-blue-500 bg-white px-4 py-2 text-xs font-semibold text-blue-600 hover:bg-blue-50 disabled:opacity-50"
        >
          <CloudDownload size={14} />
          {busy === "restore" ? "Đang khôi phục..." : "Khôi phục dữ liệu"}
        </button>
        {status?.exists && (
          <button
            type="button"
            onClick={handleDeleteBackup}
            disabled={loading || isBusy}
            className="ml-auto inline-flex items-center gap-1.5 rounded-lg border border-red-200 bg-white px-3 py-2 text-xs font-medium text-red-600 hover:bg-red-50 disabled:opacity-50"
          >
            <Trash2 size={14} />
            {busy === "delete" ? "Đang xóa..." : "Xóa bản sao lưu"}
          </button>
        )}
      </div>
    </section>
  );
}