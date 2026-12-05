import GroupHistoryModule from "@/modules/module_07_group_spam/components/history";
import { pageMetadata } from "@/config/navigation";
export const metadata = pageMetadata("groups.history");
export default function Page() {
  return <GroupHistoryModule />;
}
