"use client";
import { useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useSession } from "@/components/SessionContext";
function SessionQueryProvider({ children }) {
  const [client] = useState(() => new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 15_000,
        gcTime: 5 * 60_000,
        retry: (failureCount, error) => {
          const apiError = error as Error & { status?: number; code?: string };
          return failureCount < 1 && apiError.status !== 401 && apiError.status !== 403 && apiError.code !== "ERR_CANCELED" && (!apiError.status || apiError.status >= 500);
        },
        refetchOnWindowFocus: true,
      },
      mutations: { retry: false },
    },
  }));
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
export default function GroupQueryProvider({ children }) {
  const session = useSession();
  return <SessionQueryProvider key={session?.user?.id ?? "anonymous"}>{children}</SessionQueryProvider>;
}
