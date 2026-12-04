import api from "@/services/api";
import { getAccounts as getModule2Accounts } from "@/modules/module_02_account_manager/service";
export async function getScanAccounts({ fresh = false } = {}) {
  if (!fresh) return getModule2Accounts();
  const data = await api.get("/api/accounts", { fresh: true });
  return Array.isArray(data) ? data : data?.accounts || [];
}
export async function startKeywordCapacity({ uids, keywords, publicOnly = true, minMembers = null, force = false }) {
  return api.post("/api/group-scan/keyword-capacity/start", {
    uids,
    keywords,
    public_only: publicOnly,
    min_members: minMembers,
    force,
  });
}
export async function getKeywordCapacityStatus(jobId) {
  return api.get("/api/group-scan/keyword-capacity/status", { params: { job_id: jobId } });
}
export async function stopKeywordCapacity(jobId) {
  return api.post("/api/group-scan/keyword-capacity/stop", { job_id: jobId });
}
export async function getActiveKeywordCapacity() {
  return api.get("/api/group-scan/keyword-capacity/active");
}
export async function startGroupScan(payload) {
  const keywords = Array.isArray(payload?.keywords) ? payload.keywords : [];
  const first = keywords[0]?.keyword || payload?.keyword || "";
  return api.post("/api/group-scan/check-keyword", {
    force: true,
    ...payload,
    keyword: first,
    keywords,
  });
}
export async function clearKeywordCheck(uid) {
  return api.post("/api/group-scan/check-clear", { uid });
}
export async function controlScanJob({ jobId, action }) {
  return api.post("/api/group-scan/job-control", { job_id: jobId, action });
}
export async function getCheckStatus({ jobId, uid } = {}) {
  const params = {};
  if (jobId) params.job_id = jobId;
  if (uid) params.uid = uid;
  return api.get("/api/group-scan/check-status", { params });
}
export async function getScanHistory(params = {}) {
  try {
    return await api.get("/api/group-scan/history", { params });
  } catch {
    return null;
  }
}
export async function deleteScanHistory(id) {
  try {
    return await api.delete(`/api/group-scan/history/${id}`);
  } catch {
    return null;
  }
}
export async function deleteScanHistoryBulk(ids = []) {
  try {
    return await api.post("/api/group-scan/history/delete-bulk", { ids });
  } catch {
    return null;
  }
}
export async function getScannedGroups(params = {}) {
  try {
    return await api.get("/api/group-scan/groups", { params });
  } catch {
    return { groups: [], total: 0, keywords: [] };
  }
}
export async function deleteScannedGroupsBulk(ids = []) {
  try {
    return await api.post("/api/group-scan/groups/delete-bulk", { ids });
  } catch {
    return null;
  }
}
export async function getScanCategories() {
  try {
    const res = await api.get("/api/group-scan/categories");
    return res?.categories || [];
  } catch {
    return [];
  }
}
export async function createScanCategory(name, description = "") {
  try {
    return await api.post("/api/group-scan/categories", { name, description });
  } catch {
    return null;
  }
}
export async function updateScanCategory(id, name) {
  try {
    return await api.put(`/api/group-scan/categories/${id}`, { name });
  } catch (err) {
    throw err;
  }
}
export async function deleteScanCategory(id, { deleteGroups = false } = {}) {
  try {
    return await api.delete(`/api/group-scan/categories/${id}${deleteGroups ? "?delete_groups=true" : ""}`);
  } catch (err) {
    throw err;
  }
}
export async function moveGroupsToCategory({ categoryName, groupIds = [] }) {
  try {
    return await api.post("/api/group-scan/categories/move-groups", {
      category_name: categoryName,
      group_ids: groupIds,
    });
  } catch (err) {
    throw err;
  }
}
export async function saveGroupsToCategory({ categoryName, groups, deduplicate = true }) {
  try {
    return await api.post("/api/group-scan/save-to-category", {
      category_name: categoryName,
      groups,
      deduplicate,
    });
  } catch (err) {
    throw err;
  }
}
export async function startMemberScan(payload) {
  return api.post("/api/group-scan/members/start", payload);
}
export async function getMemberScanStatus({ jobId }) {
  return api.get("/api/group-scan/members/status", { params: { job_id: jobId } });
}
export async function controlMemberScan({ jobId, action }) {
  return api.post("/api/group-scan/members/control", { job_id: jobId, action });
}
export async function getActiveMemberScan() {
  return api.get("/api/group-scan/members/active");
}
export async function getScannedMembers(params = {}, { fresh = false } = {}) {
  try {
    return await api.get("/api/group-scan/members", { params, fresh });
  } catch {
    return { ok: false, members: [], total: 0 };
  }
}
export async function getMembersSummary() {
  try {
    return await api.get("/api/group-scan/members/summary");
  } catch {
    return { total_members: 0, total_groups: 0, total_admins: 0 };
  }
}
export async function deleteScannedMember(id) {
  try {
    return await api.delete(`/api/group-scan/members/${id}`);
  } catch {
    return null;
  }
}
export async function deleteScannedMembersBulk(ids = []) {
  try {
    return await api.post("/api/group-scan/members/delete-bulk", { ids });
  } catch {
    return null;
  }
}
export async function getActiveGroupScan() {
  return api.get("/api/group-scan/check-active");
}
export async function getResumableSession(scanType) {
  const res = await api.get("/api/group-scan/sessions/resumable", { params: { scan_type: scanType } });
  return res?.session || null;
}
export async function resumeScanSession(sessionId) {
  return api.post(`/api/group-scan/sessions/${encodeURIComponent(sessionId)}/resume`, {});
}
export async function lookupScannedGroups(links) {
  if (!links?.length) return {};
  const res = await api.post("/api/group-scan/groups/lookup", { links });
  return res?.known || {};
}