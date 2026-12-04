"use client";
import { useCallback } from "react";
const MAX_DEPTH = 4;
function isClipped(el) {
  return el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1;
}
export function useOverflowTooltip() {
  return useCallback((event) => {
    let el = event.target;
    for (let depth = 0; el && depth < MAX_DEPTH; depth += 1, el = el.parentElement) {
      if (!(el instanceof HTMLElement)) continue;
      if (el.hasAttribute("title") || el.closest("[title]")) return;
      if (["INPUT", "TEXTAREA", "SELECT", "BUTTON"].includes(el.tagName)) return;
      const style = window.getComputedStyle(el);
      const clipsText =
        style.textOverflow === "ellipsis" || Number.parseInt(style.webkitLineClamp || "0", 10) > 0;
      if (!clipsText || !isClipped(el)) continue;
      const text = (el.innerText || el.textContent || "").replace(/\s+/g, " ").trim();
      if (text) el.setAttribute("title", text);
      return;
    }
  }, []);
}
export default function OverflowTooltip({ children, className = "" }) {
  const onMouseOver = useOverflowTooltip();
  return (
    <div className={className} onMouseOver={onMouseOver}>
      {children}
    </div>
  );
}