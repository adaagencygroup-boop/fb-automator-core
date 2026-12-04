export const ACTION_LOCK_MS = 1500;
export function createActionLock({
  minMs = ACTION_LOCK_MS,
  onBusyChange = () => {},
  onRunningChange = () => {},
  now = () => Date.now(),
  schedule = (fn, ms) => setTimeout(fn, ms),
  cancel = (t) => clearTimeout(t),
} = {}) {
  let locked = false;
  let running = false;
  let timer = null;
  const release = () => {
    timer = null;
    locked = false;
    onBusyChange(false);
  };
  return {
    isLocked: () => locked,
    isRunning: () => running,
    async run(fn, ...args) {
      if (locked) return undefined;
      locked = true;
      onBusyChange(true);
      const started = now();
      try {
        const result = fn(...args);
        if (result && typeof result.then === "function") {
          running = true;
          onRunningChange(true);
          return await result;
        }
        return result;
      } finally {
        if (running) {
          running = false;
          onRunningChange(false);
        }
        const wait = Math.max(0, minMs - (now() - started));
        if (timer) cancel(timer);
        if (wait > 0) timer = schedule(release, wait);
        else release();
      }
    },
    dispose() {
      if (timer) cancel(timer);
      timer = null;
      locked = false;
      running = false;
    },
  };
}