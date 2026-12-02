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
        retry: (failureCount, error) => failureCount < 1 && error?.status !== 401 && error?.status !== 403 && error?.code !== "ERR_CANCELED" && (!error?.status || error.status >= 500),
        refetchOnWindowFocus: true,
      },
      mutations: { retry: false },
    },
  }));
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

export default function GroupQueryProvider({ children }) {
  const session = useSession();
  // A new signed-in user gets a new in-memory cache. Nothing is persisted to storage.
  return <SessionQueryProvider key={session?.user?.id ?? "anonymous"}>{children}</SessionQueryProvider>;
}
