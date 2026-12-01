/**
 * Persistance consultative hors-ligne (CDC §11.3) pour TanStack Query.
 * Stocke UNIQUEMENT les requêtes publiques de lecture (dépôts, catalogue, réglages publics)
 * dans localStorage (max 24 h, max 25 entrées). Ne stocke JAMAIS de données privées ni de jetons.
 */

import type { QueryClient, QueryKey } from "@tanstack/react-query";

const CACHE_STORAGE_KEY = "faya_public_query_cache_v1";
const LAST_SYNC_STORAGE_KEY = "faya_last_sync_iso";
const MAX_CACHE_AGE_MS = 24 * 60 * 60 * 1000;
const MAX_PERSISTED_ENTRIES = 25;
const PUBLIC_QUERY_ROOTS = new Set(["depots", "catalog", "settings"]);

interface PersistedEntry {
  queryKey: QueryKey;
  data: unknown;
  dataUpdatedAt: number;
}

function isPublicQueryKey(queryKey: QueryKey): boolean {
  const root = queryKey[0];
  return typeof root === "string" && PUBLIC_QUERY_ROOTS.has(root);
}

export function readStoredLastSyncIso(): string | null {
  try {
    const raw = window.localStorage.getItem(LAST_SYNC_STORAGE_KEY);
    return raw && raw.length >= 10 ? raw : null;
  } catch {
    return null;
  }
}

export function writeStoredLastSyncIso(iso: string): void {
  try {
    window.localStorage.setItem(LAST_SYNC_STORAGE_KEY, iso);
  } catch {
    // Mode privé strict ou quota plein
  }
}

export function hydratePublicQueryCache(queryClient: QueryClient): void {
  try {
    const raw = window.localStorage.getItem(CACHE_STORAGE_KEY);
    if (!raw) return;
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed)) return;

    const now = Date.now();
    for (const entry of parsed as PersistedEntry[]) {
      if (
        !entry ||
        !Array.isArray(entry.queryKey) ||
        !isPublicQueryKey(entry.queryKey) ||
        typeof entry.dataUpdatedAt !== "number" ||
        now - entry.dataUpdatedAt > MAX_CACHE_AGE_MS
      ) {
        continue;
      }
      queryClient.setQueryData(entry.queryKey, entry.data, {
        updatedAt: entry.dataUpdatedAt,
      });
    }
  } catch {
    // Ignore les données corrompues ou un stockage bloqué
  }
}

export function attachPublicQueryCachePersistence(queryClient: QueryClient): () => void {
  let saveTimer: number | null = null;

  const flush = () => {
    saveTimer = null;
    try {
      const now = Date.now();
      const entries: PersistedEntry[] = queryClient
        .getQueryCache()
        .getAll()
        .filter(
          (query) =>
            query.state.status === "success" &&
            query.state.data !== undefined &&
            isPublicQueryKey(query.queryKey) &&
            now - query.state.dataUpdatedAt <= MAX_CACHE_AGE_MS,
        )
        .sort((a, b) => b.state.dataUpdatedAt - a.state.dataUpdatedAt)
        .slice(0, MAX_PERSISTED_ENTRIES)
        .map((query) => ({
          queryKey: query.queryKey,
          data: query.state.data,
          dataUpdatedAt: query.state.dataUpdatedAt,
        }));

      window.localStorage.setItem(CACHE_STORAGE_KEY, JSON.stringify(entries));
    } catch {
      // Quota localStorage dépassé : la persistance est purement opportuniste
    }
  };

  const unsubscribe = queryClient.getQueryCache().subscribe((event) => {
    if (event.type !== "updated" || event.action.type !== "success") return;
    if (!isPublicQueryKey(event.query.queryKey)) return;
    if (saveTimer !== null) return;
    saveTimer = window.setTimeout(flush, 600);
  });

  return () => {
    unsubscribe();
    if (saveTimer !== null) {
      window.clearTimeout(saveTimer);
    }
  };
}
