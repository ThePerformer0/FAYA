"""Serializers API des notifications in-app et abonnements Web Push."""

from urllib.parse import urlparse

from rest_framework import serializers

from apps.notifications.models import Notification, PushSubscription


class NotificationFilterQuerySerializer(serializers.Serializer):
    is_read = serializers.BooleanField(required=False)


class NotificationSerializer(serializers.ModelSerializer):
    order_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta:
        model = Notification
        fields = (
            "id",
            "notification_type",
            "title",
            "body",
            "data",
            "order_id",
            "is_read",
            "read_at",
            "created_at",
        )
        read_only_fields = fields


class UnreadNotificationCountSerializer(serializers.Serializer):
    unread_count = serializers.IntegerField(read_only=True)


class MarkAllNotificationsReadResponseSerializer(serializers.Serializer):
    marked_count = serializers.IntegerField(read_only=True)


class PushConfigSerializer(serializers.Serializer):
    enabled = serializers.BooleanField(read_only=True)
    vapid_public_key = serializers.CharField(read_only=True)


class PushSubscriptionCreateRequestSerializer(serializers.Serializer):
    endpoint = serializers.URLField(max_length=500)
    p256dh = serializers.CharField(max_length=255)
    auth = serializers.CharField(max_length=255)
    user_agent = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")

    def validate_endpoint(self, value: str) -> str:
        clean = value.strip()
        parsed = urlparse(clean)
        if parsed.scheme != "https" or not parsed.netloc:
            raise serializers.ValidationError("L'endpoint Web Push doit être une URL HTTPS valide.")
        return clean

    def validate_p256dh(self, value: str) -> str:
        clean = value.strip()
        if not clean:
            raise serializers.ValidationError("La clé publique p256dh est obligatoire.")
        return clean

    def validate_auth(self, value: str) -> str:
        clean = value.strip()
        if not clean:
            raise serializers.ValidationError("Le secret auth est obligatoire.")
        return clean


class PushSubscriptionSerializer(serializers.ModelSerializer):
    """Projection sûre d'un abonnement Web Push (n'expose jamais p256dh ni auth)."""

    class Meta:
        model = PushSubscription
        fields = (
            "id",
            "endpoint",
            "user_agent",
            "is_active",
            "last_used_at",
            "created_at",
        )
        read_only_fields = fields
