"""Adaptateur Web Push (VAPID) isolé et résilient — jamais bloquant pour les transactions métier."""

import json
import logging
from typing import Any

from django.conf import settings

from apps.notifications.models import PushSubscription

logger = logging.getLogger(__name__)


class PushDeliveryError(Exception):
    """Erreur d'envoi Web Push transportée jusqu'au journal d'outbox."""

    def __init__(self, message: str, *, gone: bool = False) -> None:
        super().__init__(message)
        self.gone = gone


def is_web_push_configured() -> bool:
    return bool(
        getattr(settings, "VAPID_PUBLIC_KEY", "")
        and getattr(settings, "VAPID_PRIVATE_KEY", "")
        and getattr(settings, "VAPID_SUBJECT", "")
    )


def send_web_push_message(*, subscription: PushSubscription, payload: dict[str, Any]) -> None:
    """Envoie un message Web Push vers un abonnement navigateur via pywebpush."""
    if not is_web_push_configured():
        raise PushDeliveryError("VAPID non configuré.")

    try:
        from pywebpush import WebPushException, webpush  # type: ignore[import-untyped]
    except ImportError as exc:
        raise PushDeliveryError("Dépendance pywebpush non installée.") from exc

    subscription_info = {
        "endpoint": subscription.endpoint,
        "keys": {
            "p256dh": subscription.p256dh,
            "auth": subscription.auth,
        },
    }
    try:
        webpush(
            subscription_info=subscription_info,
            data=json.dumps(payload, ensure_ascii=False),
            vapid_private_key=settings.VAPID_PRIVATE_KEY,
            vapid_claims={"sub": settings.VAPID_SUBJECT},
            timeout=5,
        )
    except WebPushException as exc:
        status_code = getattr(getattr(exc, "response", None), "status_code", None)
        gone = status_code in {404, 410}
        raise PushDeliveryError(str(exc), gone=gone) from exc
    except Exception as exc:  # noqa: BLE001 - résilience réseau totale
        raise PushDeliveryError(str(exc)) from exc
