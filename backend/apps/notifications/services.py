"""Services de création idempotente de notifications, marquage lu et livraison Web Push outbox."""

import logging
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.core.exceptions import NotFoundDomainError, ValidationDomainError
from apps.notifications import push as push_adapter
from apps.notifications.models import (
    Notification,
    NotificationType,
    PushDeliveryStatus,
    PushSubscription,
)

logger = logging.getLogger(__name__)

VALID_NOTIFICATION_TYPES = frozenset(NotificationType.values)
MAX_PUSH_ATTEMPTS = 3


def create_notification(
    *,
    recipient: User,
    notification_type: str,
    title: str,
    body: str,
    data: dict[str, Any] | None = None,
    order=None,
    dedup_key: str | None = None,
    dispatch_push: bool = True,
) -> tuple[Notification, bool]:
    """Persiste une notification in-app (idempotente via dedup_key) et planifie l'envoi Web Push."""
    if notification_type not in VALID_NOTIFICATION_TYPES:
        raise ValidationDomainError(
            "Type de notification invalide.",
            details={"notification_type": ["Type non reconnu."]},
        )

    clean_title = (title or "").strip()
    clean_body = (body or "").strip()
    if not clean_title or not clean_body:
        raise ValidationDomainError(
            "Le titre et le contenu de la notification sont obligatoires.",
            details={"title": ["Titre et contenu requis."]},
        )

    clean_dedup = dedup_key.strip() if dedup_key else None
    if clean_dedup:
        existing = Notification.objects.filter(dedup_key=clean_dedup).first()
        if existing is not None:
            return existing, False

    try:
        with transaction.atomic():
            notification = Notification.objects.create(
                recipient=recipient,
                notification_type=notification_type,
                title=clean_title,
                body=clean_body,
                data=data or {},
                order=order,
                dedup_key=clean_dedup,
                push_status=(
                    PushDeliveryStatus.PENDING if dispatch_push else PushDeliveryStatus.SKIPPED
                ),
            )
    except IntegrityError:
        if clean_dedup:
            existing = Notification.objects.get(dedup_key=clean_dedup)
            return existing, False
        raise

    if dispatch_push:
        notif_id = notification.pk
        transaction.on_commit(lambda: _safe_deliver_push_by_id(notif_id))

    return notification, True


def _safe_deliver_push_by_id(notification_id: UUID) -> None:
    """Enveloppe silencieuse post-commit : une erreur push ne casse jamais une transaction métier."""
    try:
        notification = Notification.objects.filter(pk=notification_id).first()
        if notification is not None:
            deliver_notification_push(notification=notification)
    except Exception:  # noqa: BLE001
        logger.exception("Erreur inattendue lors de l'envoi Web Push pour %s", notification_id)


def deliver_notification_push(*, notification: Notification) -> Notification:
    """Tente la livraison Web Push d'une notification de l'outbox (idempotente, lock skip_locked)."""
    with transaction.atomic():
        locked = (
            Notification.objects.select_for_update(skip_locked=True)
            .filter(pk=notification.pk)
            .first()
        )
        if locked is None:
            return notification
        if locked.push_status in {PushDeliveryStatus.SENT, PushDeliveryStatus.SKIPPED}:
            return locked

        subscriptions = list(
            PushSubscription.objects.filter(user_id=locked.recipient_id, is_active=True)
        )
        if not subscriptions or not push_adapter.is_web_push_configured():
            locked.push_status = PushDeliveryStatus.SKIPPED
            locked.save(update_fields=["push_status", "updated_at"])
            return locked

        payload = {
            "id": str(locked.pk),
            "type": locked.notification_type,
            "title": locked.title,
            "body": locked.body,
            "data": locked.data,
        }

        now = timezone.now()
        sent_any = False
        errors: list[str] = []

        for sub in subscriptions:
            try:
                push_adapter.send_web_push_message(subscription=sub, payload=payload)
                sent_any = True
                sub.last_used_at = now
                sub.save(update_fields=["last_used_at", "updated_at"])
            except push_adapter.PushDeliveryError as exc:
                errors.append(str(exc))
                if exc.gone:
                    sub.is_active = False
                    sub.save(update_fields=["is_active", "updated_at"])
            except Exception as exc:  # noqa: BLE001
                errors.append(str(exc))

        locked.push_attempts += 1
        if sent_any:
            locked.push_status = PushDeliveryStatus.SENT
            locked.push_sent_at = now
            locked.push_last_error = ""
        else:
            locked.push_status = PushDeliveryStatus.FAILED
            locked.push_last_error = "; ".join(errors)[:500]
        locked.save(
            update_fields=[
                "push_status",
                "push_attempts",
                "push_sent_at",
                "push_last_error",
                "updated_at",
            ]
        )
        return locked


def process_pending_push_notifications(*, batch_size: int = 50) -> dict[str, int]:
    """Traite un lot de notifications PENDING/FAILED réessayables (worker outbox)."""
    candidates = list(
        Notification.objects.filter(
            push_status__in=[PushDeliveryStatus.PENDING, PushDeliveryStatus.FAILED],
            push_attempts__lt=MAX_PUSH_ATTEMPTS,
        )
        .order_by("created_at", "id")[:batch_size]
    )
    stats = {"processed": 0, "sent": 0, "skipped": 0, "failed": 0}
    for notif in candidates:
        updated = deliver_notification_push(notification=notif)
        stats["processed"] += 1
        if updated.push_status == PushDeliveryStatus.SENT:
            stats["sent"] += 1
        elif updated.push_status == PushDeliveryStatus.SKIPPED:
            stats["skipped"] += 1
        elif updated.push_status == PushDeliveryStatus.FAILED:
            stats["failed"] += 1
    return stats


@transaction.atomic
def mark_notification_read(*, notification_id: UUID, user: User) -> Notification:
    """Marque une notification de l'utilisateur comme lue (idempotent, 404 si étrangère)."""
    locked = (
        Notification.objects.select_for_update()
        .filter(pk=notification_id, recipient=user)
        .first()
    )
    if locked is None:
        raise NotFoundDomainError("Notification introuvable.", code="NOT_FOUND")
    if not locked.is_read:
        locked.is_read = True
        locked.read_at = timezone.now()
        locked.save(update_fields=["is_read", "read_at", "updated_at"])
    return locked


@transaction.atomic
def mark_all_notifications_read(*, user: User) -> int:
    """Marque toutes les notifications non lues de l'utilisateur comme lues."""
    now = timezone.now()
    return Notification.objects.filter(recipient=user, is_read=False).update(
        is_read=True,
        read_at=now,
        updated_at=now,
    )


@transaction.atomic
def register_push_subscription(
    *,
    user: User,
    endpoint: str,
    p256dh: str,
    auth: str,
    user_agent: str = "",
) -> PushSubscription:
    """Enregistre ou réactive un abonnement Web Push HTTPS pour l'utilisateur connecté."""
    clean_endpoint = (endpoint or "").strip()
    parsed = urlparse(clean_endpoint)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValidationDomainError(
            "L'endpoint Web Push doit être une URL HTTPS valide.",
            details={"endpoint": ["URL HTTPS requise."]},
        )

    clean_p256dh = (p256dh or "").strip()
    clean_auth = (auth or "").strip()
    if not clean_p256dh or not clean_auth:
        raise ValidationDomainError(
            "Les clés cryptographiques Web Push sont obligatoires.",
            details={"keys": ["p256dh et auth sont obligatoires."]},
        )

    subscription, _ = PushSubscription.objects.update_or_create(
        endpoint=clean_endpoint,
        defaults={
            "user": user,
            "p256dh": clean_p256dh,
            "auth": clean_auth,
            "user_agent": (user_agent or "").strip()[:255],
            "is_active": True,
        },
    )
    return subscription


@transaction.atomic
def delete_push_subscription(*, user: User, subscription_id: UUID) -> None:
    """Supprime un abonnement Web Push appartenant strictement à l'utilisateur (404 sinon)."""
    sub = PushSubscription.objects.filter(pk=subscription_id, user=user).first()
    if sub is None:
        raise NotFoundDomainError("Abonnement Web Push introuvable.", code="NOT_FOUND")
    sub.delete()
