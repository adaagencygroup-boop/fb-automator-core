import { setupCache, buildMemoryStorage } from "axios-cache-interceptor";
import { getSessionUserId } from "./sessionIdentity.mjs";
const SEP = "\u0001";
const MAX_ENTRIES = 300;
const KHONG_CHAN = 7 * 24 * 60 * 60 * 1000;
const NEVER_CACHE = [
  /\/status(\?|$)/,
  /\/sync-status(\?|$)/,
  /\/api\/post\/status/,
  /\/api\/post\/compose\//,
  /\/api\/post\/campaigns/,
  /\/api\/post\/media\/file/,
  /\/api\/pages\/jobs\//,
  /\/sync-jobs\//,
  /\/api\/pages\/tiktok\/auth-status/,
  /\/api\/post\/tiktok\//,
  /\/api\/group-scan\/check-status/,
  /\/api\/group-scan\/members\/active/,
  /\/api\/group-scan\/keyword-capacity\//,
  /\/api\/group-scan\/check-active/,
  /\/api\/group-scan\/sessions\//,
  /\/api\/group-scan\/history/,
  /\/api\/page-scanner\//,
  /\/api\/post-engagement\//,
  /\/seeding\/campaigns\/[^/?]+(\?|$)/,
  /\/scan\/sessions\/[^/?]+(\?|$)/,
  /\/api\/seeding\/post-fetch\//,
  /\/api\/seeding\/targets(?:\?|$)/,
  /\/api\/seeding\/campaigns\/(active|[^/?]+\/(batch-progress|detail))(\?|$)/,
  /\/api\/profile-scan\//,
  /\/api\/v1\/auth\//,
  /\/api\/v1\/admin\//,
];
const CACHE_ANYWAY = [
  /\/api\/facebook\/status(\?|$)/,
];
const RULES = [
  [/\/api\/accounts\/(stats|categories)/, KHONG_CHAN],
  [/\/api\/accounts\/page/, KHONG_CHAN],
  [/\/api\/accounts(\?|$)/, KHONG_CHAN],
  [/\/api\/pages\/(history|accounts)/, KHONG_CHAN],
  [/\/api\/pages(\?|$)/, KHONG_CHAN],
  [/\/api\/dashboard\//, KHONG_CHAN],
  [/\/api\/creator\//, KHONG_CHAN],
  [/\/api\/facebook\/pages/, KHONG_CHAN],
  [/\/api\/facebook\/status/, KHONG_CHAN],
  [/\/api\/facebook\/posts\//, 0],
  [/\/api\/facebook\/conversations/, KHONG_CHAN],
  [/\/api\/facebook\/notifications/, KHONG_CHAN],
  [/\/api\/facebook\/messages/, 60_000],
];
const DEFAULT_HARD = KHONG_CHAN;
const REFRESH_FLOOR = 1_000;
function readEnabled() {
  if (typeof window === "undefined") return false;
  try {
    return window.localStorage.getItem("api-cache") !== "0";
  } catch {
    return true;
  }
}
function isNeverCached(url) {
  const target = String(url || "");
  if (CACHE_ANYWAY.some((re) => re.test(target))) return false;
  return NEVER_CACHE.some((re) => re.test(target));
}
function hardFor(url) {
  const target = String(url || "");
  for (const [re, hard] of RULES) {
    if (re.test(target)) return hard;
  }
  return DEFAULT_HARD;
}
function stableParams(params) {
  if (!params || typeof params !== "object") return "";
  const keys = Object.keys(params).filter((k) => params[k] !== undefined).sort();
  return keys.map((k) => `${k}=${String(params[k])}`).join("&");
}
function keyOf(config) {
  const uid = getSessionUserId() || "anon";
  const method = String(config?.method || "get").toLowerCase();
  return [uid, method, config?.url || "", stableParams(config?.params)].join(SEP);
}
function urlOfKey(key) {
  return String(key).split(SEP)[2] || "";
}
let storage = null;
const refreshing = new Set();
function ageOf(key) {
  const entry = storage?.data?.get(key);
  if (!entry || entry.state !== "cached" || typeof entry.createdAt !== "number") return null;
  return Date.now() - entry.createdAt;
}
let invalidationEpoch = 0;
function scheduleRefresh(api, config, key) {
  if (refreshing.has(key)) return;
  refreshing.add(key);
  const epoch = invalidationEpoch;
  api
    .get(config.url, {
      params: config.params,
      headers: config.headers,
      timeout: config.timeout,
      __bg: true,
      __bgKey: key,
      __bgEpoch: epoch,
    })
    .catch(() => {})
    .finally(() => refreshing.delete(key));
}
function storeBackgroundResult(response) {
  const config = response?.config;
  const key = config?.__bgKey;
  if (!storage || !key) return;
  if (config.__bgEpoch !== invalidationEpoch) return;
  if (!(response.status >= 200 && response.status < 300)) return;
  storage.set(key, {
    state: "cached",
    ttl: hardFor(config.url),
    createdAt: Date.now(),
    data: {
      data: response.data,
      headers: response.headers,
      status: response.status,
      statusText: response.statusText,
    },
  });
}
export function installApiCache(api) {
  if (!readEnabled()) return api;
  storage = buildMemoryStorage(
    true,
    60_000,
    MAX_ENTRIES,
  );
  setupCache(api, {
    storage,
    methods: ["get"],
    interpretHeader: false,
    ttl: (response) => hardFor(response?.config?.url),
    cachePredicate: {
      statusCheck: (status) => status >= 200 && status < 300,
    },
    staleIfError: true,
    generateKey: keyOf,
  });
  api.interceptors.request.use((config) => {
    if (isNeverCached(config.url)) {
      config.cache = false;
      return config;
    }
    if (config.cache === false) return config;
    if (config.__bg) {
      config.cache = false;
      return config;
    }
    if (config.fresh) {
      config.cache = { override: true };
      return config;
    }
    if (!config.__bg && String(config.method || "get").toLowerCase() === "get") {
      const key = keyOf(config);
      const age = ageOf(key);
      if (age !== null && age > REFRESH_FLOOR && age <= hardFor(config.url)) {
        scheduleRefresh(api, config, key);
      }
    }
    return config;
  });
  api.interceptors.response.use((response) => {
    if (response?.config?.__bg) storeBackgroundResult(response);
    const method = String(response?.config?.method || "").toLowerCase();
    if (method === "get") {
      const url = String(response?.config?.url || "");
      const row = tally.get(url) || { url, trung: 0, ra_mang: 0, loi: 0 };
      if (response.cached) row.trung += 1;
      else row.ra_mang += 1;
      tally.set(url, row);
    }
    if (method && method !== "get" && method !== "head") {
      for (const prefix of prefixesToInvalidate(response.config?.url)) invalidate(prefix);
    }
    return response;
  }, (error) => {
    const config = error?.config;
    if (String(config?.method || "").toLowerCase() === "get") {
      const url = String(config?.url || "");
      const row = tally.get(url) || { url, trung: 0, ra_mang: 0, loi: 0 };
      row.loi += 1;
      tally.set(url, row);
    }
    return Promise.reject(error);
  });
  return api;
}
const WRITE_INVALIDATES = [
  [
    /\/api\/facebook\/send-(reply|attachment|attachment-url)/,
    ["/api/facebook/messages", "/api/facebook/conversations"],
  ],
  [
    /\/api\/facebook\/comments\//,
    ["/api/facebook/posts", "/api/facebook/notifications"],
  ],
  [
    /\/api\/facebook\/messages\//,
    ["/api/facebook/messages", "/api/facebook/conversations"],
  ],
  [
    /\/api\/facebook\/conversations\/[^/]+\/[^/]+\/(read|unread)(\?|$)/,
    ["/api/facebook/conversations"],
  ],
  [
    /\/api\/facebook\/notifications\/[^/]+\/read(\?|$)/,
    ["/api/facebook/notifications"],
  ],
];
function prefixesToInvalidate(url) {
  const target = String(url || "");
  for (const [re, prefixes] of WRITE_INVALIDATES) {
    if (re.test(target)) return prefixes;
  }
  const path = target.split("?")[0];
  const parts = path.split("/").filter(Boolean);
  if (parts[0] !== "api") return [path];
  return [`/${parts.slice(0, 2).join("/")}`];
}
export function invalidate(prefix) {
  if (!storage || !prefix) return;
  const target = String(prefix);
  invalidationEpoch += 1;
  const hit = [...storage.data.keys()].filter((key) => urlOfKey(key).startsWith(target));
  if (hit.length) note("INVALIDATE", `${target} -> xoá ${hit.length} entry`);
  for (const key of hit) storage.remove(key);
}
export function clearApiCache() {
  if (!storage) return;
  invalidationEpoch += 1;
  note("CLEAR", `${storage.data.size} entry bị xoá sạch`);
  storage.data.clear();
  refreshing.clear();
}
const auditLog = [];
const tally = new Map();
function note(kind, detail) {
  auditLog.push({
    at: new Date().toLocaleTimeString("vi-VN"),
    kind,
    detail,
    from: String(new Error().stack || "").split("\n").slice(3, 6).join(" <- ").trim(),
  });
  if (auditLog.length > 100) auditLog.shift();
}
if (typeof window !== "undefined") {
  window.__apiCache = () => {
    const entries = storage
      ? [...storage.data.entries()].map(([k, v]) => ({
          key: urlOfKey(k),
          state: v?.state ?? "?",
          tuoi_ms: ageOf(k),
        }))
      : [];
    console.log(`[api-cache] ${entries.length} entry đang nằm trong cache`);
    console.table(entries);
    console.log(`[api-cache] ${auditLog.length} lần cache bị xoá kể từ khi mở trang:`);
    console.table(auditLog);
    const diem = [...tally.values()].sort((a, b) => (b.trung + b.ra_mang) - (a.trung + a.ra_mang));
    console.log("[api-cache] trúng cache / ra mạng, tính từ lúc mở trang:");
    console.table(diem);
    return { soEntry: entries.length, entries, nhatKyXoa: auditLog, thongKe: diem };
  };
}