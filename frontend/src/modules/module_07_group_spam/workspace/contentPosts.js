export const POST_SEPARATOR = "--------------------------------";

export function splitPostContent(value) {
  return String(value || "")
    .split(/^[ \t]*-{3,}[ \t]*$/m)
    .map((post) => post.trim())
    .filter(Boolean);
}
