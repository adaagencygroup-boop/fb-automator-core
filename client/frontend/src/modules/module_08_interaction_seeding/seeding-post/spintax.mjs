export const MAX_VARIANTS = 1_000_000;
function parse(text, start, stop) {
  let total = 1;
  let i = start;
  while (i < text.length && !stop.includes(text[i])) {
    if (text[i] === "{") {
      let optionsSum = 0;
      i += 1;
      for (;;) {
        const [n, next] = parse(text, i, "|}");
        optionsSum += n;
        i = next;
        if (i >= text.length) break;
        if (text[i] === "}") {
          i += 1;
          break;
        }
        i += 1;
      }
      total = Math.min(MAX_VARIANTS, total * Math.max(1, optionsSum));
    } else {
      i += 1;
    }
  }
  return [total, i];
}
export function countVariants(text) {
  const t = String(text || "");
  return t.trim() ? parse(t, 0, "")[0] : 0;
}
export function totalVariants(templates) {
  return Math.min(MAX_VARIANTS, (templates || []).reduce((s, t) => s + countVariants(t), 0));
}
export function hasSpintax(text) {
  return /\{[^{}]*\|[^{}]*\}/.test(String(text || ""));
}