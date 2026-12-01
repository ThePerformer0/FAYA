/// <reference lib="webworker" />

/**
 * Service Worker PWA Faya (Workbox injectManifest + Web Push).
 * - Précache le shell statique buildé par Vite.
 * - Cache en NetworkFirst uniquement les routes publiques consultatives (dépôts, catalogue, settings, géocodage).
 * - Ne met JAMAIS en cache les routes privées (/auth, /orders, /depot, /notifications) ni les mutations.
 * - Reçoit et affiche les alertes Web Push VAPID et ouvre l'écran cible au clic.
 */

import { clientsClaim } from "workbox-core";
import { ExpirationPlugin } from "workbox-expiration";
import { cleanupOutdatedCaches, createHandlerBoundToURL, precacheAndRoute } from "workbox-precaching";
import { NavigationRoute, registerRoute } from "workbox-routing";
import { CacheFirst, NetworkFirst } from "workbox-strategies";

declare const self: ServiceWorkerGlobalScope & {
  __WB_MANIFEST: Array<{ url: string; revision: string | null }>;
};

self.skipWaiting();
clientsClaim();

cleanupOutdatedCaches();
precacheAndRoute(self.__WB_MANIFEST);

// Navigation SPA hors-ligne vers index.html (hors /api, /admin, /media)
registerRoute(
  new NavigationRoute(createHandlerBoundToURL("/index.html"), {
    denylist: [/^\/api\//, /^\/admin\//, /^\/media\//, /^\/static\//],
  }),
);

// Routes publiques consultatives uniquement (mode hors-ligne lecture seule)
const PUBLIC_API_PREFIXES = [
  "/api/v1/depots/",
  "/api/v1/catalog/",
  "/api/v1/settings/public/",
  "/api/v1/geo/geocode/",
];

registerRoute(
  ({ request, url }) =>
    request.method === "GET" &&
    PUBLIC_API_PREFIXES.some((prefix) => url.pathname.startsWith(prefix)),
  new NetworkFirst({
    cacheName: "faya-public-api-v1",
    networkTimeoutSeconds: 4,
    plugins: [
      new ExpirationPlugin({
        maxEntries: 80,
        maxAgeSeconds: 24 * 60 * 60,
      }),
    ],
  }),
);

// Images produits WebP optimisées (/media/)
registerRoute(
  ({ request, url }) => request.method === "GET" && url.pathname.startsWith("/media/"),
  new CacheFirst({
    cacheName: "faya-media-v1",
    plugins: [
      new ExpirationPlugin({
        maxEntries: 100,
        maxAgeSeconds: 30 * 24 * 60 * 60,
      }),
    ],
  }),
);

interface FayaPushPayload {
  id?: string;
  type?: string;
  title?: string;
  body?: string;
  data?: {
    url?: string;
    order_id?: string;
    order_reference?: string;
    [key: string]: unknown;
  };
}

self.addEventListener("push", (event) => {
  let payload: FayaPushPayload = {};
  if (event.data) {
    try {
      payload = event.data.json() as FayaPushPayload;
    } catch {
      payload = { body: event.data.text() };
    }
  }

  const title = payload.title || "Faya";
  const body = payload.body || "Nouvelle mise à jour disponible dans Faya.";
  const targetUrl =
    payload.data && typeof payload.data.url === "string" && payload.data.url.startsWith("/")
      ? payload.data.url
      : "/notifications";

  event.waitUntil(
    self.registration.showNotification(title, {
      body,
      icon: "/pwa-192.png",
      badge: "/pwa-192.png",
      tag: payload.id || payload.type || "faya-notification",
      data: {
        ...(payload.data ?? {}),
        url: targetUrl,
      },
    }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const data = (event.notification.data ?? {}) as { url?: string };
  const targetUrl =
    typeof data.url === "string" && data.url.startsWith("/") ? data.url : "/notifications";

  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((windowClients) => {
      for (const client of windowClients) {
        if ("focus" in client) {
          void client.navigate(targetUrl);
          return client.focus();
        }
      }
      return self.clients.openWindow(targetUrl);
    }),
  );
});
