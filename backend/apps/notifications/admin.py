"""Administration Django des notifications et abonnements Web Push."""

from django.contrib import admin

from apps.notifications.models import Notification, PushSubscription


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = (
        "created_at",
        "recipient",
        "notification_type",
        "title",
        "is_read",
        "push_status",
        "push_attempts",
    )
    list_filter = ("notification_type", "is_read", "push_status")
    search_fields = ("recipient__email", "title", "body", "dedup_key")
    readonly_fields = (
        "id",
        "recipient",
        "notification_type",
        "title",
        "body",
        "data",
        "order",
        "dedup_key",
        "is_read",
        "read_at",
        "push_status",
        "push_attempts",
        "push_last_error",
        "push_sent_at",
        "created_at",
        "updated_at",
    )

    def has_add_permission(self, request):
        return False


@admin.register(PushSubscription)
class PushSubscriptionAdmin(admin.ModelAdmin):
    list_display = ("user", "is_active", "last_used_at", "created_at")
    list_filter = ("is_active",)
    search_fields = ("user__email", "endpoint")
    readonly_fields = ("id", "user", "endpoint", "user_agent", "last_used_at", "created_at", "updated_at")
    exclude = ("p256dh", "auth")
