"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
export function useIncrementalList(items, step = 30) {
  const list = useMemo(() => (Array.isArray(items) ? items : []), [items]);
  const [limit, setLimit] = useState(step);
  const [sentinel, setSentinel] = useState(null);
  const sentinelRef = useCallback((el) => setSentinel(el), []);
  const slice = useMemo(() => list.slice(0, limit), [list, limit]);
  const hasMore = limit < list.length;
  useEffect(() => {
    if (!hasMore || !sentinel) return undefined;
    const io = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) {
          setLimit((l) => Math.min(l + step, list.length));
        }
      },
      { rootMargin: "200px" },
    );
    io.observe(sentinel);
    return () => io.disconnect();
  }, [hasMore, step, list.length, sentinel]);
  return { slice, sentinelRef, hasMore };
}