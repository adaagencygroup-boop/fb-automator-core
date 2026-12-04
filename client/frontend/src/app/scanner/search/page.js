import { PageScannerSearch } from "@/modules/module_11_page_scanner";
import { pageMetadata } from "@/config/navigation";
export const metadata = pageMetadata("scanner.search");
export default function Page() {
  return <PageScannerSearch />;
}