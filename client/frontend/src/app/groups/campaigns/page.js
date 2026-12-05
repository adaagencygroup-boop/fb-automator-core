import GroupCampaignsModule from "@/modules/module_07_group_spam/components/campaigns";
import { pageMetadata } from "@/config/navigation";
export const metadata = pageMetadata("groups.campaigns");
export default function Page() {
  return <GroupCampaignsModule />;
}
