"""Commande de sauvegarde PostgreSQL (pg_dump format custom + rotation des anciennes archives)."""

from __future__ import annotations

import os
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError


def build_pg_dump_command(
    *, db_config: dict, output_path: Path, pg_dump_bin: str = "pg_dump"
) -> list[str]:
    cmd = [
        pg_dump_bin,
        "--format=custom",
        "--no-owner",
        "--no-privileges",
        "--file",
        str(output_path),
    ]
    if db_config.get("HOST"):
        cmd.extend(["--host", str(db_config["HOST"])])
    if db_config.get("PORT"):
        cmd.extend(["--port", str(db_config["PORT"])])
    if db_config.get("USER"):
        cmd.extend(["--username", str(db_config["USER"])])
    cmd.append(str(db_config["NAME"]))
    return cmd


def prune_old_backups(*, output_dir: Path, retention_days: int, now: datetime | None = None) -> int:
    """Supprime les fichiers faya_*.dump plus anciens que retention_days."""
    if retention_days <= 0:
        return 0
    cutoff = (now or datetime.now(tz=UTC)) - timedelta(days=retention_days)
    cutoff_ts = cutoff.timestamp()
    removed = 0
    for dump_file in output_dir.glob("faya_*.dump"):
        if dump_file.is_file() and dump_file.stat().st_mtime < cutoff_ts:
            dump_file.unlink()
            removed += 1
    return removed


class Command(BaseCommand):
    help = "Exécute une sauvegarde logique PostgreSQL (pg_dump) et applique la rétention."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--output-dir",
            type=str,
            default=str(settings.BASE_DIR / "backups"),
            help="Répertoire cible des fichiers .dump.",
        )
        parser.add_argument(
            "--retention-days",
            type=int,
            default=7,
            help="Nombre de jours de conservation des sauvegardes (0 pour désactiver la purge).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Valide la configuration et affiche le plan sans exécuter pg_dump.",
        )

    def handle(self, *args, **options) -> None:
        db = settings.DATABASES.get("default")
        if not db or not db.get("NAME"):
            raise CommandError("Configuration DATABASES['default'] introuvable.")

        output_dir = Path(options["output_dir"]).resolve()
        retention_days = int(options["retention_days"])
        if retention_days < 0:
            raise CommandError("--retention-days doit être supérieur ou égal à 0.")

        timestamp = datetime.now(tz=UTC).strftime("%Y%m%dT%H%M%SZ")
        output_path = output_dir / f"faya_{db['NAME']}_{timestamp}.dump"
        pg_dump_bin = shutil.which("pg_dump") or "pg_dump"
        cmd = build_pg_dump_command(db_config=db, output_path=output_path, pg_dump_bin=pg_dump_bin)

        if options["dry_run"]:
            self.stdout.write(f"dry-run: would run {' '.join(cmd)} (retention={retention_days}d)")
            return

        if shutil.which(pg_dump_bin) is None:
            raise CommandError("Binaire 'pg_dump' introuvable dans le PATH.")

        output_dir.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        if db.get("PASSWORD"):
            env["PGPASSWORD"] = str(db["PASSWORD"])

        try:
            subprocess.run(cmd, env=env, check=True, capture_output=True, text=True)
        except subprocess.CalledProcessError as exc:
            stderr = (exc.stderr or "").strip()
            raise CommandError(f"Échec de pg_dump (code {exc.returncode}) : {stderr}") from exc

        removed = prune_old_backups(output_dir=output_dir, retention_days=retention_days)
        self.stdout.write(
            self.style.SUCCESS(f"backup created: {output_path} (pruned={removed})")
        )
