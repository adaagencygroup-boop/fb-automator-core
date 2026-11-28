"use client";

/**
 * Mảnh giao diện dùng chung cho modal "Chi tiết phiên" ở Lịch sử quét page (module 11)
 * và Lịch sử quét profile (module 13): thời gian, ô số liệu, tài khoản, tab, trạng thái trống.
 */
import React, { useEffect, useState } from "react";
import { Check, Copy } from "lucide-react";
import { toast } from "@/lib/toast";
import { getAccounts } from "@/modules/module_02_account_manager/service";

const fmtNum = (n) => Number(n || 0).toLocaleString("vi-VN");
const two = (n) => String(n).padStart(2, "0");

export function formatDuration(seconds) {
  const t = Math.max(0, Math.round(Number(seconds) || 0));
  const h = Math.floor(t / 3600);
  const m = Math.floor((t % 3600) / 60);
  if (h) return `${h}h ${two(m)}m ${two(t % 60)}s`;
  return m ? `${two(m)}m ${two(t % 60)}s` : `${t}s`;
}

const toDate = (dt) => {
  if (!dt) return null;
  const d = new Date(dt);
  return Number.isNaN(d.getTime()) ? null : d;
};
const hhmm = (d) => `${two(d.getHours())}:${two(d.getMinutes())}`;
const ddmmyyyy = (d) => `${two(d.getDate())}/${two(d.getMonth() + 1)}/${d.getFullYear()}`;

/** "02:13 → 02:28 · 29/11/2026 · 15m 02s" (khác ngày thì ghi đủ ngày hai đầu) */
export function TimeRange({ start, end, durationSeconds, live }) {
  const s = toDate(start);
  if (!s) return null;
  const e = live ? null : toDate(end);
  let text;
  if (live) text = `${hhmm(s)} · ${ddmmyyyy(s)} · đang chạy`;
  else if (e && ddmmyyyy(e) !== ddmmyyyy(s)) text = `${hhmm(s)} ${ddmmyyyy(s)} → ${hhmm(e)} ${ddmmyyyy(e)}`;
  else text = `${hhmm(s)}${e ? ` → ${hhmm(e)}` : ""} · ${ddmmyyyy(s)}`;
  const dur = !live && Number(durationSeconds) > 0 ? ` · ${formatDuration(durationSeconds)}` : "";
  return <span className="whitespace-nowrap text-[11px] text-slate-500">{text}{dur}</span>;
}

/* ─── Tên tài khoản (module 02) — tải 1 lần, dùng lại 60 giây ─── */
let accountsCache = { at: 0, promise: null };
function loadAccountNames() {
  if (!accountsCache.promise || Date.now() - accountsCache.at > 60_000) {
    accountsCache = {
      at: Date.now(),
      promise: getAccounts()
        .then((list) => {
          const m = new Map();
          (list || []).forEach((a) => {
            if (a?.uid) m.set(String(a.uid), String(a.profile_name || a.name || "").trim());
          });
          return m;
        })
        .catch(() => {
          accountsCache = { at: 0, promise: null };
          return new Map();
        }),
    };
  }
  return accountsCache.promise;
}

/** Map uid → tên nick (rỗng khi chưa tải xong / không có) */
export function useAccountNames() {
  const [names, setNames] = useState(() => new Map());
  useEffect(() => {
    let alive = true;
    loadAccountNames().then((m) => alive && setNames(m));
    return () => {
      alive = false;
    };
  }, []);
  return names;
}

const initials = (name) =>
  String(name || "FB")
    .trim()
    .split(/\s+/)
    .slice(-2)
    .map((w) => w[0] || "")
    .join("")
    .toUpperCase() || "FB";

function CopyUid({ uid }) {
  const [done, setDone] = useState(false);
  const copy = async (e) => {
    e.stopPropagation();
    try {
      await navigator.clipboard.writeText(uid);
      setDone(true);
      setTimeout(() => setDone(false), 1500);
    } catch {
      toast.error("Không sao chép được UID.");
    }
  };
  return (
    <button type="button" onClick={copy} title="Sao chép UID" aria-label="Sao chép UID" className="rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-600">
      {done ? <Check className="size-3 text-emerald-600" /> : <Copy className="size-3" />}
    </button>
  );
}

/** Chip tài khoản: chữ cái đầu + tên nick + UID nhỏ + nút sao chép */
export function AccountChips({ uids = [], names, max = 4 }) {
  const list = [...new Set((uids || []).map((u) => String(u || "").trim()).filter(Boolean))];
  if (!list.length) return <span className="text-[11px] text-slate-400">—</span>;
  const shown = list.slice(0, max);
  const rest = list.slice(max);
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {shown.map((uid) => {
        const name = names?.get(uid) || "";
        return (
          <span key={uid} className="inline-flex max-w-[260px] items-center gap-1.5 rounded-full border border-slate-200 bg-white py-0.5 pl-0.5 pr-1.5">
            <span className="flex size-5 shrink-0 items-center justify-center rounded-full bg-blue-100 text-[8px] font-bold text-blue-700">{initials(name || uid)}</span>
            <span className="truncate text-[11px] font-semibold text-slate-700" title={name || uid}>
              {name || "Nick không còn trong danh sách"}
            </span>
            <span className="font-mono text-[10px] text-slate-400">{uid}</span>
            <CopyUid uid={uid} />
          </span>
        );
      })}
      {rest.length ? (
        <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-[10px] font-semibold text-slate-500" title={rest.map((u) => names?.get(u) || u).join(", ")}>
          +{rest.length} nick
        </span>
      ) : null}
    </div>
  );
}

/**
 * Hàng ô số liệu. item: { key, label, value, unit?, color?, hint?, progress? (0..1), onClick?, active? }
 * Có onClick → ô bấm được (dùng làm bộ lọc).
 */
export function StatGrid({ items }) {
  const n = items.length;
  return (
    <div
      className="grid grid-cols-2 gap-px border-b border-slate-100 bg-slate-100 sm:grid-cols-[repeat(var(--n),minmax(0,1fr))]"
      style={{ "--n": n }}
    >
      {items.map((it) => {
        const Tag = it.onClick ? "button" : "div";
        const pct = it.progress != null ? Math.max(0, Math.min(1, it.progress)) : null;
        return (
          <Tag
            key={it.key || it.label}
            {...(it.onClick ? { type: "button", onClick: it.onClick, "aria-pressed": Boolean(it.active) } : {})}
            title={it.hint}
            className={`relative bg-slate-50 px-4 py-3.5 text-center ${
              it.onClick ? "cursor-pointer transition-colors hover:bg-white" : ""
            } ${it.active ? "!bg-white shadow-[inset_0_-2px_0_#2563EB]" : ""}`}
          >
            <p className={`text-xl font-bold leading-7 ${it.color || "text-slate-700"}`}>
              {typeof it.value === "number" ? fmtNum(it.value) : it.value}
              {it.unit ? <span className="ml-1 text-xs font-semibold text-slate-400">{it.unit}</span> : null}
            </p>
            <p className="mt-0.5 text-[10px] font-medium text-slate-500">{it.label}</p>
            {pct != null ? (
              <div className="mx-auto mt-1.5 h-1 w-full max-w-[140px] overflow-hidden rounded-full bg-slate-200">
                <div className={`h-full rounded-full ${pct >= 1 ? "bg-emerald-500" : "bg-[#2563EB]"}`} style={{ width: `${pct * 100}%` }} />
              </div>
            ) : null}
          </Tag>
        );
      })}
    </div>
  );
}

/** Tab của modal chi tiết. tabs: [{ key, label, Icon }] */
export function DetailTabs({ tabs, value, onChange, right }) {
  return (
    <div className="flex items-center justify-between gap-3 border-b border-slate-100 px-6">
      <div className="flex gap-1">
        {tabs.map(({ key, label, Icon }) => (
          <button
            key={key}
            type="button"
            onClick={() => onChange(key)}
            className={`-mb-px inline-flex items-center gap-1.5 border-b-2 px-3 py-2.5 text-xs font-semibold transition-colors ${
              value === key ? "border-[#2563EB] text-[#2563EB]" : "border-transparent text-slate-500 hover:text-slate-700"
            }`}
          >
            {Icon ? <Icon className="size-3.5" /> : null}
            {label}
          </button>
        ))}
      </div>
      {right ? <div className="flex shrink-0 items-center gap-2 py-1.5">{right}</div> : null}
    </div>
  );
}

/** Nút nhỏ trên thanh tab (Xuất file / Lưu vào danh mục) */
export function ToolbarButton({ icon: Icon, children, onClick, disabled, tone = "slate", title }) {
  const tones = {
    slate: "border-slate-200 bg-white text-slate-700 hover:bg-slate-50",
    emerald: "border-emerald-200 bg-emerald-50 text-emerald-700 hover:bg-emerald-100",
  };
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      title={title}
      className={`inline-flex h-7 items-center gap-1.5 rounded-lg border px-2.5 text-[11px] font-semibold disabled:cursor-not-allowed disabled:opacity-50 ${tones[tone] || tones.slate}`}
    >
      {Icon ? <Icon className="size-3.5" /> : null}
      {children}
    </button>
  );
}

/** Trạng thái trống có giải thích + hành động */
export function DetailEmpty({ icon: Icon, title, desc, action }) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-12 text-center">
      {Icon ? (
        <span className="mb-3 flex size-10 items-center justify-center rounded-full bg-slate-100">
          <Icon className="size-5 text-slate-400" />
        </span>
      ) : null}
      <p className="text-sm font-semibold text-slate-700">{title}</p>
      {desc ? <p className="mt-1 max-w-md text-xs leading-5 text-slate-500">{desc}</p> : null}
      {action ? <div className="mt-3">{action}</div> : null}
    </div>
  );
}
