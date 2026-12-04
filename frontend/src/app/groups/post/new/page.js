import GroupPostModule from "@/modules/module_07_group_spam/post";
import { pageMetadata } from "@/config/navigation";

export const metadata = pageMetadata("groups.post");

export default function NewGroupPostPage() {
  return <GroupPostModule freshCampaign />;
}
