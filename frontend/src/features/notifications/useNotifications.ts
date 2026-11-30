/**
 * Hooks TanStack Query typés pour les notifications in-app et abonnements Web Push (Jalon 4).
 */

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiClient, extractApiError } from "../../api/client";
import type { components } from "../../api/schema";
import { useNetworkStatus } from "../../shared/NetworkContext";

export type NotificationItem = components["schemas"]["Notification"];
export type NotificationType = components["schemas"]["NotificationTypeEnum"];
export type PaginatedNotificationList = components["schemas"]["PaginatedNotificationList"];
export type UnreadNotificationCount = components["schemas"]["UnreadNotificationCount"];
export type MarkAllNotificationsReadResponse =
  components["schemas"]["MarkAllNotificationsReadResponse"];
export type PushConfig = components["schemas"]["PushConfig"];
export type PushSubscriptionItem = components["schemas"]["PushSubscription"];
export type PaginatedPushSubscriptionList = components["schemas"]["PaginatedPushSubscriptionList"];
export type PushSubscriptionCreatePayload =
  components["schemas"]["PushSubscriptionCreateRequestRequest"];

export type NotificationFilter = "ALL" | "UNREAD" | "READ";
export type BrowserPushStatus = "unsupported" | "denied" | "granted" | "default";

function resolveStatus(response: unknown): number {
  return (response as Response | undefined)?.status ?? 500;
}

export function getBrowserPushStatus(): BrowserPushStatus {
  if (
    typeof window === "undefined" ||
    !("Notification" in window) ||
    !("serviceWorker" in navigator) ||
    !("PushManager" in window)
  ) {
    return "unsupported";
  }
  const perm = window.Notification.permission;
  if (perm === "granted") return "granted";
  if (perm === "denied") return "denied";
  return "default";
}

export function urlBase64ToUint8Array(base64String: string): Uint8Array<ArrayBuffer> {
  const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
  const rawData = window.atob(base64);
  const buffer = new ArrayBuffer(rawData.length);
  const outputArray = new Uint8Array(buffer);
  for (let i = 0; i < rawData.length; i += 1) {
    outputArray[i] = rawData.charCodeAt(i);
  }
  return outputArray;
}

export function extractNotificationTargetUrl(item: NotificationItem): string | null {
  if (!item.data || typeof item.data !== "object") return null;
  const candidate = (item.data as Record<string, unknown>).url;
  if (typeof candidate === "string" && candidate.startsWith("/")) {
    return candidate;
  }
  return null;
}

export function notificationAccentClass(item: NotificationItem): string {
  if (item.is_read) return "border-ink-300";
  switch (item.notification_type) {
    case "ORDER_CONFIRMED":
    case "ORDER_PICKED_UP":
    case "CUSTOMER_SUSPENSION_LIFTED":
      return "border-open";
    case "ORDER_REFUSED":
    case "ORDER_EXPIRED_NO_RESPONSE":
    case "ORDER_EXPIRED_NO_PICKUP":
    case "CUSTOMER_SUSPENDED":
      return "border-danger";
    default:
      return "border-action";
  }
}

/* === Hooks Notifications === */

export function useUnreadNotificationCount(options: { enabled?: boolean } = {}) {
  const { enabled = true } = options;

  return useQuery<UnreadNotificationCount>({
    queryKey: ["notifications", "unread-count"],
    enabled,
    queryFn: async () => {
      const { data, error, response } = await apiClient.GET("/api/v1/notifications/unread-count/");
      if (error || !data) {
        throw extractApiError(error, resolveStatus(response));
      }
      return data;
    },
    staleTime: 10_000,
    refetchInterval: 20_000,
  });
}

export function useNotifications(
  options: { filter?: NotificationFilter; page?: number; enabled?: boolean } = {},
) {
  const { markSynced } = useNetworkStatus();
  const { filter = "ALL", page = 1, enabled = true } = options;

  return useQuery<PaginatedNotificationList>({
    queryKey: ["notifications", "list", { filter, page }],
    enabled,
    queryFn: async () => {
      const query: { is_read?: boolean; page?: number; page_size?: number } = { page_size: 20 };
      if (filter === "UNREAD") query.is_read = false;
      if (filter === "READ") query.is_read = true;
      if (page > 1) query.page = page;

      const { data, error, response } = await apiClient.GET("/api/v1/notifications/", {
        params: { query },
      });
      if (error || !data) {
        throw extractApiError(error, resolveStatus(response));
      }
      markSynced();
      return data;
    },
    placeholderData: keepPreviousData,
    staleTime: 10_000,
    refetchInterval: 20_000,
  });
}

export function useMarkNotificationRead() {
  const queryClient = useQueryClient();

  return useMutation<NotificationItem, unknown, string>({
    mutationFn: async (notificationId) => {
      const { data, error, response } = await apiClient.POST(
        "/api/v1/notifications/{notification_id}/read/",
        { params: { path: { notification_id: notificationId } } },
      );
      if (error || !data) {
        throw extractApiError(error, resolveStatus(response));
      }
      return data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["notifications"] });
    },
  });
}

export function useMarkAllNotificationsRead() {
  const queryClient = useQueryClient();

  return useMutation<MarkAllNotificationsReadResponse, unknown, void>({
    mutationFn: async () => {
      const { data, error, response } = await apiClient.POST("/api/v1/notifications/read-all/");
      if (error || !data) {
        throw extractApiError(error, resolveStatus(response));
      }
      return data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["notifications"] });
    },
  });
}

/* === Hooks Web Push === */

export function usePushConfig(options: { enabled?: boolean } = {}) {
  const { enabled = true } = options;

  return useQuery<PushConfig>({
    queryKey: ["notifications", "push-config"],
    enabled,
    queryFn: async () => {
      const { data, error, response } = await apiClient.GET("/api/v1/notifications/push-config/");
      if (error || !data) {
        throw extractApiError(error, resolveStatus(response));
      }
      return data;
    },
    staleTime: 5 * 60_000,
  });
}

export function usePushSubscriptions(options: { enabled?: boolean } = {}) {
  const { enabled = true } = options;

  return useQuery<PaginatedPushSubscriptionList>({
    queryKey: ["notifications", "push-subscriptions"],
    enabled,
    queryFn: async () => {
      const { data, error, response } = await apiClient.GET(
        "/api/v1/notifications/push-subscriptions/",
      );
      if (error || !data) {
        throw extractApiError(error, resolveStatus(response));
      }
      return data;
    },
    staleTime: 30_000,
  });
}

export function useRegisterPushSubscription() {
  const queryClient = useQueryClient();

  return useMutation<PushSubscriptionItem, unknown, PushSubscriptionCreatePayload>({
    mutationFn: async (body) => {
      const { data, error, response } = await apiClient.POST(
        "/api/v1/notifications/push-subscriptions/",
        { body },
      );
      if (error || !data) {
        throw extractApiError(error, resolveStatus(response));
      }
      return data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["notifications", "push-subscriptions"] });
    },
  });
}

export function useDeletePushSubscription() {
  const queryClient = useQueryClient();

  return useMutation<void, unknown, string>({
    mutationFn: async (subscriptionId) => {
      const { error, response } = await apiClient.DELETE(
        "/api/v1/notifications/push-subscriptions/{subscription_id}/",
        { params: { path: { subscription_id: subscriptionId } } },
      );
      if (error) {
        throw extractApiError(error, resolveStatus(response));
      }
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["notifications", "push-subscriptions"] });
    },
  });
}
