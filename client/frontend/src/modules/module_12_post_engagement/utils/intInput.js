export function digitsOnly(text) {
  const s = String(text ?? "");
  const intPart = s.split(/[.,]/)[0];
  return intPart.replace(/\D/g, "");
}
export function blockNonDigitKey(event) {
  if (event.ctrlKey || event.metaKey || event.altKey) return;
  if (event.key.length === 1 && !/[0-9]/.test(event.key)) event.preventDefault();
}
export function toInt(value, fallback = 0) {
  const n = Math.floor(Number(value));
  return Number.isFinite(n) ? n : fallback;
}
export const INT_INPUT_PROPS = { type: "text", inputMode: "numeric", pattern: "[0-9]*", autoComplete: "off" };