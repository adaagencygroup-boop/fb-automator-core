import { getSessionUserId } from "../../services/sessionIdentity.mjs";
const PREFIX = "seeding_selected_uids";
function storage() {
  try {
    return globalThis.localStorage || null;
  } catch {
    return null;
  }
}
export function selectionKey(type, userId = getSessionUserId()) {
  return `${PREFIX}:${userId || "anon"}:${String(type || "").toUpperCase()}`;
}
export function loadSavedUids(type) {
  try {
    const raw = storage()?.getItem(selectionKey(type));
    if (raw == null) return null;
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.map(String).filter(Boolean) : null;
  } catch {
    return null;
  }
}
export function saveSelectedUids(type, uids) {
  try {
    storage()?.setItem(selectionKey(type), JSON.stringify((uids || []).map(String)));
  } catch {
  }
}
export function resolveInitialUids(validUids, saved) {
  const valid = (validUids || []).map(String);
  if (!Array.isArray(saved)) {
    return { uids: valid, restored: false, dropped: 0 };
  }
  const validSet = new Set(valid);
  const uids = [...new Set(saved.map(String))].filter((uid) => validSet.has(uid));
  return { uids, restored: true, dropped: new Set(saved.map(String)).size - uids.length };
}