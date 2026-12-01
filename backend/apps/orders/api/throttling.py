"""Limitation de débit sur la création de commandes client."""

from rest_framework.throttling import UserRateThrottle


class OrderCreateRateThrottle(UserRateThrottle):
    scope = "order_create"
