const drafts = new Map();
const keyOf = (userId) => (userId == null ? "" : String(userId).trim());
export function loadInputDraft(userId) {
  const key = keyOf(userId);
  if (!key || !drafts.has(key)) return null;
  return { ...drafts.get(key) };
}
export function saveInputDraft(userId, draft) {
  const key = keyOf(userId);
  if (!key) return;
  if (!draft) {
    drafts.delete(key);
    return;
  }
  drafts.set(key, { ...draft });
}