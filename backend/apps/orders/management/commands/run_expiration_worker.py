"""Commande worker PostgreSQL (cron/boucle) pour expirations de commandes et outbox Web Push."""

import time

from django.core.management.base import BaseCommand

from apps.notifications.services import process_pending_push_notifications
from apps.orders.services import expire_overdue_orders


class Command(BaseCommand):
    help = "Exécute le balayage idempotent des commandes expirées et l'envoi Web Push en attente."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--once",
            action="store_true",
            help="Exécute un seul passage puis quitte (adapté cron / tests).",
        )
        parser.add_argument(
            "--interval",
            type=int,
            default=60,
            help="Intervalle en secondes entre deux balayages en mode continu (défaut : 60).",
        )

    def handle(self, *args, **options) -> None:
        once: bool = options["once"]
        interval: int = max(5, int(options["interval"]))

        while True:
            exp_stats = expire_overdue_orders()
            push_stats = process_pending_push_notifications()
            self.stdout.write(
                f"sweep done: expired={exp_stats['total_expired']} "
                f"(pending={exp_stats['expired_pending']}, "
                f"confirmed={exp_stats['expired_confirmed']}, "
                f"suspensions={exp_stats['suspensions_created']}) | "
                f"push: processed={push_stats['processed']} sent={push_stats['sent']} "
                f"skipped={push_stats['skipped']} failed={push_stats['failed']}"
            )
            if once:
                break
            time.sleep(interval)
