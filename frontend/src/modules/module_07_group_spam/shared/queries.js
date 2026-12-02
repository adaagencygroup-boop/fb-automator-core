"use client";

import { useCallback, useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { getSessionUserId } from "@/services/sessionIdentity.mjs";
import { getGroupCampaigns, getGroupCampaignDetails, getGroupHistoryRecords, getGroupHistoryCampaignOptions, deleteGroupCampaign } from "../service";

const scope = () => ["module-07", getSessionUserId() || "anonymous"];

export const groupQueryKeys = {
  get all() { return scope(); },
  get campaigns() { return [...scope(), "campaigns"]; },
  campaignList: (params) => [...scope(), "campaigns", params],
  details: (id) => [...scope(), "details", String(id ?? "")],
  get history() { return [...scope(), "history"]; },
  historyList: (params) => [...scope(), "history", params],
  get historyCampaignOptions() { return [...scope(), "history-campaign-options"]; },
};

export function useDebouncedSearch(value) {
  const [search, setSearch] = useState(value.trim());
  useEffect(() => {
    const timer = setTimeout(() => setSearch(value.trim()), 300);
    return () => clearTimeout(timer);
  }, [value]);
  return [search, (next = value) => setSearch(next.trim())];
}

export function useGroupCampaigns(params, enabled = true) {
  return useQuery({
    queryKey: groupQueryKeys.campaignList(params),
    queryFn: ({ signal }) => getGroupCampaigns(params, signal),
    enabled,
  });
}

export function useGroupHistory(params, enabled = true) {
  return useQuery({
    queryKey: groupQueryKeys.historyList(params),
    queryFn: ({ signal }) => getGroupHistoryRecords(params, signal),
    enabled,
  });
}

export function useGroupHistoryCampaignOptions() {
  return useQuery({
    queryKey: groupQueryKeys.historyCampaignOptions,
    queryFn: ({ signal }) => getGroupHistoryCampaignOptions(signal),
    staleTime: 5 * 60 * 1000,
  });
}

export function useGroupCampaignDetails(id, enabled = true) {
  return useQuery({
    queryKey: groupQueryKeys.details(id),
    queryFn: ({ signal }) => getGroupCampaignDetails(id, signal),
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
      client.setQueriesData({ queryKey: groupQueryKeys.campaigns }, (data) => data ? {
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

export function useInvalidateGroupResults() {
  const client = useQueryClient();
  return useCallback(() => {
    void client.invalidateQueries({ queryKey: groupQueryKeys.all });
  }, [client]);
}
