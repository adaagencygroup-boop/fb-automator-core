import api from "@/services/api";
import { getAccounts as getModule2Accounts } from "@/modules/module_02_account_manager/service";
const BASE = "/api/post-engagement";
export async function getAccounts({ fresh = false } = {}) {
  if (!fresh) return getModule2Accounts();
  const data = await api.get("/api/accounts", { fresh: true });
  return Array.isArray(data) ? data : data?.accounts || [];
}
export const startCheck = (uids, links) => api.post(`${BASE}/check/start`, { uids, links });
export const getCheckStatus = (jobId) => api.get(`${BASE}/check/status`, { params: { job_id: jobId } });
export const getActiveCheck = () => api.get(`${BASE}/check/active`);
export const stopCheck = (jobId) => api.post(`${BASE}/check/control`, { job_id: jobId, action: "abort" });
export const startScan = ({ uids, posts, delayMin, delayMax }) =>
  api.post(`${BASE}/scan/start`, { uids, posts, delay_min: delayMin, delay_max: delayMax });
export const getScanStatus = (jobId) => api.get(`${BASE}/scan/status`, { params: { job_id: jobId } });
export const getActiveScan = () => api.get(`${BASE}/scan/active`);
export const controlScan = (jobId, action) => api.post(`${BASE}/scan/control`, { job_id: jobId, action });
export const listPosts = ({ search = "", source = "all", sort = "newest", keys = null, limit = 200, offset = 0 } = {}) =>
  api.get(`${BASE}/posts`, {
    params: { search, source, sort, limit, offset, ...(keys ? { keys: keys.join(",") } : {}) },
  });
export const lookupPosts = (keys) => api.get(`${BASE}/posts/lookup`, { params: { keys: (keys || []).join(",") } });
export const listEngagements = (postKey, { tab = "like", search = "", tier = null, limit = 20, offset = 0, hasPhone = false } = {}) =>
  api.get(`${BASE}/posts/${encodeURIComponent(postKey)}/engagements`, {
    params: { tab, search, limit, offset, ...(tier ? { tier } : {}), ...(hasPhone ? { has_phone: true } : {}) },
  });
export const exportEngagements = ({ postKeys = [], scope = "all", tab = "like", search = "", tier = null, allPosts = false,
  postSearch = "", postSource = "all", hasPhone = false }) =>
  api.post(`${BASE}/export`, {
    post_keys: postKeys, scope, tab, search, tier, all_posts: allPosts, post_search: postSearch, post_source: postSource,
    has_phone: hasPhone,
  });
export const deletePosts = (postKeys) => api.post(`${BASE}/posts/delete`, { post_keys: postKeys });
export const getScanHistory = async () => (await api.get(`${BASE}/history`, { fresh: true }))?.sessions || [];
export const getResumableSession = async () => (await api.get(`${BASE}/sessions/resumable`))?.session || null;
export const resumeSession = (sessionId) => api.post(`${BASE}/sessions/${encodeURIComponent(sessionId)}/resume`, {});