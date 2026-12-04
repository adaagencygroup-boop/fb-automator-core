import { CATEGORY_COLORS } from "@/modules/module_10_group_scan/member-list/_components/CreateCategoryModal";
export function pageListColor(list) {
  if (list?.color) return list.color;
  const id = Number(list?.id) || 0;
  return CATEGORY_COLORS[Math.abs(id) % CATEGORY_COLORS.length];
}