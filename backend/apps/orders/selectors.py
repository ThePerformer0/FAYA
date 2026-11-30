"""Requêtes de lecture des commandes strictement scopées (client vs responsable) sans N+1."""

from datetime import datetime, timedelta
from uuid import UUID

from django.db.models import Count, Prefetch, Q, QuerySet, Sum
from django.utils import timezone

from apps.accounts.models import User
from apps.core.exceptions import NotFoundDomainError
from apps.depots.models import Depot
from apps.orders.models import Order, OrderItem, OrderStatus, OrderStatusHistory


def _hydrated_orders_qs() -> QuerySet[Order]:
    items_qs = OrderItem.objects.select_related(
        "product",
        "product__brand",
        "exchange_brand",
    ).order_by("created_at", "id")
    history_qs = OrderStatusHistory.objects.select_related("actor").order_by(
        "sequence", "created_at", "id"
    )
    return Order.objects.select_related(
        "customer",
        "depot",
        "payment_record",
        "payment_record__recorded_by",
    ).prefetch_related(
        Prefetch("items", queryset=items_qs),
        Prefetch("status_history", queryset=history_qs),
    )


def list_customer_orders(
    *,
    customer: User,
    status: str | None = None,
) -> QuerySet[Order]:
    """Retourne les commandes appartenant strictement au client connecté."""
    qs = _hydrated_orders_qs().filter(customer=customer).order_by("-created_at", "-id")
    if status is not None:
        qs = qs.filter(status=status)
    return qs


def get_customer_order(*, customer: User, order_id: UUID) -> Order:
    """Retourne le détail d'une commande appartenant au client, sinon 404."""
    order = _hydrated_orders_qs().filter(pk=order_id, customer=customer).first()
    if order is None:
        raise NotFoundDomainError("Commande introuvable.", code="NOT_FOUND")
    return order


def list_depot_orders(
    *,
    depot: Depot,
    status: str | None = None,
) -> QuerySet[Order]:
    """Retourne les commandes appartenant strictement au dépôt du responsable connecté."""
    qs = _hydrated_orders_qs().filter(depot=depot).order_by("-created_at", "-id")
    if status is not None:
        qs = qs.filter(status=status)
    return qs


def get_depot_order(*, depot: Depot, order_id: UUID) -> Order:
    """Retourne le détail d'une commande appartenant au dépôt, sinon 404."""
    order = _hydrated_orders_qs().filter(pk=order_id, depot=depot).first()
    if order is None:
        raise NotFoundDomainError("Commande introuvable.", code="NOT_FOUND")
    return order


def get_depot_order_metrics(
    *,
    depot: Depot,
    window_days: int = 30,
    now: datetime | None = None,
) -> dict:
    """Calcule les indicateurs simples du responsable en une seule requête SQL agrégée."""
    reference_now = now or timezone.now()
    since = reference_now - timedelta(days=window_days)

    agg = Order.objects.filter(depot=depot, created_at__gte=since).aggregate(
        total_orders=Count("id"),
        pending_orders=Count("id", filter=Q(status=OrderStatus.PENDING)),
        confirmed_orders=Count("id", filter=Q(status=OrderStatus.CONFIRMED)),
        picked_up_orders=Count("id", filter=Q(status=OrderStatus.PICKED_UP)),
        refused_orders=Count("id", filter=Q(status=OrderStatus.REFUSED)),
        cancelled_orders=Count("id", filter=Q(status=OrderStatus.CANCELLED)),
        expired_no_response_orders=Count(
            "id",
            filter=Q(status=OrderStatus.EXPIRED, counted_as_no_show=False),
        ),
        expired_no_pickup_orders=Count(
            "id",
            filter=Q(status=OrderStatus.EXPIRED, counted_as_no_show=True),
        ),
        completed_revenue_fcfa=Sum("total_amount", filter=Q(status=OrderStatus.PICKED_UP)),
    )

    total = agg["total_orders"] or 0
    expired_no_response = agg["expired_no_response_orders"] or 0
    expiration_rate = round((expired_no_response / total) * 100, 1) if total > 0 else 0.0

    return {
        "window_days": window_days,
        "total_orders": total,
        "pending_orders": agg["pending_orders"] or 0,
        "confirmed_orders": agg["confirmed_orders"] or 0,
        "picked_up_orders": agg["picked_up_orders"] or 0,
        "refused_orders": agg["refused_orders"] or 0,
        "cancelled_orders": agg["cancelled_orders"] or 0,
        "expired_no_response_orders": expired_no_response,
        "expired_no_pickup_orders": agg["expired_no_pickup_orders"] or 0,
        "expiration_rate_percent": expiration_rate,
        "completed_revenue_fcfa": agg["completed_revenue_fcfa"] or 0,
    }
