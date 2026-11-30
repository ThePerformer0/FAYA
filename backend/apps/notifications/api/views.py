"""Vues API des notifications in-app et abonnements Web Push (/api/v1/notifications/...)."""

from django.conf import settings
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.generics import ListAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.api.mixins import NoStoreResponseMixin
from apps.core.api.serializers import ApiErrorSerializer
from apps.notifications import push as push_adapter
from apps.notifications import selectors, services
from apps.notifications.api.serializers import (
    MarkAllNotificationsReadResponseSerializer,
    NotificationFilterQuerySerializer,
    NotificationSerializer,
    PushConfigSerializer,
    PushSubscriptionCreateRequestSerializer,
    PushSubscriptionSerializer,
    UnreadNotificationCountSerializer,
)


class NotificationListView(NoStoreResponseMixin, ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = NotificationSerializer

    def get_queryset(self):
        query = NotificationFilterQuerySerializer(data=self.request.query_params.dict())
        query.is_valid(raise_exception=True)
        return selectors.list_user_notifications(
            user=self.request.user,
            is_read=query.validated_data.get("is_read"),
        )

    @extend_schema(
        tags=["Notifications"],
        summary="Lister les notifications in-app de l'utilisateur connecté",
        parameters=[NotificationFilterQuerySerializer],
        responses={
            200: NotificationSerializer(many=True),
            400: ApiErrorSerializer,
            401: ApiErrorSerializer,
        },
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)


class NotificationUnreadCountView(NoStoreResponseMixin, APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Notifications"],
        summary="Compter les notifications non lues de l'utilisateur connecté",
        responses={
            200: UnreadNotificationCountSerializer,
            401: ApiErrorSerializer,
        },
    )
    def get(self, request) -> Response:
        count = selectors.count_unread_notifications(user=request.user)
        return Response(
            UnreadNotificationCountSerializer({"unread_count": count}).data,
            status=status.HTTP_200_OK,
        )


class NotificationMarkReadView(NoStoreResponseMixin, APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Notifications"],
        summary="Marquer une notification comme lue (idempotent)",
        request=None,
        responses={
            200: NotificationSerializer,
            401: ApiErrorSerializer,
            404: ApiErrorSerializer,
        },
    )
    def post(self, request, notification_id) -> Response:
        notification = services.mark_notification_read(
            notification_id=notification_id,
            user=request.user,
        )
        return Response(NotificationSerializer(notification).data, status=status.HTTP_200_OK)


class NotificationMarkAllReadView(NoStoreResponseMixin, APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Notifications"],
        summary="Marquer toutes les notifications non lues comme lues",
        request=None,
        responses={
            200: MarkAllNotificationsReadResponseSerializer,
            401: ApiErrorSerializer,
        },
    )
    def post(self, request) -> Response:
        marked = services.mark_all_notifications_read(user=request.user)
        return Response(
            MarkAllNotificationsReadResponseSerializer({"marked_count": marked}).data,
            status=status.HTTP_200_OK,
        )


class PushConfigView(NoStoreResponseMixin, APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Notifications"],
        summary="Récupérer la configuration publique Web Push (clé VAPID publique)",
        responses={
            200: PushConfigSerializer,
            401: ApiErrorSerializer,
        },
    )
    def get(self, request) -> Response:
        enabled = push_adapter.is_web_push_configured()
        public_key = getattr(settings, "VAPID_PUBLIC_KEY", "").strip() if enabled else ""
        return Response(
            PushConfigSerializer(
                {"enabled": enabled, "vapid_public_key": public_key}
            ).data,
            status=status.HTTP_200_OK,
        )


class PushSubscriptionListCreateView(NoStoreResponseMixin, ListAPIView):
    permission_classes = [IsAuthenticated]
    serializer_class = PushSubscriptionSerializer

    def get_queryset(self):
        return selectors.list_user_push_subscriptions(user=self.request.user)

    @extend_schema(
        tags=["Notifications"],
        summary="Lister les abonnements Web Push actifs de l'utilisateur connecté",
        responses={
            200: PushSubscriptionSerializer(many=True),
            401: ApiErrorSerializer,
        },
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    @extend_schema(
        tags=["Notifications"],
        summary="Enregistrer ou réactiver un abonnement Web Push navigateur",
        request=PushSubscriptionCreateRequestSerializer,
        responses={
            201: PushSubscriptionSerializer,
            400: ApiErrorSerializer,
            401: ApiErrorSerializer,
        },
    )
    def post(self, request) -> Response:
        serializer = PushSubscriptionCreateRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        sub = services.register_push_subscription(
            user=request.user,
            endpoint=data["endpoint"],
            p256dh=data["p256dh"],
            auth=data["auth"],
            user_agent=data.get("user_agent") or request.headers.get("User-Agent", ""),
        )
        return Response(
            PushSubscriptionSerializer(sub).data,
            status=status.HTTP_201_CREATED,
        )


class PushSubscriptionDeleteView(NoStoreResponseMixin, APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["Notifications"],
        summary="Supprimer un abonnement Web Push de l'utilisateur connecté",
        responses={
            204: None,
            401: ApiErrorSerializer,
            404: ApiErrorSerializer,
        },
    )
    def delete(self, request, subscription_id) -> Response:
        services.delete_push_subscription(
            user=request.user,
            subscription_id=subscription_id,
        )
        return Response(status=status.HTTP_204_NO_CONTENT)
