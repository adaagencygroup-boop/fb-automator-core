"use client";

import GroupCampaignWorkspace from "../workspace";

export default function GroupCommentModule({ freshCampaign = false }) {
  return <GroupCampaignWorkspace actionType="COMMENT" freshCampaign={freshCampaign} />;
}
