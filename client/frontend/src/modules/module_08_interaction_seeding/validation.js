export const TRACKING_PARAMS = new Set([
  "mibextid", "ref", "rc", "rdid", "epa", "notif_t", "notif_id",
  "locale", "set", "type", "__tn__", "__cft__", "fref", "sfnsn",
  "fbclid", "utm_source", "utm_medium", "utm_campaign", "paipv", "eav",
  "comment_tracking", "feed_referrer", "acontext"
]);
export const removeVietnameseTones = (str) => {
  if (!str) return "";
  return String(str)
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/đ/g, "d")
    .replace(/Đ/g, "D");
};
export const hasVietnameseTones = (str) => {
  if (!str) return false;
  return (
    /[àáảãạăắằẳẵặâấầẩẫậèéẻẽẹêếềểễệìíỉĩịòóỏõọôốồổỗộơớờởỡợùúủũụưứừửữựỳýỷỹỵđĐ]/i.test(str) ||
    /[^\x00-\x7F]/.test(str)
  );
};
export const sanitizeTargetInput = (text) => {
  if (!text) return "";
  const noTones = removeVietnameseTones(text);
  return noTones
    .replace(/[^a-zA-Z0-9.:/_\-?&=#%\r\n]+/g, "")
    .replace(/\r\n/g, "\n")
    .replace(/\n{2,}/g, "\n")
    .replace(/^\n+/, "");
};
export const cleanFacebookUrl = (rawUrl) => {
  if (!rawUrl) return "";
  let val = String(rawUrl).trim();
  if (!val) return "";
  val = removeVietnameseTones(val);
  if (/^(?:(?:www\.|web\.|m\.)?facebook\.com|fb\.watch|fb\.com)/i.test(val)) {
    val = `https://${val.replace(/^\/+/, "")}`;
  }
  if (/^https?:\/\//i.test(val)) {
    try {
      const urlObj = new URL(val);
      const host = urlObj.hostname.toLowerCase();
      if (
        host === "facebook.com" ||
        host === "www.facebook.com" ||
        host === "m.facebook.com" ||
        host === "web.facebook.com" ||
        host === "fb.com"
      ) {
        urlObj.hostname = "web.facebook.com";
      }
      const searchParams = new URLSearchParams(urlObj.search);
      const toDelete = [];
      searchParams.forEach((_, key) => {
        const k = key.toLowerCase();
        if (TRACKING_PARAMS.has(k) || k.startsWith("utm_")) {
          toDelete.push(key);
        }
      });
      toDelete.forEach((k) => searchParams.delete(k));
      let cleanPath = urlObj.pathname.replace(/\/+$/, "");
      if (!cleanPath) cleanPath = "/";
      const queryStr = searchParams.toString();
      return `${urlObj.protocol}//${urlObj.hostname}${cleanPath}${queryStr ? `?${queryStr}` : ""}`;
    } catch {
      return val.replace(/\/+$/, "");
    }
  }
  return val;
};
export const extractTargetFbId = (urlOrText, targetType = "") => {
  if (!urlOrText) return "";
  const clean = removeVietnameseTones(String(urlOrText).trim());
  if (!clean) return "";
  let m = clean.match(/\/share\/(?:p|r|v)\/([a-zA-Z0-9_\-]+)/i);
  if (m) return m[1];
  m = clean.match(/^(?:share\/)?(?:p|r|v)\/([a-zA-Z0-9_\-]+)/i);
  if (m) return m[1];
  m = clean.match(/[?&](?:story_fbid|fbid)=([a-zA-Z0-9]+)/i);
  if (m) return m[1];
  m = clean.match(/fb\.watch\/([a-zA-Z0-9_\-]+)/i);
  if (m) return m[1];
  m = clean.match(/\/posts\/([a-zA-Z0-9_\-]+)/i);
  if (m) return m[1];
  m = clean.match(/\/(?:reel|videos)\/([a-zA-Z0-9_\-]+)/i);
  if (m) return m[1];
  m = clean.match(/[?&]v=(\d+)/i);
  if (m) return m[1];
  m = clean.match(/\/groups\/[^/]+\/(?:posts|permalink)\/([a-zA-Z0-9_\-]+)/i);
  if (m) return m[1];
  m = clean.match(/\/p\/[^/]+-(\d+)/i) || clean.match(/\/pages\/[^/]+\/(\d+)/i);
  if (m) return m[1];
  m = clean.match(/[?&]id=(\d+)/i);
  if (m) return m[1];
  m = clean.match(/\/people\/[^/]+\/(\d+)/i);
  if (m) return m[1];
  m = clean.match(/facebook\.com\/([a-zA-Z0-9._\-]+)/i);
  if (m) {
    const slug = m[1];
    const systemSlugs = [
      "groups", "pages", "watch", "photo", "events", "share", "profile.php",
      "marketplace", "gaming", "home.php", "login", "notifications", "friends"
    ];
    if (slug && !systemSlugs.includes(slug.toLowerCase())) {
      return slug;
    }
  }
  const token = clean.replace(/^\/+/, "").replace(/\/+$/, "");
  if (/^[a-zA-Z0-9._\-]+$/.test(token)) {
    return token;
  }
  return clean;
};
export const normalizeTargetUrl = (input, targetType = "") => {
  if (!input) return "";
  let val = String(input).trim();
  if (!val) return "";
  val = removeVietnameseTones(val);
  const type = String(targetType || "").toUpperCase();
  const shareMatch = val.match(
    /^(?:(?:https?:\/\/)?(?:(?:www\.|web\.|m\.)?facebook\.com|fb\.com)\/)?share\/(p|r|v)\/([a-zA-Z0-9_\-]+)/i
  );
  if (shareMatch) {
    return cleanFacebookUrl(`https://web.facebook.com/share/${shareMatch[1]}/${shareMatch[2]}`);
  }
  const shortShareMatch = val.match(
    /^(?:(?:https?:\/\/)?(?:(?:www\.|web\.|m\.)?facebook\.com|fb\.com)\/)?(p|r|v)\/([a-zA-Z0-9_\-]+)/i
  );
  if (shortShareMatch && !val.toLowerCase().startsWith("http")) {
    return cleanFacebookUrl(`https://web.facebook.com/share/${shortShareMatch[1]}/${shortShareMatch[2]}`);
  }
  if (/^https?:\/\//i.test(val)) {
    if (type === "POST") {
      const singleSlugMatch = val.match(
        /^https?:\/\/(?:(?:www\.|web\.|m\.)?facebook\.com|fb\.com)\/([a-zA-Z0-9_\-]{6,30})\/?$/i
      );
      if (singleSlugMatch) {
        const slug = singleSlugMatch[1];
        const systemSlugs = ["watch", "groups", "pages", "photo", "events", "gaming", "marketplace", "reel", "reels"];
        if (!systemSlugs.includes(slug.toLowerCase()) && /[a-zA-Z]/.test(slug) && /\d/.test(slug)) {
          return cleanFacebookUrl(`https://web.facebook.com/share/p/${slug}`);
        }
      }
    }
    return cleanFacebookUrl(val);
  }
  if (
    /^(?:www\.|web\.|m\.)?facebook\.com/i.test(val) ||
    /^fb\.watch/i.test(val) ||
    /^fb\.com/i.test(val)
  ) {
    if (type === "POST") {
      const singleSlugMatch = val.match(
        /^(?:(?:www\.|web\.|m\.)?facebook\.com|fb\.com)\/([a-zA-Z0-9_\-]{6,30})\/?$/i
      );
      if (singleSlugMatch) {
        const slug = singleSlugMatch[1];
        const systemSlugs = ["watch", "groups", "pages", "photo", "events", "gaming", "marketplace", "reel", "reels"];
        if (!systemSlugs.includes(slug.toLowerCase()) && /[a-zA-Z]/.test(slug) && /\d/.test(slug)) {
          return cleanFacebookUrl(`https://web.facebook.com/share/p/${slug}`);
        }
      }
    }
    return cleanFacebookUrl(`https://${val.replace(/^\/+/, "")}`);
  }
  const clean = val.replace(/^\/+/, "").replace(/\/+$/, "");
  if (type === "POST") {
    if (/^\d+_\d+$/.test(clean)) {
      return cleanFacebookUrl(`https://web.facebook.com/${clean}`);
    }
    if (/^[a-zA-Z0-9_\-]{6,30}$/.test(clean) && /[a-zA-Z]/.test(clean) && /\d/.test(clean)) {
      return cleanFacebookUrl(`https://web.facebook.com/share/p/${clean}`);
    }
    return cleanFacebookUrl(`https://web.facebook.com/${clean}`);
  }
  return cleanFacebookUrl(`https://web.facebook.com/${clean}`);
};
export const validateFacebookUrlAfterNormalize = (fullUrl, targetType = "") => {
  if (!fullUrl || typeof fullUrl !== "string") {
    return { isValid: false, reason: "URL trống" };
  }
  const clean = fullUrl.trim();
  if (hasVietnameseTones(clean) || /[^\x20-\x7E]/.test(clean)) {
    return { isValid: false, reason: "Chứa ký tự có dấu hoặc ký tự đặc biệt" };
  }
  if (/[ ,;'"<>()[\]{}|\\^~`*!]/.test(clean)) {
    return { isValid: false, reason: "Chứa khoảng trắng hoặc ký tự không hợp lệ" };
  }
  let parsed;
  try {
    parsed = new URL(clean);
  } catch {
    return { isValid: false, reason: "Định dạng URL không hợp lệ" };
  }
  const host = parsed.hostname.toLowerCase();
  const isFbHost =
    host === "web.facebook.com" ||
    host === "facebook.com" ||
    host === "www.facebook.com" ||
    host === "m.facebook.com" ||
    host === "fb.com" ||
    host === "fb.watch";
  if (!isFbHost) {
    return { isValid: false, reason: "Không phải tên miền Facebook" };
  }
  const path = parsed.pathname.toLowerCase().replace(/\/+$/, "") || "/";
  const searchParams = parsed.searchParams;
  const systemPaths = new Set([
    "/", "", "/home.php", "/login", "/login.php", "/checkpoint",
    "/messages", "/notifications", "/friends", "/bookmarks",
    "/settings", "/privacy", "/help", "/recover", "/events",
    "/gaming", "/marketplace", "/saved", "/stories", "/pages",
    "/groups", "/watch", "/search", "/fundraisers", "/live",
    "/allactivity", "/me"
  ]);
  const type = String(targetType || "").toUpperCase();
  if (systemPaths.has(path)) {
    if (path === "/watch" && searchParams.has("v") && type === "POST") {
    } else {
      return { isValid: false, reason: "Liên kết trang hệ thống Facebook" };
    }
  }
  if (type === "POST") {
    if (host === "fb.watch") {
      return { isValid: true };
    }
    const isSharePost = /\/share\/(?:p|r|v)\/([a-zA-Z0-9_\-]+)/i.test(path);
    const isPostsSlug = /\/posts\/([a-zA-Z0-9_\-]+)/i.test(path);
    const isPermalink =
      path.includes("/permalink") ||
      searchParams.has("story_fbid") ||
      (path === "/story.php" && searchParams.has("story_fbid"));
    const isPhoto =
      (path.includes("/photo") || path.includes("/photos")) &&
      (searchParams.has("fbid") || /\/photos\/[^/]+\/(\d+)/i.test(path));
    const isReel = /\/reels?\/([a-zA-Z0-9_\-]+)/i.test(path);
    const isVideo =
      (path === "/watch" && searchParams.has("v")) ||
      /\/videos\/([a-zA-Z0-9_\-]+)/i.test(path);
    const isGroupPost = /\/groups\/[^/]+\/(?:posts|permalink)\/([a-zA-Z0-9_\-]+)/i.test(path);
    const isUidPostId = /^\/\d+_\d+$/.test(path);
    const isPostValid =
      isSharePost ||
      isPostsSlug ||
      isPermalink ||
      isPhoto ||
      isReel ||
      isVideo ||
      isGroupPost ||
      isUidPostId;
    if (!isPostValid) {
      return { isValid: false, reason: "Không phải liên kết bài viết / Reel / Video Facebook" };
    }
    return { isValid: true };
  }
  if (type === "PAGE") {
    if (host === "fb.watch") {
      return { isValid: false, reason: "Liên kết video fb.watch, không phải Fanpage" };
    }
    if (
      path.includes("/share/") ||
      path.includes("/posts/") ||
      path.includes("/permalink") ||
      path.includes("/reel/") ||
      path.includes("/reels/") ||
      path.includes("/videos/") ||
      path.includes("/photo") ||
      path.includes("/photos") ||
      path.includes("/groups/") ||
      path.startsWith("/watch") ||
      searchParams.has("story_fbid") ||
      searchParams.has("fbid") ||
      searchParams.has("v") ||
      /^\/\d+_\d+$/.test(path)
    ) {
      return { isValid: false, reason: "Liên kết bài viết hoặc nhóm, không phải Fanpage" };
    }
    if (
      path.startsWith("/events") ||
      path.startsWith("/gaming") ||
      path.startsWith("/marketplace")
    ) {
      return { isValid: false, reason: "Không phải liên kết Fanpage Facebook" };
    }
    const isPagesFormat = /^\/pages\/[^/]+\/(\d+)$/i.test(path);
    const isShortPageFormat = /^\/p\/[^/]+-(\d+)$/i.test(path);
    const isProfilePhp = path === "/profile.php" && searchParams.has("id");
    const isPeopleFormat = /^\/people\/[^/]+\/(\d+)$/i.test(path);
    const isSingleSlug = /^\/[a-zA-Z0-9._\-]{4,60}$/.test(path);
    if (isPagesFormat || isShortPageFormat || isProfilePhp || isPeopleFormat || isSingleSlug) {
      return { isValid: true };
    }
    return { isValid: false, reason: "Định dạng liên kết không phải Fanpage hợp lệ" };
  }
  if (type === "PROFILE") {
    if (host === "fb.watch") {
      return { isValid: false, reason: "Liên kết video fb.watch, không phải Profile cá nhân" };
    }
    if (
      path.includes("/share/") ||
      path.includes("/posts/") ||
      path.includes("/permalink") ||
      path.includes("/reel/") ||
      path.includes("/reels/") ||
      path.includes("/videos/") ||
      path.includes("/photo") ||
      path.includes("/photos") ||
      path.includes("/groups/") ||
      path.startsWith("/pages/") ||
      path.startsWith("/p/") ||
      path.startsWith("/watch") ||
      searchParams.has("story_fbid") ||
      searchParams.has("fbid") ||
      searchParams.has("v") ||
      /^\/\d+_\d+$/.test(path)
    ) {
      return { isValid: false, reason: "Liên kết bài viết, nhóm hoặc Fanpage, không phải Profile cá nhân" };
    }
    if (
      path.startsWith("/events") ||
      path.startsWith("/gaming") ||
      path.startsWith("/marketplace")
    ) {
      return { isValid: false, reason: "Không phải liên kết Profile Facebook" };
    }
    const isProfilePhp = path === "/profile.php" && searchParams.has("id");
    const isPeopleFormat = /^\/people\/[^/]+\/(\d+)$/i.test(path);
    const isSingleSlug = /^\/[a-zA-Z0-9._\-]{4,60}$/.test(path);
    if (isProfilePhp || isPeopleFormat || isSingleSlug) {
      return { isValid: true };
    }
    return { isValid: false, reason: "Định dạng liên kết không phải Profile cá nhân hợp lệ" };
  }
  return { isValid: true };
};
export const isValidTargetUrl = (rawLine, targetType = "") => {
  if (!rawLine || typeof rawLine !== "string") return false;
  const line = rawLine.trim();
  if (line.length < 4) return false;
  if (hasVietnameseTones(line) || /[^\x20-\x7E]/.test(line)) {
    return false;
  }
  if (/[ ,;'"<>()[\]{}|\\^~`*!]/.test(line)) {
    return false;
  }
  const normalized = normalizeTargetUrl(line, targetType);
  if (!normalized) return false;
  const checkResult = validateFacebookUrlAfterNormalize(normalized, targetType);
  return checkResult.isValid;
};
export const parseInputTargetsStats = (text, existingTargets = [], targetType = "") => {
  const lines = (text || "")
    .split("\n")
    .map((l) => l.trim())
    .filter((l) => l.length > 0);
  const existingUrlSet = new Set();
  const existingIdSet = new Set();
  (existingTargets || []).forEach((t) => {
    const raw = typeof t === "string" ? t : t?.url || t?.fb_id || "";
    if (!raw) return;
    const norm = normalizeTargetUrl(raw, targetType).toLowerCase();
    if (norm) existingUrlSet.add(norm);
    const fid = (typeof t === "object" && t?.fb_id ? t.fb_id : extractTargetFbId(raw, targetType)).toLowerCase();
    if (fid && fid !== "unknown") existingIdSet.add(fid);
  });
  const seenUrls = new Set();
  const seenIds = new Set();
  const validList = [];
  let duplicateCount = 0;
  let invalidCount = 0;
  for (const line of lines) {
    if (
      line.length < 4 ||
      hasVietnameseTones(line) ||
      /[^\x20-\x7E]/.test(line) ||
      /[ ,;'"<>()[\]{}|\\^~`*!]/.test(line)
    ) {
      invalidCount++;
      continue;
    }
    const normalized = normalizeTargetUrl(line, targetType);
    if (!normalized) {
      invalidCount++;
      continue;
    }
    const checkResult = validateFacebookUrlAfterNormalize(normalized, targetType);
    if (!checkResult.isValid) {
      invalidCount++;
      continue;
    }
    const normKey = normalized.toLowerCase();
    const fbIdKey = extractTargetFbId(normalized, targetType).toLowerCase();
    const isDuplicate =
      seenUrls.has(normKey) ||
      existingUrlSet.has(normKey) ||
      (fbIdKey && fbIdKey !== "unknown" && (seenIds.has(fbIdKey) || existingIdSet.has(fbIdKey)));
    if (isDuplicate) {
      duplicateCount++;
    } else {
      seenUrls.add(normKey);
      if (fbIdKey && fbIdKey !== "unknown") {
        seenIds.add(fbIdKey);
      }
      validList.push(normalized);
    }
  }
  return {
    totalCount: lines.length,
    validCount: validList.length,
    duplicateCount,
    invalidCount,
    validList,
  };
};
export const removeDuplicateTargets = (text, existingTargets = [], targetType = "") => {
  if (!text) return "";
  const lines = text.split("\n");
  const existingUrlSet = new Set();
  const existingIdSet = new Set();
  (existingTargets || []).forEach((t) => {
    const raw = typeof t === "string" ? t : t?.url || t?.fb_id || "";
    if (!raw) return;
    const norm = normalizeTargetUrl(raw, targetType).toLowerCase();
    if (norm) existingUrlSet.add(norm);
    const fid = (typeof t === "object" && t?.fb_id ? t.fb_id : extractTargetFbId(raw, targetType)).toLowerCase();
    if (fid && fid !== "unknown") existingIdSet.add(fid);
  });
  const seenUrls = new Set();
  const seenIds = new Set();
  const result = [];
  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line) continue;
    if (!isValidTargetUrl(line, targetType)) {
      result.push(line);
      continue;
    }
    const normalized = normalizeTargetUrl(line, targetType);
    const normKey = normalized.toLowerCase();
    const fbIdKey = extractTargetFbId(normalized, targetType).toLowerCase();
    const isDuplicate =
      seenUrls.has(normKey) ||
      existingUrlSet.has(normKey) ||
      (fbIdKey && fbIdKey !== "unknown" && (seenIds.has(fbIdKey) || existingIdSet.has(fbIdKey)));
    if (!isDuplicate) {
      seenUrls.add(normKey);
      if (fbIdKey && fbIdKey !== "unknown") {
        seenIds.add(fbIdKey);
      }
      result.push(normalized);
    }
  }
  return result.join("\n");
};
export const removeInvalidTargets = (text, targetType = "") => {
  if (!text) return "";
  const lines = text.split("\n");
  const result = [];
  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line) continue;
    if (isValidTargetUrl(line, targetType)) {
      result.push(normalizeTargetUrl(line, targetType));
    }
  }
  return result.join("\n");
};