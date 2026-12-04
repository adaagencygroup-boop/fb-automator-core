"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { ACTION_LOCK_MS, createActionLock } from "./actionLock.mjs";
export function useActionLock(minMs = ACTION_LOCK_MS) {
  const [busy, setBusy] = useState(false);
  const [running, setRunning] = useState(false);
  const mountedRef = useRef(true);
  const lockRef = useRef(null);
  if (!lockRef.current) {
    lockRef.current = createActionLock({
      minMs,
      onBusyChange: (value) => {
        if (mountedRef.current) setBusy(value);
      },
      onRunningChange: (value) => {
        if (mountedRef.current) setRunning(value);
      },
    });
  }
  useEffect(() => {
    mountedRef.current = true;
    const lock = lockRef.current;
    return () => {
      mountedRef.current = false;
      lock.dispose();
    };
  }, []);
  const run = useCallback((fn, ...args) => lockRef.current.run(fn, ...args), []);
  return [busy, run, running];
}
export default useActionLock;