import { Suspense } from "react";
import { CampaignDetailQueryPage } from "@/modules/module_07_group_spam/components/campaigns/detail";
import { pageMetadata } from "@/config/navigation";
export const metadata = pageMetadata("groups.campaigns");
export default function CampaignDetailPage() {
  return (
    <Suspense fallback={<p role="status" className="text-sm text-slate-500">Đang tải chi tiết chiến dịch...</p>}>
      <CampaignDetailQueryPage />
    </Suspense>
  );
}
