const drafts = new Map();
const keyOf = (userId) => (userId == null ? "" : String(userId).trim());
const copy = (value) => {
  try {
    return structuredClone(value);
  } catch {
    return { ...value };
  }
};
export function loadInputDraft(userId) {
  const key = keyOf(userId);
  if (!key || !drafts.has(key)) return null;
  return copy(drafts.get(key));
}
export function saveInputDraft(userId, draft) {
  const key = keyOf(userId);
  if (!key) return;
  if (!draft) {
    drafts.delete(key);
    return;
  }
  drafts.set(key, copy(draft));
}