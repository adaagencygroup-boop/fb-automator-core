"use client";
import GroupCampaignWorkspace from "../workspace/GroupCampaignWorkspace";
export default function GroupPostModule({ freshCampaign = false }) {
  return <GroupCampaignWorkspace actionType="POST" freshCampaign={freshCampaign} />;
}
