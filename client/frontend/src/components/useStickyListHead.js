"use client";
import { useCallback, useEffect, useRef, useState } from "react";
export default function useStickyListHead() {
  const headRef = useRef(null);
  const boxRef = useRef(null);
  const [boxEl, setBoxEl] = useState(null);
  const [headHeight, setHeadHeight] = useState(0);
  const [headStuck, setHeadStuck] = useState(false);
  const [tableFits, setTableFits] = useState(false);
  const setTableBox = useCallback((el) => {
    boxRef.current = el;
    setBoxEl(el);
  }, []);
  useEffect(() => {
    const head = headRef.current;
    const box = boxRef.current;
    const scroller = head?.closest("main");
    if (!head || !scroller) return undefined;
    const check = () => {
      const padTop = parseFloat(getComputedStyle(scroller).paddingTop) || 0;
      const offset = head.getBoundingClientRect().top - scroller.getBoundingClientRect().top;
      setHeadStuck(scroller.scrollTop > 0 && offset <= padTop + 1);
      setHeadHeight(head.offsetHeight);
      const table = box?.querySelector("table");
      if (box && table) setTableFits(table.offsetWidth <= box.clientWidth + 1);
    };
    check();
    scroller.addEventListener("scroll", check, { passive: true });
    window.addEventListener("resize", check);
    const ro = typeof ResizeObserver === "function" ? new ResizeObserver(check) : null;
    ro?.observe(head);
    if (box) ro?.observe(box);
    return () => {
      scroller.removeEventListener("scroll", check);
      window.removeEventListener("resize", check);
      ro?.disconnect();
    };
  }, [boxEl]);
  return { headRef, setTableBox, headHeight, headStuck, tableFits };
}
export const STUCK_COVER =
  "before:pointer-events-none before:absolute before:-inset-x-px before:-top-6 before:h-6 before:bg-[#F4F7FC] before:content-['']";