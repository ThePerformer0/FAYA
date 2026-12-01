/**
 * Centre de notifications in-app (/notifications) + activation pédagogique Web Push.
 * Esthétique « Braise sur Sable » : bande charbon en tête, cartes à filet gauche sémantique sur sable chaud.
 */

import {
  IconBell,
  IconBellOff,
  IconBellRinging,
  IconCheck,
  IconChecks,
  IconChevronRight,
} from "@tabler/icons-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";

import { formatIsoTimeInPlatformTz, formatShortDate } from "../../design/formatters";
import { Button, EmptyState, ErrorBanner, FilterChip } from "../../design/ui";
import { useNetworkStatus } from "../../shared/NetworkContext";
import {
  extractNotificationTargetUrl,
  getBrowserPushStatus,
  notificationAccentClass,
  urlBase64ToUint8Array,
  useDeletePushSubscription,
  useMarkAllNotificationsRead,
  useMarkNotificationRead,
  useNotifications,
  usePushConfig,
  usePushSubscriptions,
  useRegisterPushSubscription,
  useUnreadNotificationCount,
  type BrowserPushStatus,
  type NotificationFilter,
  type NotificationItem,
} from "./useNotifications";

const FILTERS: NotificationFilter[] = ["ALL", "UNREAD", "READ"];

function arrayBufferToBase64Url(buffer: ArrayBuffer | null): string {
  if (!buffer) return "";
  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (let i = 0; i < bytes.byteLength; i += 1) {
    binary += String.fromCharCode(bytes[i]);
  }
  return window.btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

export function NotificationsPage() {
  const { t, i18n } = useTranslation();
  const navigate = useNavigate();
  const { isOnline } = useNetworkStatus();

  const [filter, setFilter] = useState<NotificationFilter>("ALL");
  const [page, setPage] = useState(1);
  const [pushStatus, setPushStatus] = useState<BrowserPushStatus>(() => getBrowserPushStatus());
  const [pushFeedback, setPushFeedback] = useState<{ type: "ok" | "err"; text: string } | null>(
    null,
  );
  const [isTogglingPush, setIsTogglingPush] = useState(false);

  const unreadQuery = useUnreadNotificationCount();
  const listQuery = useNotifications({ filter, page });
  const pushConfigQuery = usePushConfig();
  const pushSubsQuery = usePushSubscriptions();

  const markReadMutation = useMarkNotificationRead();
  const markAllMutation = useMarkAllNotificationsRead();
  const registerSubMutation = useRegisterPushSubscription();
  const deleteSubMutation = useDeletePushSubscription();

  const unreadCount = unreadQuery.data?.unread_count ?? 0;
  const notifications = listQuery.data?.results ?? [];
  const totalCount = listQuery.data?.count ?? 0;
  const hasNext = Boolean(listQuery.data?.next);
  const hasPrevious = Boolean(listQuery.data?.previous);

  const serverPushEnabled = Boolean(
    pushConfigQuery.data?.enabled && pushConfigQuery.data?.vapid_public_key,
  );
  const activeSubscriptions = pushSubsQuery.data?.results ?? [];
  const hasServerSubscription = activeSubscriptions.length > 0;

  const handleOpenNotification = async (item: NotificationItem) => {
    if (!item.is_read && isOnline) {
      try {
        await markReadMutation.mutateAsync(item.id);
      } catch {
        // Ne bloque pas la navigation vers la commande
      }
    }
    const targetUrl = extractNotificationTargetUrl(item);
    if (targetUrl) {
      navigate(targetUrl);
    }
  };

  const handleMarkOneRead = async (item: NotificationItem) => {
    if (item.is_read || !isOnline) return;
    try {
      await markReadMutation.mutateAsync(item.id);
    } catch {
      // Erreur silencieuse, l'état serveur reste inchangé
    }
  };

  const handleMarkAllRead = async () => {
    if (!isOnline || unreadCount === 0) return;
    await markAllMutation.mutateAsync();
  };

  const handleEnablePush = async () => {
    setPushFeedback(null);
    if (!isOnline) {
      setPushFeedback({ type: "err", text: t("errors.offlineBody") });
      return;
    }
    const vapidPublicKey = pushConfigQuery.data?.vapid_public_key ?? "";
    if (!serverPushEnabled || !vapidPublicKey) {
      setPushFeedback({ type: "err", text: t("notifications.push.serverDisabled") });
      return;
    }
    if (getBrowserPushStatus() === "unsupported") {
      setPushStatus("unsupported");
      setPushFeedback({ type: "err", text: t("notifications.push.unsupported") });
      return;
    }

    setIsTogglingPush(true);
    try {
      const permission = await window.Notification.requestPermission();
      setPushStatus(permission === "granted" ? "granted" : permission === "denied" ? "denied" : "default");
      if (permission !== "granted") {
        setPushFeedback({ type: "err", text: t("notifications.push.deniedHelp") });
        return;
      }

      const registration = await navigator.serviceWorker.getRegistration();
      if (!registration) {
        setPushFeedback({ type: "err", text: t("notifications.push.swUnavailable") });
        return;
      }

      let subscription = await registration.pushManager.getSubscription();
      if (!subscription) {
        subscription = await registration.pushManager.subscribe({
          userVisibleOnly: true,
          applicationServerKey: urlBase64ToUint8Array(vapidPublicKey),
        });
      }

      const p256dh = arrayBufferToBase64Url(subscription.getKey("p256dh"));
      const auth = arrayBufferToBase64Url(subscription.getKey("auth"));
      if (!subscription.endpoint || !p256dh || !auth) {
        setPushFeedback({ type: "err", text: t("notifications.push.subscribeError") });
        return;
      }

      await registerSubMutation.mutateAsync({
        endpoint: subscription.endpoint,
        p256dh,
        auth,
        user_agent: navigator.userAgent.slice(0, 250),
      });
      setPushFeedback({ type: "ok", text: t("notifications.push.enabledSuccess") });
    } catch (err) {
      setPushFeedback({
        type: "err",
        text: err instanceof Error ? err.message : t("notifications.push.subscribeError"),
      });
    } finally {
      setIsTogglingPush(false);
    }
  };

  const handleDisablePush = async () => {
    setPushFeedback(null);
    if (!isOnline) {
      setPushFeedback({ type: "err", text: t("errors.offlineBody") });
      return;
    }
    setIsTogglingPush(true);
    try {
      const registration =
        "serviceWorker" in navigator ? await navigator.serviceWorker.getRegistration() : undefined;
      const browserSub = registration ? await registration.pushManager.getSubscription() : null;
      const currentEndpoint = browserSub?.endpoint;
      if (browserSub) {
        await browserSub.unsubscribe();
      }

      const targetSub =
        activeSubscriptions.find((s) => s.endpoint === currentEndpoint) ?? activeSubscriptions[0];
      if (targetSub) {
        await deleteSubMutation.mutateAsync(targetSub.id);
      }
      setPushFeedback({ type: "ok", text: t("notifications.push.disabledSuccess") });
    } catch (err) {
      setPushFeedback({
        type: "err",
        text: err instanceof Error ? err.message : t("errors.serverBody"),
      });
    } finally {
      setIsTogglingPush(false);
    }
  };

  return (
    <div className="flex flex-1 flex-col">
      {/* Bande supérieure 30 % nuance sable */}
      <div className="border-b border-header-border bg-header-bg px-4 pt-3 pb-5 text-text">
        <div className="mx-auto max-w-2xl space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2.5">
              <h1 className="font-display text-2xl font-bold uppercase tracking-[0.5px]">
                {t("notifications.title")}
              </h1>
              {unreadCount > 0 && (
                <span className="inline-flex min-h-6 min-w-6 items-center justify-center rounded-sm bg-action px-2 font-mono text-xs font-bold tabular text-on-action">
                  {unreadCount}
                </span>
              )}
            </div>

            {unreadCount > 0 && (
              <button
                type="button"
                disabled={!isOnline || markAllMutation.isPending}
                onClick={() => void handleMarkAllRead()}
                className="inline-flex min-h-10 items-center gap-1.5 rounded-sm bg-header-surface px-3 text-xs font-bold text-text hover:bg-border disabled:opacity-50"
              >
                <IconChecks size={16} stroke={2} aria-hidden="true" />
                <span>{t("notifications.markAllRead")}</span>
              </button>
            )}
          </div>

          <div className="flex flex-wrap gap-2" role="group" aria-label={t("notifications.filterLabel")}>
            {FILTERS.map((f) => (
              <FilterChip
                key={f}
                tone="dark"
                label={t(`notifications.filters.${f}`)}
                selected={filter === f}
                onClick={() => {
                  setFilter(f);
                  setPage(1);
                }}
              />
            ))}
          </div>
        </div>
      </div>

      {/* Corps sur fond sable chaud */}
      <div className="mx-auto w-full max-w-2xl space-y-5 px-4 py-5">
        {/* Bandeau pédagogique Web Push */}
        <section
          aria-label={t("notifications.push.title")}
          className={`border-l-4 bg-card px-4 py-3.5 ${
            hasServerSubscription ? "border-open" : "border-ink-900"
          }`}
        >
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="min-w-0 flex-1 space-y-1">
              <p className="flex items-center gap-2 font-display text-base font-bold uppercase tracking-[0.4px] text-text">
                {hasServerSubscription ? (
                  <IconBellRinging size={18} stroke={2} className="shrink-0 text-open" aria-hidden="true" />
                ) : pushStatus === "denied" || pushStatus === "unsupported" ? (
                  <IconBellOff size={18} stroke={2} className="shrink-0 text-text-secondary" aria-hidden="true" />
                ) : (
                  <IconBell size={18} stroke={2} className="shrink-0 text-action" aria-hidden="true" />
                )}
                <span>{t("notifications.push.title")}</span>
              </p>

              {pushStatus === "unsupported" ? (
                <p className="text-xs text-text-secondary">{t("notifications.push.unsupported")}</p>
              ) : !pushConfigQuery.isLoading && !serverPushEnabled ? (
                <p className="text-xs text-text-secondary">{t("notifications.push.serverDisabled")}</p>
              ) : pushStatus === "denied" ? (
                <p className="text-xs text-text-secondary">{t("notifications.push.deniedHelp")}</p>
              ) : hasServerSubscription ? (
                <p className="text-xs text-text-secondary">
                  {t("notifications.push.activeBody", { count: activeSubscriptions.length })}
                </p>
              ) : (
                <p className="text-xs text-text-secondary">{t("notifications.push.optInBody")}</p>
              )}
            </div>

            {pushStatus !== "unsupported" && pushStatus !== "denied" && serverPushEnabled && (
              <div className="shrink-0">
                {hasServerSubscription ? (
                  <Button
                    type="button"
                    variant="secondary"
                    isLoading={isTogglingPush}
                    disabled={!isOnline}
                    onClick={() => void handleDisablePush()}
                  >
                    {t("notifications.push.disableAction")}
                  </Button>
                ) : (
                  <Button
                    type="button"
                    variant="primary"
                    isLoading={isTogglingPush}
                    disabled={!isOnline}
                    onClick={() => void handleEnablePush()}
                  >
                    {t("notifications.push.enableAction")}
                  </Button>
                )}
              </div>
            )}
          </div>

          {pushFeedback && (
            <p
              role={pushFeedback.type === "err" ? "alert" : "status"}
              className={`mt-2.5 px-3 py-2 text-xs font-bold ${
                pushFeedback.type === "ok"
                  ? "bg-open-bg text-open"
                  : "bg-danger-bg text-danger"
              }`}
            >
              {pushFeedback.text}
            </p>
          )}
        </section>

        {/* Liste des notifications */}
        {listQuery.isLoading ? (
          <div className="space-y-2.5">
            <div className="h-24 w-full bg-card animate-skeleton" />
            <div className="h-24 w-full bg-card animate-skeleton" />
            <div className="h-24 w-full bg-card animate-skeleton" />
          </div>
        ) : listQuery.error ? (
          <ErrorBanner
            title={t("errors.serverTitle")}
            message={listQuery.error instanceof Error ? listQuery.error.message : t("errors.serverBody")}
            onRetry={() => void listQuery.refetch()}
          />
        ) : notifications.length === 0 ? (
          <EmptyState
            title={
              filter === "UNREAD"
                ? t("notifications.emptyUnreadTitle")
                : t("notifications.emptyTitle")
            }
            body={
              filter === "UNREAD"
                ? t("notifications.emptyUnreadBody")
                : t("notifications.emptyBody")
            }
            actionLabel={filter !== "ALL" ? t("notifications.filters.ALL") : undefined}
            onAction={filter !== "ALL" ? () => setFilter("ALL") : undefined}
          />
        ) : (
          <div className="space-y-2.5">
            {notifications.map((item) => {
              const targetUrl = extractNotificationTargetUrl(item);
              return (
                <article
                  key={item.id}
                  className={`border-l-4 bg-card transition-colors duration-150 ${notificationAccentClass(
                    item,
                  )} ${item.is_read ? "opacity-85" : ""}`}
                >
                  <div className="px-4 py-3.5">
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-2">
                          {!item.is_read && (
                            <span
                              aria-label={t("notifications.unreadDot")}
                              className="h-2 w-2 shrink-0 rounded-full bg-action"
                            />
                          )}
                          <h2 className="font-sans text-sm font-bold text-text">{item.title}</h2>
                        </div>
                        <p className="mt-1 text-sm text-text-secondary">{item.body}</p>
                      </div>

                      <span className="shrink-0 font-mono text-[11px] tabular text-text-muted">
                        {formatShortDate(item.created_at, i18n.language)} ·{" "}
                        {formatIsoTimeInPlatformTz(item.created_at)}
                      </span>
                    </div>

                    <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-divider pt-2.5">
                      <span className="text-[11px] font-bold uppercase tracking-[0.4px] text-text-muted">
                        {t(`notifications.types.${item.notification_type}`)}
                      </span>

                      <div className="flex items-center gap-2">
                        {!item.is_read && (
                          <button
                            type="button"
                            disabled={!isOnline || markReadMutation.isPending}
                            onClick={() => void handleMarkOneRead(item)}
                            className="inline-flex min-h-9 items-center gap-1 rounded-sm bg-surface-muted px-2.5 text-xs font-bold text-text hover:bg-border disabled:opacity-50"
                          >
                            <IconCheck size={14} stroke={2.2} aria-hidden="true" />
                            <span>{t("notifications.markRead")}</span>
                          </button>
                        )}
                        {targetUrl && (
                          <button
                            type="button"
                            onClick={() => void handleOpenNotification(item)}
                            className="inline-flex min-h-9 items-center gap-1 rounded-sm bg-ink-900 px-3 text-xs font-bold text-text-inverse hover:bg-ink-700"
                          >
                            <span>{t("notifications.openDetails")}</span>
                            <IconChevronRight size={14} stroke={2.2} aria-hidden="true" />
                          </button>
                        )}
                      </div>
                    </div>
                  </div>
                </article>
              );
            })}

            {(hasPrevious || hasNext) && (
              <div className="flex items-center justify-between pt-2 text-xs text-text-secondary">
                <button
                  type="button"
                  disabled={!hasPrevious}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  className="inline-flex min-h-10 items-center rounded-sm bg-card px-3 font-bold text-text hover:bg-price-band disabled:opacity-40"
                >
                  {t("depotPortal.stocks.previousPage")}
                </button>
                <span className="font-mono tabular">
                  {t("depotPortal.stocks.pageStatus", { page, count: totalCount })}
                </span>
                <button
                  type="button"
                  disabled={!hasNext}
                  onClick={() => setPage((p) => p + 1)}
                  className="inline-flex min-h-10 items-center rounded-sm bg-card px-3 font-bold text-text hover:bg-price-band disabled:opacity-40"
                >
                  {t("depotPortal.stocks.nextPage")}
                </button>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
