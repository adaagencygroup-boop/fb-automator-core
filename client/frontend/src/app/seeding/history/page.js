import InteractionSeedingModule from "@/modules/module_08_interaction_seeding";
import { pageMetadata } from "@/config/navigation";
export const metadata = pageMetadata("seeding.history");
export default function Page() {
  return <InteractionSeedingModule subPage="seeding.history" />;
}