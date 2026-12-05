import { useEffect, useState } from "react";
import { useGroupSettings } from "./queries";
export default function useSavedApis() {
  const settingsQuery = useGroupSettings();
  const apis = settingsQuery.data?.credentials || [];
  const [selectedId, setSelectedId] = useState(null);
  useEffect(() => {
    if (settingsQuery.data) {
      setSelectedId((current) => current === null ? (settingsQuery.data.credential_id || "") : current);
    }
  }, [settingsQuery.data]);
  const selected = apis.find((item) => item.id === selectedId && item.configured) || null;
  const error = settingsQuery.error
    ? (settingsQuery.error as any).status
      ? settingsQuery.error.message
      : "Không kết nối được Engine. Kiểm tra Engine rồi thử tải lại."
    : "";
  return {
    apis,
    selectedId: selectedId || "",
    select: setSelectedId,
    selected,
    loading: settingsQuery.isLoading,
    error,
    refresh: settingsQuery.refetch,
  };
}
