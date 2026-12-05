"use client";
import GroupCampaignWorkspace from "../workspace/GroupCampaignWorkspace";
export default function GroupCommentModule({ freshCampaign = false }) {
  return <GroupCampaignWorkspace actionType="COMMENT" freshCampaign={freshCampaign} />;
}
