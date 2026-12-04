import { getSessionUserId } from "@/services/sessionIdentity.mjs";
import { getScanSessionDetail } from "../service";
const PREFIX = "page_scanner_last_scan";
const keyOf = (feature) => `${PREFIX}:${getSessionUserId() || "anon"}:${feature}`;
export function loadScanState(feature) {
  try {
    const parsed = JSON.parse(localStorage.getItem(keyOf(feature)) || "null");
    return parsed && typeof parsed === "object" ? parsed : null;
  } catch {
    return null;
  }
}
export function saveScanState(feature, patch) {
  const next = { ...loadScanState(feature), ...patch };
  try {
    localStorage.setItem(keyOf(feature), JSON.stringify(next));
  } catch {
    try {
      localStorage.setItem(keyOf(feature), JSON.stringify({ ...next, upload: null }));
    } catch {
    }
  }
}
export function clearScanState(feature) {
  try {
    localStorage.removeItem(keyOf(feature));
  } catch {
  }
}
export async function fetchSavedSessions(feature, sessionIds) {
  const ids = (sessionIds || []).filter(Boolean);
  if (!ids.length) return [];
  const results = await Promise.allSettled(ids.map((id) => getScanSessionDetail(id)));
  const sessions = results.filter((r) => r.status === "fulfilled" && r.value?.id).map((r) => r.value);
  if (!sessions.length && results.every((r) => r.reason?.status === 404)) clearScanState(feature);
  return sessions.sort((a, b) => a.id - b.id);
}