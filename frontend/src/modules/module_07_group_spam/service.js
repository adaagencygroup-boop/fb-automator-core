import api from "@/services/api";
import { API_BASE } from "@/config/constants";

export function getGroupMediaPreviewUrl(raw) {
  const value = String(raw || "").trim();
  if (!value) return "";
  if (/^(https?:|blob:|data:)/i.test(value)) return value;
  return `${API_BASE}/api/groups/media/file?token=${encodeURIComponent(value)}`;
}

export async function fetchGroupMediaBlobUrl(raw) {
  const value = String(raw || "").trim();
  if (!value) return "";
  if (/^(https?:|blob:|data:)/i.test(value)) return value;
  const blob = await api.get("/api/groups/media/file", {
    params: { token: value },
    responseType: "blob",
  });
  return blob instanceof Blob ? URL.createObjectURL(blob) : "";
}

export const getAiCredentials = () => api.get("/api/groups/credentials");
export const addAiCredential = (data) => api.post("/api/groups/credentials", data);
export const updateAiCredential = (id, data) => api.put(`/api/groups/credentials/${encodeURIComponent(id)}`, data);
export const deleteAiCredential = (id) => api.delete(`/api/groups/credentials/${encodeURIComponent(id)}`);

export async function getGroupSettings() {
  for (let attempt = 0; attempt < 3; attempt += 1) {
    try {
      return await api.get("/api/groups/settings");
    } catch (error) {
      if (error.status || attempt === 2) throw error;
      await new Promise((resolve) => setTimeout(resolve, 500 * (attempt + 1)));
    }
  }
}

export function saveGroupSettings(data) {
  return api.put("/api/groups/settings", data);
}

export function testGroupAiConnection(data) {
  return api.post("/api/groups/settings/test", data);
}

export function getGeminiModels(data) {
  return api.post("/api/groups/ai/gemini-models", data);
}

export function generateGroupPosts(data, signal) {
  return api.post("/api/groups/ai/generate-posts", data, { timeout: 240000, signal });
}

export function generateGroupComments(data, signal) {
  return api.post("/api/groups/ai/generate-comments", data, { timeout: 240000, signal });
}

export async function runGroupCampaign(data) {
  return api.post("/api/groups/campaign", data);
}

export function getGroupCampaign(jobId) {
  return api.get(`/api/groups/campaign/${jobId}`);
}

export function getCurrentGroupCampaign() {
  return api.get("/api/groups/campaign/current");
}

export function getActiveGroupCampaigns() {
  return api.get("/api/groups/campaign/active");
}

export function getScheduledGroupCampaigns() {
  return api.get("/api/groups/campaign/scheduled");
}

export function stopGroupCampaign(jobId) {
  return api.post(`/api/groups/campaign/${jobId}/stop`);
}

export function pauseGroupCampaign(jobId) {
  return api.post(`/api/groups/campaign/${jobId}/pause`);
}

export function resumeGroupCampaign(jobId) {
  return api.post(`/api/groups/campaign/${jobId}/resume`);
}

export function parseGroupFileSource(data) {
  return api.post("/api/groups/source/parse", data, { timeout: 120000 });
}

export function uploadGroupSourceFile(formData) {
  return api.post("/api/groups/source/upload", formData, {
    headers: { "Content-Type": "multipart/form-data" },
  });
}

export function searchGroupSource(data) {
  return api.post("/api/groups/source/search", data, { timeout: 360000 });
}

export function getGroupPostingHistory() {
  return api.get("/api/groups/source/history");
}

export function getGroupTemplateUrl() {
  return `${API_BASE}/api/groups/source/template`;
}

export async function downloadGroupTemplate() {
  try {
    const res = await api.get("/api/groups/source/template", { responseType: "blob" });
    const blob = new Blob([res], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "mau_danh_sach_nhom_fb.txt";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  } catch (err) {
    window.open(`${API_BASE}/api/groups/source/template`, "_blank");
  }
}

export function uploadGroupMedia(formData, campaignId = null) {
  const url = campaignId
    ? `/api/groups/media/upload?campaign_id=${encodeURIComponent(campaignId)}`
    : "/api/groups/media/upload";
  return api.post(url, formData, {
    headers: { "Content-Type": "multipart/form-data" },
  });
}

export function getGroupMediaList(campaignId = null) {
  const url = campaignId
    ? `/api/groups/media/list?campaign_id=${encodeURIComponent(campaignId)}`
    : "/api/groups/media/list";
  return api.get(url);
}

export function getGroupCampaigns(params, signal) {
  return api.get("/api/groups/campaigns", { params, signal, cache: false });
}

export function saveGroupCampaignDraft(data) {
  return api.post("/api/groups/campaigns/draft", data);
}

export function getGroupCampaignDetails(campaignId, signal) {
  return api.get(`/api/groups/campaigns/${encodeURIComponent(campaignId)}/details`, { signal, cache: false });
}

export function getGroupCampaignRerunConfig(campaignId) {
  return api.get(`/api/groups/campaigns/${encodeURIComponent(campaignId)}/rerun`, { cache: false });
}

export function deleteGroupCampaign(campaignId) {
  return api.delete(`/api/groups/campaigns/${encodeURIComponent(campaignId)}`);
}

export function getGroupHistoryRecords(params, signal) {
  return api.get("/api/groups/history", { params, signal, cache: false });
}

export function getGroupHistoryCampaignOptions(signal) {
  return api.get("/api/groups/history/campaigns", { signal, cache: false });
}

export function openGroupHistoryRecord(logId) {
  return api.post(`/api/groups/history/${encodeURIComponent(logId)}/open`);
}
