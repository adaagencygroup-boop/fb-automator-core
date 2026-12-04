export const PAGE_NAME_MAX = 75;
export const ADDRESS_MAX = 60;
export const PHONE_DIGITS = 10;
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
export function normalizePhone(value) {
  return String(value || "").replace(/[\s.\-()]/g, "");
}
export function rowIssues(page) {
  const issues = [];
  const name = String(page?.page_name || "").trim();
  if (!name) issues.push("Thiếu tên page");
  else if (name.length > PAGE_NAME_MAX) issues.push(`Tên page quá ${PAGE_NAME_MAX} ký tự`);
  const phone = normalizePhone(page?.phone);
  if (!phone) issues.push("Thiếu SĐT");
  else if (!new RegExp(`^\\d{${PHONE_DIGITS}}$`).test(phone)) {
    issues.push(`SĐT phải đúng ${PHONE_DIGITS} chữ số`);
  }
  const email = String(page?.email || "").trim();
  if (!email) issues.push("Thiếu email");
  else if (!EMAIL_RE.test(email)) issues.push("Sai email");
  const address = String(page?.address || "").trim();
  if (!address) issues.push("Thiếu địa chỉ");
  else if (address.length > ADDRESS_MAX) issues.push(`Địa chỉ quá ${ADDRESS_MAX} ký tự`);
  return issues;
}
export function guessDelimiter(line) {
  return ["|", "\t", ";", ","].find((item) => line.includes(item)) || null;
}
export function splitLine(line, forced) {
  const trimmed = String(line ?? "").trim();
  if (!trimmed) return null;
  const delimiter = forced || guessDelimiter(trimmed);
  const parts = delimiter ? trimmed.split(delimiter).map((part) => part.trim()) : [trimmed];
  return {
    page_name: parts[0] || "",
    phone: parts[1] || "",
    email: parts[2] || "",
    address: parts[3] || "",
  };
}
export function annotateLines(text, delimiter) {
  return String(text ?? "")
    .split(/\r?\n/)
    .map((raw, index) => {
      const page = splitLine(raw, delimiter);
      if (!page || !page.page_name) return { index, raw, page: null, issues: [] };
      return { index, raw, page, issues: rowIssues(page) };
    });
}