import GroupCommentModule from "@/modules/module_07_group_spam/components/comment";
import { pageMetadata } from "@/config/navigation";
export const metadata = pageMetadata("groups.comment");
export default function NewGroupCommentPage() {
  return <GroupCommentModule freshCampaign />;
}
