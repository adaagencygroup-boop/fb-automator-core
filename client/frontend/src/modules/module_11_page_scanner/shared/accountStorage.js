import { getSessionUserId } from "@/services/sessionIdentity.mjs";
import { isAccountUsable } from "./SelectPagesModal";
const PREFIX = "page_scanner_selected_uids";
function storage() {
  try {
    return globalThis.localStorage || null;
  } catch {
    return null;
  }
}
export function selectionStorageKey(feature, userId = getSessionUserId()) {
  return `${PREFIX}:${userId || "anon"}:${String(feature || "").toLowerCase()}`;
}
export function loadSavedAccountUids(feature) {
  try {
    const raw = storage()?.getItem(selectionStorageKey(feature));
    if (raw == null) return null;
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.map(String).filter(Boolean) : null;
  } catch {
    return null;
  }
}
export function saveSelectedAccountUids(feature, uids) {
  try {
    storage()?.setItem(
      selectionStorageKey(feature),
      JSON.stringify((uids || []).map(String).filter(Boolean))
    );
  } catch {
  }
}
export function resolveUsableSavedUids(savedUids, accounts) {
  if (!Array.isArray(savedUids) || !savedUids.length) return [];
  if (!Array.isArray(accounts) || !accounts.length) return [];
  const usableMap = new Map();
  accounts.forEach((acc) => {
    if (acc && isAccountUsable(acc)) {
      usableMap.set(String(acc.uid), acc);
    }
  });
  const validUids = [];
  const seen = new Set();
  for (const rawUid of savedUids) {
    const uid = String(rawUid);
    if (usableMap.has(uid) && !seen.has(uid)) {
      validUids.push(uid);
      seen.add(uid);
    }
  }
  return validUids;
}