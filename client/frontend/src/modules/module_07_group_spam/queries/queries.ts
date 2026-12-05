"use client";
import { useCallback, useEffect, useState } from "react";
import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { getSessionUserId } from "@/services/sessionIdentity.mjs";
import type {
  GroupAiGenerationVariables,
  GroupAiGenerationResponse,
  GroupCampaignFilters,
  GroupCampaignListResponse,
  GroupCampaignJob,
  GroupCampaignToggleVariables,
  GroupHistoryFilters,
  GroupMediaUploadVariables,
  GroupMediaUploadResponse,
} from "../types";
import {
  getActiveGroupCampaigns,
  getGroupCampaigns,
  getGroupCampaignDetails,
  getGroupHistoryRecords,
  getGroupHistoryCampaignOptions,
  getGroupCampaignRerunConfig,
  getGroupCampaign,
  getCurrentGroupCampaign,
  getScheduledGroupCampaigns,
  getGroupSettings,
  openGroupHistoryRecord,
  deleteGroupCampaign,
  generateGroupPosts,
  generateGroupComments,
  runGroupCampaign,
  stopGroupCampaign,
  pauseGroupCampaign,
  resumeGroupCampaign,
  saveGroupSettings,
  saveGroupCampaignDraft,
  uploadGroupMedia,
  parseGroupFileSource,
  searchGroupSource,
  downloadGroupTemplate,
  fetchGroupMediaBlobUrl,
} from "../api";
const scope = () => ["module-07", getSessionUserId() || "anonymous"];
export const groupQueryKeys = {
  get all() { return scope(); },
  get campaigns() { return [...scope(), "campaigns"]; },
  campaignList: (params) => [...scope(), "campaigns", params],
  details: (id) => [...scope(), "details", String(id ?? "")],
  rerunConfig: (id) => [...scope(), "rerun-config", String(id ?? "")],
  get activeCampaigns() { return [...scope(), "active-campaigns"]; },
  get settings() { return [...scope(), "settings"]; },
  get currentCampaign() { return [...scope(), "current-campaign"]; },
  get scheduledCampaigns() { return [...scope(), "scheduled-campaigns"]; },
  campaignJob: (id) => [...scope(), "campaign-job", String(id ?? "")],
  get history() { return [...scope(), "history"]; },
  historyList: (params) => [...scope(), "history", params],
  get historyCampaignOptions() { return [...scope(), "history-campaign-options"]; },
};
export const groupSettingsQueryOptions = () => queryOptions({
  queryKey: groupQueryKeys.settings,
  queryFn: ({ signal }) => getGroupSettings(signal),
});
export const activeGroupCampaignsQueryOptions = () => queryOptions({
  queryKey: groupQueryKeys.activeCampaigns,
  queryFn: ({ signal }) => getActiveGroupCampaigns(signal),
  refetchInterval: 2_000,
});
export const groupCampaignListQueryOptions = (params: GroupCampaignFilters) => queryOptions({
  queryKey: groupQueryKeys.campaignList(params),
  queryFn: ({ signal }) => getGroupCampaigns(params, signal),
});
export const groupHistoryQueryOptions = (params: GroupHistoryFilters) => queryOptions({
  queryKey: groupQueryKeys.historyList(params),
  queryFn: ({ signal }) => getGroupHistoryRecords(params, signal),
});
export const groupHistoryCampaignOptionsQueryOptions = () => queryOptions({
  queryKey: groupQueryKeys.historyCampaignOptions,
  queryFn: ({ signal }) => getGroupHistoryCampaignOptions(signal),
  staleTime: 5 * 60 * 1000,
});
export const groupCampaignDetailsQueryOptions = (id: string | number) => queryOptions({
  queryKey: groupQueryKeys.details(id),
  queryFn: ({ signal }) => getGroupCampaignDetails(id, signal),
});
export const groupCampaignRerunConfigQueryOptions = (id: string | number) => queryOptions({
  queryKey: groupQueryKeys.rerunConfig(id),
  queryFn: () => getGroupCampaignRerunConfig(id),
  staleTime: 0,
});
export const currentGroupCampaignQueryOptions = () => queryOptions({
  queryKey: groupQueryKeys.currentCampaign,
  queryFn: ({ signal }) => getCurrentGroupCampaign(signal),
  staleTime: 0,
});
export const scheduledGroupCampaignsQueryOptions = () => queryOptions({
  queryKey: groupQueryKeys.scheduledCampaigns,
  queryFn: ({ signal }) => getScheduledGroupCampaigns(signal),
  staleTime: 0,
});
export const groupCampaignJobQueryOptions = (id: string | number) => queryOptions({
  queryKey: groupQueryKeys.campaignJob(id),
  queryFn: ({ signal }) => getGroupCampaign(id, signal),
  staleTime: 0,
});
export function useGroupSettings() {
  return useQuery(groupSettingsQueryOptions());
}
export function useActiveGroupCampaigns() {
  return useQuery(activeGroupCampaignsQueryOptions());
}
export function useDebouncedSearch(value) {
  const [search, setSearch] = useState(value.trim());
  useEffect(() => {
    const timer = setTimeout(() => setSearch(value.trim()), 300);
    return () => clearTimeout(timer);
  }, [value]);
  return [search, (next = value) => setSearch(next.trim())];
}
export function useGroupCampaigns(params: GroupCampaignFilters, enabled = true) {
  return useQuery({
    ...groupCampaignListQueryOptions(params),
    enabled,
  });
}
export function useGroupHistory(params: GroupHistoryFilters, enabled = true) {
  return useQuery({
    ...groupHistoryQueryOptions(params),
    enabled,
  });
}
export function useGroupHistoryCampaignOptions() {
  return useQuery(groupHistoryCampaignOptionsQueryOptions());
}
export function useGroupCampaignDetails(id, enabled = true) {
  return useQuery({
    ...groupCampaignDetailsQueryOptions(id),
    enabled: enabled && Boolean(id),
  });
}
export function useDeleteGroupCampaign() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: deleteGroupCampaign,
    onSuccess: async (_, id) => {
      await client.cancelQueries({ queryKey: groupQueryKeys.details(id) });
      client.removeQueries({ queryKey: groupQueryKeys.details(id), exact: true });
      client.setQueriesData<GroupCampaignListResponse>({ queryKey: groupQueryKeys.campaigns }, (data) => data ? {
        ...data,
        campaigns: (data.campaigns || []).filter((campaign) => String(campaign.id) !== String(id)),
      } : data);
      await Promise.all([
        client.invalidateQueries({ queryKey: groupQueryKeys.campaigns }),
        client.invalidateQueries({ queryKey: groupQueryKeys.history }),
      ]);
    },
  });
}
export function useOpenGroupHistoryRecord() {
  return useMutation({ mutationFn: openGroupHistoryRecord });
}
export function useRunGroupCampaign() {
  return useMutation({ mutationFn: runGroupCampaign });
}
export function useStopGroupCampaign() {
  const client = useQueryClient();
  return useMutation<GroupCampaignJob, Error, string | number>({
    mutationFn: stopGroupCampaign,
    onSuccess: () => client.invalidateQueries({ queryKey: groupQueryKeys.activeCampaigns }),
  });
}
export function useToggleGroupCampaign() {
  const client = useQueryClient();
  return useMutation<GroupCampaignJob, Error, GroupCampaignToggleVariables>({
    mutationFn: ({ jobId, resume }) => resume ? resumeGroupCampaign(jobId) : pauseGroupCampaign(jobId),
    onSuccess: () => client.invalidateQueries({ queryKey: groupQueryKeys.activeCampaigns }),
  });
}
export function useSaveGroupSettings() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: saveGroupSettings,
    onSuccess: () => client.invalidateQueries({ queryKey: groupQueryKeys.settings }),
  });
}
export function useSaveGroupCampaignDraft() {
  return useMutation({ mutationFn: saveGroupCampaignDraft });
}
export function useUploadGroupMedia() {
  return useMutation<GroupMediaUploadResponse, Error, GroupMediaUploadVariables>({ mutationFn: ({ formData, campaignId }) => uploadGroupMedia(formData, campaignId) });
}
export function useGenerateGroupPosts() {
  return useMutation<GroupAiGenerationResponse, Error, GroupAiGenerationVariables>({ mutationFn: ({ data, signal }) => generateGroupPosts(data, signal) });
}
export function useGenerateGroupComments() {
  return useMutation<GroupAiGenerationResponse, Error, GroupAiGenerationVariables>({ mutationFn: ({ data, signal }) => generateGroupComments(data, signal) });
}
export function useParseGroupFileSource() {
  return useMutation({ mutationFn: parseGroupFileSource });
}
export function useSearchGroupSource() {
  return useMutation({ mutationFn: searchGroupSource });
}
export function useDownloadGroupTemplate() {
  return useMutation({ mutationFn: downloadGroupTemplate });
}
export function useFetchGroupMediaBlobUrl() {
  return useMutation({ mutationFn: fetchGroupMediaBlobUrl });
}
export function useInvalidateGroupResults() {
  const client = useQueryClient();
  return useCallback(() => {
    void client.invalidateQueries({ queryKey: groupQueryKeys.all });
  }, [client]);
}
