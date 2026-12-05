"use client";

import { queryOptions, useQuery } from "@tanstack/react-query";
import {
  getGroupCampaigns,
  getGroupHistoryRecords,
} from "../api";
import type {
  GroupCampaignFilters,
  GroupCampaignListResponse,
  GroupHistoryFilters,
  GroupHistoryResponse,
} from "../types";
import { groupQueryKeys } from "./queries";

const COMMENT_ACTION_TYPE = "COMMENT" as const;

export const commentCampaignListQueryOptions = (
  params: GroupCampaignFilters,
) => {
  const commentParams = { ...params, action_type: COMMENT_ACTION_TYPE };

  return queryOptions<GroupCampaignListResponse>({
    queryKey: groupQueryKeys.campaignList(commentParams),
    queryFn: ({ signal }) => getGroupCampaigns(commentParams, signal),
  });
};

export const commentHistoryQueryOptions = (params: GroupHistoryFilters) => {
  const commentParams = { ...params, action_type: COMMENT_ACTION_TYPE };

  return queryOptions<GroupHistoryResponse>({
    queryKey: groupQueryKeys.historyList(commentParams),
    queryFn: ({ signal }) => getGroupHistoryRecords(commentParams, signal),
  });
};

export function useCommentCampaigns(
  params: GroupCampaignFilters,
  enabled = true,
) {
  return useQuery({
    ...commentCampaignListQueryOptions(params),
    enabled,
  });
}

export function useCommentHistory(
  params: GroupHistoryFilters,
  enabled = true,
) {
  return useQuery({
    ...commentHistoryQueryOptions(params),
    enabled,
  });
}
