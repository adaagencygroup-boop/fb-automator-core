"use client";

import { useMutation } from "@tanstack/react-query";
import { generateGroupComments, runGroupCampaign } from "../api";
import type {
  GroupAiGenerationResponse,
  GroupAiGenerationVariables,
  GroupCampaignJob,
} from "../types";

export function useGenerateGroupComments() {
  return useMutation<
    GroupAiGenerationResponse,
    Error,
    GroupAiGenerationVariables
  >({
    mutationFn: ({ data, signal }) => generateGroupComments(data, signal),
  });
}

export function useRunCommentCampaign() {
  return useMutation<GroupCampaignJob, Error, Record<string, unknown>>({
    mutationFn: (data) => runGroupCampaign({ ...data, action_type: "COMMENT" }),
  });
}
