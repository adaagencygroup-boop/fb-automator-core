import GroupQueryProvider from "@/modules/module_07_group_spam/queries/GroupQueryProvider";
export default function GroupsLayout({ children }) {
  return <GroupQueryProvider>{children}</GroupQueryProvider>;
}
