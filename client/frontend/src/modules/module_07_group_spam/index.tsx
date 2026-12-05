"use client";
import GroupPostModule from "./components/post";
import GroupCommentModule from "./components/comment";
import GroupHistoryModule from "./components/history";
import GroupCampaignsModule from "./components/campaigns";
export { GroupPostModule, GroupCommentModule, GroupHistoryModule, GroupCampaignsModule };
export default function GroupSpamModule({ subPage = "groups.post" }) {
  if (subPage === "groups.comment") {
    return <GroupCommentModule />;
  }
  if (subPage === "groups.history") {
    return <GroupHistoryModule />;
  }
  if (subPage === "groups.campaigns") {
    return <GroupCampaignsModule />;
  }
  return <GroupPostModule />;
}
