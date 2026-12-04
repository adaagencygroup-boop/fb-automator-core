"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { cn } from "@/lib/utils";
export function useResizableWidth({ min, max, default: def, storageKey, side = "right", getAvailableMax }) {
  const ref = useRef(null);
  const handleRef = useRef(null);
  const drag = useRef(null);
  const [dragging, setDragging] = useState(false);
  const sign = side === "left" ? -1 : 1;
  const STEP = 16;
  const availRef = useRef(getAvailableMax);
  const preferredRef = useRef(def);
  useEffect(() => {
    availRef.current = getAvailableMax;
  });
  const clamp = useCallback(
    (w) => {
      let hi = max;
      if (availRef.current && ref.current) {
        const avail = availRef.current(ref.current);
        if (Number.isFinite(avail)) hi = Math.min(hi, Math.max(min, avail));
      }
      return Math.min(hi, Math.max(min, Math.round(w)));
    },
    [min, max],
  );
  const applyWidth = useCallback(
    (w, persist = false) => {
      const width = clamp(w);
      if (ref.current) {
        ref.current.style.width = `${width}px`;
        ref.current.style.flex = "0 0 auto";
      }
      handleRef.current?.setAttribute("aria-valuenow", String(width));
      if (persist) {
        preferredRef.current = width;
      }
      if (persist && storageKey) {
        try {
          localStorage.setItem(storageKey, String(width));
        } catch {
        }
      }
      return width;
    },
    [clamp, storageKey],
  );
  useEffect(() => {
    let saved = NaN;
    try {
      saved = Number(localStorage.getItem(storageKey));
    } catch {
    }
    if (saved) {
      preferredRef.current = saved;
      applyWidth(saved);
    }
  }, [applyWidth, storageKey]);
  const reclamp = useCallback(() => applyWidth(preferredRef.current), [applyWidth]);
  useEffect(() => {
    const el = ref.current;
    const parent = el?.parentElement;
    if (!parent || typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver(() => applyWidth(preferredRef.current));
    ro.observe(parent);
    return () => ro.disconnect();
  }, [applyWidth]);
  const currentWidth = () => ref.current?.getBoundingClientRect().width ?? def;
  const endDrag = () => {
    if (!drag.current) return;
    drag.current = null;
    setDragging(false);
    document.body.style.cursor = "";
    document.body.style.userSelect = "";
    applyWidth(currentWidth(), true);
  };
  const handleProps = {
    ref: handleRef,
    role: "separator",
    "aria-orientation": "vertical",
    "aria-label": "Kéo để đổi độ rộng cột",
    "aria-valuemin": min,
    "aria-valuemax": max,
    "aria-valuenow": def,
    tabIndex: 0,
    title: "Kéo để đổi độ rộng · Nhấp đúp để về mặc định",
    onPointerDown: (e) => {
      if (e.button !== 0) return;
      e.preventDefault();
      e.currentTarget.setPointerCapture(e.pointerId);
      drag.current = { startX: e.clientX, startWidth: currentWidth() };
      setDragging(true);
      document.body.style.cursor = "col-resize";
      document.body.style.userSelect = "none";
    },
    onPointerMove: (e) => {
      if (!drag.current) return;
      applyWidth(drag.current.startWidth + sign * (e.clientX - drag.current.startX));
    },
    onPointerUp: endDrag,
    onPointerCancel: endDrag,
    onLostPointerCapture: endDrag,
    onDoubleClick: () => applyWidth(def, true),
    onKeyDown: (e) => {
      const step = e.shiftKey ? STEP * 3 : STEP;
      const next = {
        ArrowLeft: currentWidth() - step,
        ArrowRight: currentWidth() + step,
        Home: min,
        End: max,
      }[e.key];
      if (next === undefined) return;
      e.preventDefault();
      applyWidth(next, true);
    },
  };
  return { ref, handleProps, dragging, reclamp };
}
export function ResizeHandle({ handleProps, dragging, side = "right" }) {
  return (
    <div
      {...handleProps}
      style={{ [side === "left" ? "left" : "right"]: "-12px" }}
      className={cn(
        "group absolute inset-y-0 z-20 w-3 cursor-col-resize outline-none flex justify-center",
      )}
    >
      <span
        className={cn(
          "h-full w-0.5 transition-colors",
          dragging ? "bg-sky-500" : "bg-transparent group-hover:bg-sky-300 group-focus-visible:bg-sky-500",
        )}
      />
    </div>
  );
}