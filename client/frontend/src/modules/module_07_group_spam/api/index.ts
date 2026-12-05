import api from "@/services/api";
import { API_BASE } from "@/config/constants";
import type {
  ActiveGroupCampaignsResponse,
  GroupCampaignDetailsResponse,
  GroupCampaignFilters,
  GroupCampaignJob,
  GroupCampaignListResponse,
  GroupHistoryFilters,
  GroupHistoryResponse,
  GroupSettings,
} from "../types";
type GroupApiClient = {
  get<T = any>(url: string, config?: any): Promise<T>;
  post<T = any>(url: string, data?: any, config?: any): Promise<T>;
  put<T = any>(url: string, data?: any, config?: any): Promise<T>;
  delete<T = any>(url: string, config?: any): Promise<T>;
};
const request = api as unknown as GroupApiClient;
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
  const blob = await request.get("/api/groups/media/file", {
    params: { token: value },
    responseType: "blob",
  });
  return blob instanceof Blob ? URL.createObjectURL(blob) : "";
}
export const getAiCredentials = () => request.get("/api/groups/credentials");
export const addAiCredential = (data) => request.post("/api/groups/credentials", data);
export const updateAiCredential = (id, data) => request.put(`/api/groups/credentials/${encodeURIComponent(id)}`, data);
export const deleteAiCredential = (id) => request.delete(`/api/groups/credentials/${encodeURIComponent(id)}`);
export async function getGroupSettings(signal?: AbortSignal): Promise<GroupSettings> {
  for (let attempt = 0; attempt < 3; attempt += 1) {
    try {
      return await request.get<GroupSettings>("/api/groups/settings", { signal });
    } catch (error) {
      if (error.status || error.code === "ERR_CANCELED" || signal?.aborted || attempt === 2) throw error;
      await new Promise((resolve) => setTimeout(resolve, 500 * (attempt + 1)));
    }
  }
}
export function saveGroupSettings(data) {
  return request.put("/api/groups/settings", data);
}
export function testGroupAiConnection(data) {
  return request.post("/api/groups/settings/test", data);
}
export function getGeminiModels(data) {
  return request.post("/api/groups/ai/gemini-models", data);
}
export function generateGroupPosts(data, signal) {
  return request.post("/api/groups/ai/generate-posts", data, { timeout: 240000, signal });
}
export function generateGroupComments(data, signal) {
  return request.post("/api/groups/ai/generate-comments", data, { timeout: 240000, signal });
}
export async function runGroupCampaign(data: Record<string, unknown>): Promise<GroupCampaignJob> {
  return request.post<GroupCampaignJob>("/api/groups/campaign", data);
}
export function getGroupCampaign(jobId: string | number, signal?: AbortSignal): Promise<GroupCampaignJob> {
  return request.get<GroupCampaignJob>(`/api/groups/campaign/${jobId}`, { signal });
}
export function getCurrentGroupCampaign(signal?: AbortSignal): Promise<GroupCampaignJob | null> {
  return request.get<GroupCampaignJob | null>("/api/groups/campaign/current", { signal });
}
export function getActiveGroupCampaigns(signal?: AbortSignal): Promise<ActiveGroupCampaignsResponse> {
  return request.get<ActiveGroupCampaignsResponse>("/api/groups/campaign/active", { signal });
}
export function getScheduledGroupCampaigns(signal?: AbortSignal) {
  return request.get("/api/groups/campaign/scheduled", { signal });
}
export function stopGroupCampaign(jobId: string | number): Promise<GroupCampaignJob> {
  return request.post<GroupCampaignJob>(`/api/groups/campaign/${jobId}/stop`);
}
export function pauseGroupCampaign(jobId: string | number): Promise<GroupCampaignJob> {
  return request.post<GroupCampaignJob>(`/api/groups/campaign/${jobId}/pause`);
}
export function resumeGroupCampaign(jobId: string | number): Promise<GroupCampaignJob> {
  return request.post<GroupCampaignJob>(`/api/groups/campaign/${jobId}/resume`);
}
export function parseGroupFileSource(data) {
  return request.post("/api/groups/source/parse", data, { timeout: 120000 });
}
export function uploadGroupSourceFile(formData) {
  return request.post("/api/groups/source/upload", formData, {
    headers: { "Content-Type": "multipart/form-data" },
  });
}
export function searchGroupSource(data) {
  return request.post("/api/groups/source/search", data, { timeout: 360000 });
}
export function getGroupPostingHistory() {
  return request.get("/api/groups/source/history");
}
export function getGroupTemplateUrl() {
  return `${API_BASE}/api/groups/source/template`;
}
export async function downloadGroupTemplate() {
  try {
    const res = await request.get("/api/groups/source/template", { responseType: "blob" });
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
  return request.post(url, formData, {
    headers: { "Content-Type": "multipart/form-data" },
  });
}
export function getGroupMediaList(campaignId = null) {
  const url = campaignId
    ? `/api/groups/media/list?campaign_id=${encodeURIComponent(campaignId)}`
    : "/api/groups/media/list";
  return request.get(url);
}
export function getGroupCampaigns(params: GroupCampaignFilters, signal?: AbortSignal): Promise<GroupCampaignListResponse> {
  return request.get<GroupCampaignListResponse>("/api/groups/campaigns", { params, signal });
}
export function saveGroupCampaignDraft(data) {
  return request.post("/api/groups/campaigns/draft", data);
}
export function getGroupCampaignDetails(campaignId: string | number, signal?: AbortSignal): Promise<GroupCampaignDetailsResponse> {
  return request.get<GroupCampaignDetailsResponse>(`/api/groups/campaigns/${encodeURIComponent(campaignId)}/details`, { signal });
}
export function getGroupCampaignRerunConfig(campaignId) {
  return request.get(`/api/groups/campaigns/${encodeURIComponent(campaignId)}/rerun`);
}
export function deleteGroupCampaign(campaignId) {
  return request.delete(`/api/groups/campaigns/${encodeURIComponent(campaignId)}`);
}
export function getGroupHistoryRecords(params: GroupHistoryFilters, signal?: AbortSignal): Promise<GroupHistoryResponse> {
  return request.get<GroupHistoryResponse>("/api/groups/history", { params, signal });
}
export function getGroupHistoryCampaignOptions(signal?: AbortSignal): Promise<GroupHistoryResponse> {
  return request.get<GroupHistoryResponse>("/api/groups/history/campaigns", { signal });
}
export function openGroupHistoryRecord(logId) {
  return request.post(`/api/groups/history/${encodeURIComponent(logId)}/open`);
}
