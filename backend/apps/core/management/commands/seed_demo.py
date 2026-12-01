"""Commande idempotente pour peupler des données de démonstration locales (Douala)."""

from __future__ import annotations

from datetime import time
from decimal import Decimal

from django.conf import settings
from django.contrib.gis.geos import Point
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import User, UserRole
from apps.catalog.models import Brand, Product, ProductStatus, ProductType
from apps.depots.models import (
    Depot,
    DepotProductOffer,
    DepotStatus,
    OfferExchangeBrand,
    OfferOperation,
    OperationType,
)
from apps.inventory.models import DepotStock, StockCategory
from apps.inventory.services import restock_depot_stock

DEMO_PASSWORD = "FayaDemo2026!"


def _ensure_user(
    *,
    email: str,
    full_name: str,
    phone: str,
    role: str,
    is_staff: bool = False,
    is_superuser: bool = False,
) -> User:
    user = User.objects.filter(email=email).first()
    if user is not None:
        return user
    user = User.objects.create_user(
        email=email,
        password=DEMO_PASSWORD,
        full_name=full_name,
        phone=phone,
        role=role,
        is_staff=is_staff,
        is_superuser=is_superuser,
    )
    return user


def _ensure_stock(*, depot: Depot, product: Product, category: str, target_qty: int, actor: User) -> None:
    exists = DepotStock.objects.filter(depot=depot, product=product, category=category).exists()
    if exists or target_qty <= 0:
        return
    restock_depot_stock(
        depot=depot,
        product=product,
        category=category,
        quantity=target_qty,
        actor=actor,
        reason="Stock initial de démonstration",
    )


class Command(BaseCommand):
    help = "Peuple des données de démonstration réalistes (Douala) pour tester Faya localement."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--force",
            action="store_true",
            help="Autorise l'exécution même lorsque DEBUG=False (à éviter en production).",
        )

    @transaction.atomic
    def handle(self, *args, **options) -> None:
        if not settings.DEBUG and not options["force"]:
            raise CommandError(
                "Refus d'exécuter seed_demo avec DEBUG=False (passez --force si vraiment voulu)."
            )

        admin = _ensure_user(
            email="admin@faya.demo",
            full_name="Admin Faya",
            phone="+237690000001",
            role=UserRole.ADMIN,
            is_staff=True,
            is_superuser=True,
        )
        manager_akwa = _ensure_user(
            email="manager.akwa@faya.demo",
            full_name="Jean-Paul Mbarga",
            phone="+237690000010",
            role=UserRole.DEPOT_MANAGER,
        )
        manager_bonapriso = _ensure_user(
            email="manager.bonapriso@faya.demo",
            full_name="Amina Ndongo",
            phone="+237690000020",
            role=UserRole.DEPOT_MANAGER,
        )
        _ensure_user(
            email="client@faya.demo",
            full_name="Clarisse Eyenga",
            phone="+237690000099",
            role=UserRole.CUSTOMER,
        )

        # Marques & Produits publiés
        tradex, _ = Brand.objects.get_or_create(name="Tradex", defaults={"is_active": True})
        total, _ = Brand.objects.get_or_create(name="TotalEnergies", defaults={"is_active": True})
        sctm, _ = Brand.objects.get_or_create(name="SCTM", defaults={"is_active": True})

        p_tradex_12, _ = Product.objects.get_or_create(
            brand=tradex,
            capacity_kg=Decimal("12.50"),
            product_type=ProductType.BUTANE,
            defaults={
                "name": "Bouteille domestique Tradex 12,5 kg",
                "description": "Format familial standard pour cuisine domestique.",
                "status": ProductStatus.PUBLISHED,
            },
        )
        p_tradex_6, _ = Product.objects.get_or_create(
            brand=tradex,
            capacity_kg=Decimal("6.00"),
            product_type=ProductType.BUTANE,
            defaults={
                "name": "Bouteille compacte Tradex 6 kg",
                "description": "Format compact facile à transporter.",
                "status": ProductStatus.PUBLISHED,
            },
        )
        p_total_12, _ = Product.objects.get_or_create(
            brand=total,
            capacity_kg=Decimal("12.50"),
            product_type=ProductType.BUTANE,
            defaults={
                "name": "Bouteille domestique TotalEnergies 12,5 kg",
                "description": "Bouteille butane 12,5 kg TotalEnergies.",
                "status": ProductStatus.PUBLISHED,
            },
        )
        p_sctm_12, _ = Product.objects.get_or_create(
            brand=sctm,
            capacity_kg=Decimal("12.50"),
            product_type=ProductType.BUTANE,
            defaults={
                "name": "Bouteille domestique SCTM 12,5 kg",
                "description": "Bouteille butane 12,5 kg SCTM.",
                "status": ProductStatus.PUBLISHED,
            },
        )

        # Dépôt 1 : Akwa (Douala)
        depot_akwa, _ = Depot.objects.get_or_create(
            manager=manager_akwa,
            defaults={
                "name": "Dépôt Gaz Akwa Centre",
                "description": "Retrait rapide boulevard de la Liberté, paiement espèces ou Mobile Money.",
                "address": "Boulevard de la Liberté, face pharmacie",
                "neighborhood": "Akwa",
                "phone": "+237690000010",
                "location": Point(9.7085, 4.0511, srid=4326),
                "opening_time": time(7, 0),
                "closing_time": time(22, 0),
                "status": DepotStatus.ACTIVE,
            },
        )

        # Dépôt 2 : Bonapriso (Douala)
        depot_bonapriso, _ = Depot.objects.get_or_create(
            manager=manager_bonapriso,
            defaults={
                "name": "Station Gaz Bonapriso",
                "description": "Service continu 7j/7 rue Koloko, échange multi-marques accepté.",
                "address": "Rue Koloko, carrefour Armée de l'Air",
                "neighborhood": "Bonapriso",
                "phone": "+237690000020",
                "location": Point(9.6962, 4.0278, srid=4326),
                "opening_time": time(7, 0),
                "closing_time": time(22, 0),
                "status": DepotStatus.ACTIVE,
            },
        )

        # Offres & tarifs FCFA + stocks initiaux
        offers_spec = [
            (depot_akwa, p_tradex_12, 6500, 15000, 5000, [total, sctm], 18, 6, manager_akwa),
            (depot_akwa, p_tradex_6, 3200, 9000, 3000, [total], 12, 4, manager_akwa),
            (depot_akwa, p_total_12, 6500, 16000, 5000, [tradex, sctm], 10, 3, manager_akwa),
            (depot_bonapriso, p_total_12, 6500, 15500, 5000, [tradex, sctm], 22, 5, manager_bonapriso),
            (depot_bonapriso, p_sctm_12, 6500, 14500, 5000, [tradex, total], 14, 4, manager_bonapriso),
        ]

        for depot, product, gas_price, bottle_price, deposit, ex_brands, full_qty, new_qty, actor in offers_spec:
            offer, _ = DepotProductOffer.objects.get_or_create(
                depot=depot,
                product=product,
                defaults={"is_active": True},
            )
            OfferOperation.objects.get_or_create(
                offer=offer,
                operation_type=OperationType.REFILL,
                defaults={"gas_price": gas_price, "bottle_price": 0, "deposit_amount": 0, "is_active": True},
            )
            OfferOperation.objects.get_or_create(
                offer=offer,
                operation_type=OperationType.EXCHANGE,
                defaults={"gas_price": gas_price, "bottle_price": 0, "deposit_amount": 0, "is_active": True},
            )
            OfferOperation.objects.get_or_create(
                offer=offer,
                operation_type=OperationType.FIRST_ACQUISITION,
                defaults={
                    "gas_price": gas_price,
                    "bottle_price": bottle_price,
                    "deposit_amount": deposit,
                    "is_active": True,
                },
            )
            for brand in ex_brands:
                OfferExchangeBrand.objects.get_or_create(offer=offer, accepted_brand=brand)

            _ensure_stock(depot=depot, product=product, category=StockCategory.FULL, target_qty=full_qty, actor=actor)
            _ensure_stock(depot=depot, product=product, category=StockCategory.NEW, target_qty=new_qty, actor=actor)

        self.stdout.write(
            self.style.SUCCESS(
                "Données de démonstration Faya prêtes (Douala) :\n"
                f"  - Client      : client@faya.demo / {DEMO_PASSWORD}\n"
                f"  - Responsable : manager.akwa@faya.demo / {DEMO_PASSWORD}\n"
                f"  - Responsable : manager.bonapriso@faya.demo / {DEMO_PASSWORD}\n"
                f"  - Admin       : {admin.email} / {DEMO_PASSWORD}"
            )
        )
