"""Routage des notifications in-app et abonnements Web Push (/api/v1/notifications/...)."""

from django.urls import path

from apps.notifications.api.views import (
    NotificationListView,
    NotificationMarkAllReadView,
    NotificationMarkReadView,
    NotificationUnreadCountView,
    PushConfigView,
    PushSubscriptionDeleteView,
    PushSubscriptionListCreateView,
)

urlpatterns = [
    path("", NotificationListView.as_view(), name="notifications-list"),
    path("unread-count/", NotificationUnreadCountView.as_view(), name="notifications-unread-count"),
    path("read-all/", NotificationMarkAllReadView.as_view(), name="notifications-read-all"),
    path(
        "<uuid:notification_id>/read/",
        NotificationMarkReadView.as_view(),
        name="notifications-mark-read",
    ),
    path("push-config/", PushConfigView.as_view(), name="notifications-push-config"),
    path(
        "push-subscriptions/",
        PushSubscriptionListCreateView.as_view(),
        name="notifications-push-subscriptions",
    ),
    path(
        "push-subscriptions/<uuid:subscription_id>/",
        PushSubscriptionDeleteView.as_view(),
        name="notifications-push-subscription-delete",
    ),
]
