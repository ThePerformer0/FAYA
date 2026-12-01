import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import "./i18n";
import "./index.css";
import { App } from "./App";
import {
  attachPublicQueryCachePersistence,
  hydratePublicQueryCache,
} from "./shared/offlineCache";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      staleTime: 30_000,
      gcTime: 24 * 60 * 60 * 1000,
      networkMode: "offlineFirst",
    },
    mutations: {
      networkMode: "online",
    },
  },
});

hydratePublicQueryCache(queryClient);
attachPublicQueryCachePersistence(queryClient);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <App />
    </QueryClientProvider>
  </StrictMode>,
);
