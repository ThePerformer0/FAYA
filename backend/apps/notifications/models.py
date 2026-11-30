"""Modèles des notifications in-app (outbox transactionnelle) et abonnements Web Push (CDC §10)."""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from apps.core.models import TimeStampedUUIDModel


class NotificationType(models.TextChoices):
    ORDER_CREATED = "ORDER_CREATED", "Nouvelle commande reçue"
    ORDER_CONFIRMED = "ORDER_CONFIRMED", "Commande confirmée"
    ORDER_REFUSED = "ORDER_REFUSED", "Commande refusée"
    ORDER_CANCELLED = "ORDER_CANCELLED", "Commande annulée"
    ORDER_PICKED_UP = "ORDER_PICKED_UP", "Retrait confirmé"
    ORDER_EXPIRED_NO_RESPONSE = "ORDER_EXPIRED_NO_RESPONSE", "Commande expirée sans réponse"
    ORDER_EXPIRED_NO_PICKUP = "ORDER_EXPIRED_NO_PICKUP", "Commande expirée sans retrait"
    CUSTOMER_SUSPENDED = "CUSTOMER_SUSPENDED", "Compte temporairement suspendu"
    CUSTOMER_SUSPENSION_LIFTED = "CUSTOMER_SUSPENSION_LIFTED", "Suspension levée"


class PushDeliveryStatus(models.TextChoices):
    PENDING = "PENDING", "En attente"
    SENT = "SENT", "Envoyé"
    SKIPPED = "SKIPPED", "Ignoré"
    FAILED = "FAILED", "Échec"


class Notification(TimeStampedUUIDModel):
    """Notification in-app persistée dans la transaction métier avec suivi outbox Web Push."""

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="notifications",
    )
    notification_type = models.CharField(
        max_length=40,
        choices=NotificationType.choices,
        db_index=True,
    )
    title = models.CharField(max_length=160)
    body = models.TextField()
    data = models.JSONField(default=dict, blank=True)
    order = models.ForeignKey(
        "orders.Order",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="notifications",
    )
    dedup_key = models.CharField(
        max_length=120,
        null=True,
        blank=True,
        unique=True,
        help_text="Clé d'idempotence empêchant toute notification en double sur un même événement.",
    )
    is_read = models.BooleanField(default=False, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)

    push_status = models.CharField(
        max_length=20,
        choices=PushDeliveryStatus.choices,
        default=PushDeliveryStatus.PENDING,
        db_index=True,
    )
    push_attempts = models.PositiveSmallIntegerField(default=0)
    push_last_error = models.TextField(blank=True, default="")
    push_sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Notification"
        verbose_name_plural = "Notifications"
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(is_read=False) | Q(read_at__isnull=False),
                name="notifications_read_requires_read_at",
            ),
            models.CheckConstraint(
                condition=~Q(title="") & ~Q(body=""),
                name="notifications_title_body_non_empty",
            ),
        ]
        indexes = [
            models.Index(fields=["recipient", "is_read", "-created_at"]),
            models.Index(fields=["recipient", "-created_at"]),
            models.Index(fields=["push_status", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"[{self.notification_type}] {self.recipient.email} — {self.title}"

    def clean(self) -> None:
        super().clean()
        errors: dict[str, str] = {}
        if not self.title or not self.title.strip():
            errors["title"] = "Le titre est obligatoire."
        if not self.body or not self.body.strip():
            errors["body"] = "Le contenu est obligatoire."
        if self.is_read and self.read_at is None:
            errors["read_at"] = "Une notification lue doit avoir une date de lecture."
        if errors:
            raise ValidationError(errors)


class PushSubscription(TimeStampedUUIDModel):
    """Abonnement navigateur Web Push (VAPID) rattaché à un utilisateur authentifié."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="push_subscriptions",
    )
    endpoint = models.URLField(max_length=500, unique=True)
    p256dh = models.CharField(max_length=255)
    auth = models.CharField(max_length=255)
    user_agent = models.CharField(max_length=255, blank=True, default="")
    is_active = models.BooleanField(default=True, db_index=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Abonnement Web Push"
        verbose_name_plural = "Abonnements Web Push"
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(p256dh="") & ~Q(auth=""),
                name="notifications_push_keys_non_empty",
            ),
        ]
        indexes = [
            models.Index(fields=["user", "is_active"]),
        ]

    def __str__(self) -> str:
        return f"Push {self.user.email} ({'actif' if self.is_active else 'inactif'})"

    def clean(self) -> None:
        super().clean()
        errors: dict[str, str] = {}
        if not self.endpoint or not self.endpoint.startswith("https://"):
            errors["endpoint"] = "L'endpoint Web Push doit utiliser le protocole HTTPS."
        if not self.p256dh or not self.p256dh.strip():
            errors["p256dh"] = "La clé publique p256dh est obligatoire."
        if not self.auth or not self.auth.strip():
            errors["auth"] = "Le secret auth est obligatoire."
        if errors:
            raise ValidationError(errors)
