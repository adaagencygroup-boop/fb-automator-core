export function keywordKey(text) {
  return String(text || "")
    .trim()
    .replace(/\s+/g, " ")
    .toLocaleLowerCase("vi");
}
function targetsFor(word, labels) {
  const k = keywordKey(word);
  const hit = [...new Set(labels.filter((label) => keywordKey(label) === k))];
  return hit.length ? hit : [word];
}
export function mergeCapacityStats(current, entries, words = []) {
  const next = { ...current };
  entries.forEach(([word, cell]) => {
    targetsFor(word, words).forEach((label) => {
      next[label] = cell;
    });
  });
  return next;
}
export function markScanStarted(current, words, quotas = {}) {
  const next = { ...current };
  words.forEach((word) => {
    const prev = current[word] || { count: "—", status: "idle" };
    next[word] = {
      ...prev,
      checkStatus: prev.checkStatus || prev.status,
      status: "idle",
      scanned: 0,
      scanLimit: Number(quotas[word]) || 30,
    };
  });
  return next;
}
export function restoreAfterStartFailed(current, words) {
  const next = { ...current };
  words.forEach((word) => {
    const prev = current[word] || { count: "—" };
    const { scanned: _s, scanLimit: _l, checkStatus, ...rest } = prev;
    next[word] = { ...rest, status: checkStatus || "idle" };
  });
  return next;
}
export function applyScanProgress(current, remoteStats, jobStatus) {
  const next = { ...current };
  Object.entries(remoteStats || {}).forEach(([word, row]) => {
    let st = "idle";
    if (row?.status === "running") st = "running";
    else if (row?.status === "done") st = "done";
    else if (row?.status === "stopped" || row?.status === "error") st = row.status;
    else if (jobStatus === "paused" && row?.status === "idle") st = "paused";
    targetsFor(word, Object.keys(next)).forEach((label) => {
      next[label] = {
        ...(next[label] || { count: "—" }),
        status: st,
        scanned: Number(row?.count) || 0,
        scanLimit: Number(row?.limit) || null,
      };
    });
  });
  return next;
}
export const fmtNum = (n) => Number(n || 0).toLocaleString("vi-VN");
export function capacityCell(row) {
  const started = row?.count !== null && row?.count !== undefined;
  if (!started) return { count: "…", detail: "", status: row?.status || "idle" };
  const total = Number(row.total) || 0;
  const ok = Number(row.count) || 0;
  const fresh = Number(row.fresh) || 0;
  const filtered = Math.max(0, total - ok);
  const inDb = Math.max(0, ok - fresh);
  return {
    count: `${fmtNum(ok)} nhóm`,
    lines: [
      { label: "Tổng số nhóm tìm thấy", value: `${fmtNum(total)} nhóm` },
      filtered
        ? { label: "Đã loại bỏ", value: `${fmtNum(filtered)} nhóm`, hint: "riêng tư hoặc ít thành viên" }
        : null,
      inDb ? { label: "Đã có trong danh sách", value: `${fmtNum(inDb)} nhóm` } : null,
    ].filter(Boolean),
    note: [row.reason || null, row.checked_at ? `Kiểm tra lúc ${row.checked_at}` : null].filter(Boolean).join(" · "),
    detail: [
      `Facebook tìm thấy ${fmtNum(total)} nhóm`,
      filtered ? `loại ${fmtNum(filtered)} nhóm riêng tư hoặc ít thành viên` : null,
      inDb
        ? `${fmtNum(inDb)} nhóm đã có trong Danh sách nhóm quét, còn ${fmtNum(fresh)} nhóm chưa quét`
        : "tất cả đều là nhóm chưa quét",
      row.reason || null,
      row.checked_at ? `kiểm tra lúc ${row.checked_at}` : null,
    ]
      .filter(Boolean)
      .join(" · "),
    status: row.status || "done",
    cached: Boolean(row.cached),
  };
}
export function keywordPhase(cell) {
  const status = cell?.status || "idle";
  if (status === "paused" || status === "stopped" || status === "error") return status;
  if (cell?.scanned != null) {
    if (status === "running") return "scanning";
    if (status === "done") return "scanned";
    return "checked";
  }
  if (status === "running") return "checking";
  if (cell?.count === "…") return "queued";
  return isKeywordChecked(cell) ? "checked" : "unchecked";
}
export function isKeywordChecked(cell) {
  if (!cell || typeof cell.count !== "string" || !/nhóm$/.test(cell.count)) return false;
  return (cell.checkStatus || cell.status) === "done";
}