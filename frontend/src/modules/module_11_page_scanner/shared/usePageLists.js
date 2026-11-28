"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { getPageLists, getFollowerLists, PAGE_LISTS_EVENT, FOLLOWER_LISTS_EVENT } from "../service";

/**
 * Danh mục page đã lưu (DB). Tự tải lại khi màn nào đó tạo / lưu / xoá danh mục
 * (service bắn PAGE_LISTS_EVENT sau mỗi lệnh ghi).
 * kind="follower" → danh mục follower (FOLLOWER_LISTS_EVENT).
 */
export function usePageLists({ enabled = true, kind = "page" } = {}) {
  const isFollower = kind === "follower";
  const eventName = isFollower ? FOLLOWER_LISTS_EVENT : PAGE_LISTS_EVENT;
  const [lists, setLists] = useState([]);
  const [loading, setLoading] = useState(false);
  const seqRef = useRef(0);

  const reload = useCallback(async () => {
    const seq = ++seqRef.current;
    setLoading(true);
    try {
      const items = await (isFollower ? getFollowerLists() : getPageLists());
      if (seq === seqRef.current) setLists(items);
      return items;
    } catch (err) {
      console.error("[PageScanner] tải danh mục page lỗi:", err);
      return null;
    } finally {
      if (seq === seqRef.current) setLoading(false);
    }
  }, [isFollower]);

  useEffect(() => {
    if (!enabled) return undefined;
    reload();
    const onChange = () => reload();
    window.addEventListener(eventName, onChange);
    return () => window.removeEventListener(eventName, onChange);
  }, [enabled, reload, eventName]);

  return { lists, loading, reload };
}
