const GROUP_URL_RE = /(?:https?:\/\/)?(?:www\.|m\.|web\.|mbasic\.)?(?:facebook\.com|fb\.com)\/groups\/[0-9A-Za-z._-]+/gi;
const GROUP_ID_RE = /^[0-9]{9,20}$/;
const HEADER_RE = /^(stt|tt|#|tên|ten|name|link|url|nhóm|nhom|group|đường dẫn|duong dan|liên kết|lien ket|thành viên|thanh vien|members?|ghi chú|ghi chu|note)(?=$|[^\p{L}\p{N}])/iu;
export function normalizeGroupLink(raw) {
  const text = String(raw || "").trim();
  if (GROUP_ID_RE.test(text)) return `https://www.facebook.com/groups/${text}`;
  const m = text.match(/(?:facebook\.com|fb\.com)\/groups\/([0-9A-Za-z._-]+)/i);
  if (m) return `https://www.facebook.com/groups/${m[1].replace(/\.+$/, "")}`;
  return text;
}
export function extractGroupLinks(cells) {
  const list = Array.isArray(cells) ? cells : [cells];
  const found = [];
  list.forEach((cell) => {
    const text = String(cell ?? "").trim();
    if (!text) return;
    const urls = text.match(GROUP_URL_RE);
    if (urls) {
      urls.forEach((u) => found.push(normalizeGroupLink(u)));
      return;
    }
    text.split(/[\s,;\t|]+/).forEach((token) => {
      if (GROUP_ID_RE.test(token)) found.push(normalizeGroupLink(token));
    });
  });
  return found;
}
export function isHeaderRow(cells) {
  const list = (Array.isArray(cells) ? cells : String(cells || "").split(/[,;\t|]/))
    .map((c) => String(c ?? "").trim())
    .filter(Boolean);
  return list.length > 0 && list.every((c) => HEADER_RE.test(c));
}
export function parseGroupLinkRows(rows, { maxLinks = 1000 } = {}) {
  const seen = new Set();
  const out = [];
  let truncated = false;
  rows.forEach((row, idx) => {
    const cells = Array.isArray(row) ? row : [row];
    const raw = cells.map((c) => String(c ?? "").trim()).filter(Boolean).join(" · ");
    if (!raw || raw.startsWith("#")) return;
    const links = extractGroupLinks(cells);
    if (!links.length && isHeaderRow(Array.isArray(row) ? row : raw)) return;
    if (!links.length) {
      out.push({ line: idx + 1, raw, url: raw, status: "invalid", reason: "Không có link nhóm Facebook" });
      return;
    }
    links.forEach((url) => {
      if (out.filter((r) => r.status === "valid").length >= maxLinks) {
        truncated = true;
        return;
      }
      const key = url.toLowerCase();
      const status = seen.has(key) ? "duplicate" : "valid";
      seen.add(key);
      out.push({ line: idx + 1, raw, url, status });
    });
  });
  return { rows: out, truncated };
}
export function splitTextRows(text) {
  return String(text || "").replace(/^﻿/, "").split(/\r?\n/);
}