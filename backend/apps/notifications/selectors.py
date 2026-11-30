"""Requêtes de lecture des notifications et abonnements Web Push scopées par utilisateur."""

from uuid import UUID

from django.db.models import QuerySet

from apps.accounts.models import User
from apps.core.exceptions import NotFoundDomainError
from apps.notifications.models import Notification, PushSubscription


def list_user_notifications(
    *,
    user: User,
    is_read: bool | None = None,
) -> QuerySet[Notification]:
    """Liste les notifications appartenant exclusivement à l'utilisateur connecté."""
    qs = Notification.objects.filter(recipient=user).order_by("-created_at", "-id")
    if is_read is not None:
        qs = qs.filter(is_read=is_read)
    return qs


def count_unread_notifications(*, user: User) -> int:
    return Notification.objects.filter(recipient=user, is_read=False).count()


def get_user_notification(*, user: User, notification_id: UUID) -> Notification:
    notification = Notification.objects.filter(pk=notification_id, recipient=user).first()
    if notification is None:
        raise NotFoundDomainError("Notification introuvable.", code="NOT_FOUND")
    return notification


def list_user_push_subscriptions(*, user: User) -> QuerySet[PushSubscription]:
    return PushSubscription.objects.filter(user=user, is_active=True).order_by("-created_at", "-id")
