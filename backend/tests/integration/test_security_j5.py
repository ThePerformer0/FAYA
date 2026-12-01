"""Tests boîte noire — Sécurité, durcissement prod, logs JSON & sauvegarde DB (Jalon 5)."""
from __future__ import annotations

import ast
import importlib
import importlib.util
import inspect
import json
import logging
import os
import subprocess
import sys
import time
from datetime import time as dtime
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from rest_framework.test import APIClient

from apps.core.logging import JsonLogFormatter
from tests.factories_catalog import make_brand, make_product
from tests.factories_depots import make_depot, make_offer
from tests.helpers import assert_unified_error, create_user

pytestmark = pytest.mark.django_db


def _import_attr(name, *modules):
    for module_path in modules:
        try:
            module = importlib.import_module(module_path)
        except ImportError:
            continue
        if hasattr(module, name):
            return getattr(module, name)
    raise ImportError(f"{name} introuvable dans {modules}")


UserRole = _import_attr(
    "UserRole", "apps.accounts.models", "apps.users.models", "apps.core.models", "apps.accounts.constants"
)
OrderCreateRateThrottle = _import_attr(
    "OrderCreateRateThrottle",
    "apps.orders.api.throttling",
    "apps.orders.throttling",
    "apps.orders.throttles",
    "apps.core.throttling",
    "apps.core.throttles",
)

ORDERS_URL = "/api/v1/orders/"
BACKUP_MODULE = "apps.core.management.commands.backup_database"
DB_SENTINEL_PASSWORD = "S3cr3t-Pa55-XYZ-9f2a"


# =========================================================================== #
# 1. En-têtes HTTP de sécurité (SecurityHeadersMiddleware)
# =========================================================================== #
@pytest.mark.parametrize(
    "url",
    [
        "/api/v1/health/",
        "/api/v1/geo/geocode/?q=Akwa",
        "/api/v1/depots/",
        "/api/v1/inexistant/",
    ],
    ids=["health", "geocode", "depots", "404"],
)
def test_security_headers_present_on_all_responses(monkeypatch, url):
    from apps.depots import geocoding

    monkeypatch.setattr(
        geocoding,
        "fetch_geocode_from_provider",
        lambda *a, **k: [
            {"label": "Akwa, Douala", "city": "Douala", "country": "Cameroun", "latitude": 4.05, "longitude": 9.7}
        ],
    )

    resp = APIClient().get(url)

    assert resp["X-Content-Type-Options"] == "nosniff"
    assert resp["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert "geolocation=(self)" in resp["Permissions-Policy"]
    assert "camera=()" in resp["Permissions-Policy"]
    csp = resp["Content-Security-Policy"]
    assert "default-src 'none'" in csp
    assert "frame-ancestors 'none'" in csp


def test_404_keeps_security_headers_and_status():
    resp = APIClient().get("/api/v1/inexistant/")

    assert resp.status_code == 404
    assert resp["X-Content-Type-Options"] == "nosniff"


# =========================================================================== #
# 2. Throttling création de commande (OrderCreateRateThrottle)
# =========================================================================== #
def _order_setup():
    depot = make_depot(opening_time=dtime(0, 0), closing_time=dtime(23, 59))
    product = make_product(brand=make_brand())
    make_offer(depot=depot, product=product)
    return depot, product


def _order_payload(depot, product):
    return {
        "depot_id": str(depot.pk),
        "product_id": str(product.pk),
        "operation_type": "REFILL",
        "quantity": 1,
    }


@pytest.fixture
def low_order_rate(monkeypatch):
    """Abaisse le quota à 2/minute (classe + dict de taux DRF partagé)."""
    monkeypatch.setattr(OrderCreateRateThrottle, "rate", "2/minute", raising=False)
    monkeypatch.setitem(OrderCreateRateThrottle.THROTTLE_RATES, "order_create", "2/minute")


def _client_for(user):
    c = APIClient()
    c.force_authenticate(user=user)
    return c


def test_order_creation_is_throttled_per_user(low_order_rate):
    depot, product = _order_setup()
    payload = _order_payload(depot, product)
    client = _client_for(create_user(role=UserRole.CUSTOMER))

    first = client.post(ORDERS_URL, payload, format="json")
    second = client.post(ORDERS_URL, payload, format="json")
    third = client.post(ORDERS_URL, payload, format="json")

    assert first.status_code != 429
    assert second.status_code != 429
    assert_unified_error(third, status=429, code="RATE_LIMITED")


def test_order_throttle_does_not_affect_other_users(low_order_rate):
    depot, product = _order_setup()
    payload = _order_payload(depot, product)
    heavy = _client_for(create_user(role=UserRole.CUSTOMER))
    other = _client_for(create_user(role=UserRole.CUSTOMER))

    for _ in range(3):
        heavy.post(ORDERS_URL, payload, format="json")

    resp = other.post(ORDERS_URL, payload, format="json")

    assert resp.status_code != 429


def test_get_orders_is_not_blocked_by_order_create_throttle(low_order_rate):
    depot, product = _order_setup()
    payload = _order_payload(depot, product)
    client = _client_for(create_user(role=UserRole.CUSTOMER))

    for _ in range(2):
        client.post(ORDERS_URL, payload, format="json")
    assert client.post(ORDERS_URL, payload, format="json").status_code == 429

    resp = client.get(ORDERS_URL)

    assert resp.status_code == 200


# =========================================================================== #
# 3. Paramètres de production (lecture statique via AST, sans import)
# =========================================================================== #
_UNRESOLVED = object()


def _prod_source_and_values():
    spec = importlib.util.find_spec("config.settings.prod")
    assert spec is not None and spec.origin, "config.settings.prod introuvable"
    source = Path(spec.origin).read_text(encoding="utf-8")
    tree = ast.parse(source)
    values = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
            for t in node.targets:
                if (
                    isinstance(t, ast.Subscript)
                    and isinstance(t.slice, ast.Constant)
                    and isinstance(t.slice.value, str)
                ):
                    names.append(t.slice.value)
            value_node = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            names = [node.target.id]
            value_node = node.value
        else:
            continue
        try:
            literal = ast.literal_eval(value_node)
        except (ValueError, SyntaxError):
            literal = _UNRESOLVED
        for name in names:
            values[name] = literal
    return source, values


@pytest.mark.parametrize(
    "name, expected",
    [
        ("DEBUG", False),
        ("AUTH_REFRESH_COOKIE_SECURE", True),
        ("SECURE_SSL_REDIRECT", True),
        ("SECURE_HSTS_SECONDS", 31536000),
        ("SECURE_HSTS_INCLUDE_SUBDOMAINS", True),
        ("SECURE_HSTS_PRELOAD", True),
        ("X_FRAME_OPTIONS", "DENY"),
        ("NUM_PROXIES", 1),
    ],
)
def test_prod_settings_hardening_values(name, expected):
    _, values = _prod_source_and_values()

    assert name in values, f"{name} non défini dans config.settings.prod"
    assert values[name] is not _UNRESOLVED, f"{name} doit être une valeur littérale statique"
    assert values[name] == expected
    assert type(values[name]) is type(expected)


def test_prod_logging_uses_json_formatter():
    source, values = _prod_source_and_values()

    assert "LOGGING" in values or "LOGGING" in source
    assert "apps.core.logging.JsonLogFormatter" in source


# =========================================================================== #
# 4. Formateur de logs JSON
# =========================================================================== #
def _record(**overrides):
    params = dict(
        name="faya.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=42,
        msg="hello %s",
        args=("world",),
        exc_info=None,
    )
    params.update(overrides)
    return logging.LogRecord(**params)


def test_json_formatter_outputs_valid_json_with_core_keys():
    output = JsonLogFormatter().format(_record())

    data = json.loads(output)
    assert {"timestamp", "level", "logger", "message"} <= set(data)
    assert data["level"] == "INFO"
    assert data["logger"] == "faya.test"
    assert data["message"] == "hello world"
    assert "\n" not in output


def test_json_formatter_includes_exception_key():
    try:
        raise ValueError("boom")
    except ValueError:
        record = _record(level=logging.ERROR, msg="failed", args=(), exc_info=sys.exc_info())

    data = json.loads(JsonLogFormatter().format(record))

    assert "exception" in data
    assert "ValueError" in data["exception"]
    assert "boom" in data["exception"]


# =========================================================================== #
# 5. Commande backup_database
# =========================================================================== #
@pytest.fixture
def db_password(settings, monkeypatch):
    monkeypatch.setitem(settings.DATABASES["default"], "PASSWORD", DB_SENTINEL_PASSWORD)
    return DB_SENTINEL_PASSWORD


@pytest.fixture
def fake_pg_tools(monkeypatch):
    """Mocke ``shutil.which`` et ``subprocess.run`` ; enregistre l'appel."""
    captured = {"calls": []}

    def fake_which(*args, **kwargs):
        return "/usr/bin/pg_dump"

    def fake_run(cmd, *args, **kwargs):
        captured["calls"].append({"cmd": cmd, "kwargs": kwargs})
        tokens = [str(t) for t in cmd] if not isinstance(cmd, str) else cmd.split()
        for i, token in enumerate(tokens):
            target = None
            if token.startswith("--file="):
                target = token.split("=", 1)[1]
            elif token in ("-f", "--file") and i + 1 < len(tokens):
                target = tokens[i + 1]
            if target:
                Path(target).parent.mkdir(parents=True, exist_ok=True)
                Path(target).write_bytes(b"PGDMP-fake")
        return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr("shutil.which", fake_which)
    monkeypatch.setattr("subprocess.run", fake_run)
    return captured


def _cmd_text(cmd):
    return cmd if isinstance(cmd, str) else " ".join(str(t) for t in cmd)


def test_backup_dry_run_succeeds_and_never_exposes_password(db_password, fake_pg_tools):
    out, err = StringIO(), StringIO()

    call_command("backup_database", "--dry-run", stdout=out, stderr=err)

    assert "dry-run:" in out.getvalue()
    assert db_password not in out.getvalue()
    assert db_password not in err.getvalue()
    assert fake_pg_tools["calls"] == [], "--dry-run ne doit exécuter aucun sous-processus"


def test_backup_dry_run_with_output_dir_does_not_leak_password(db_password, fake_pg_tools, tmp_path):
    out = StringIO()

    call_command("backup_database", "--dry-run", output_dir=str(tmp_path), stdout=out)

    assert "dry-run:" in out.getvalue()
    assert db_password not in out.getvalue()


def test_build_pg_dump_command_never_contains_password(db_password, tmp_path):
    module = importlib.import_module(BACKUP_MODULE)
    func = module.build_pg_dump_command
    db = dict(__import__("django.conf", fromlist=["settings"]).settings.DATABASES["default"])
    output_file = str(tmp_path / "faya_test.dump")

    kwargs = {}
    for name, param in inspect.signature(func).parameters.items():
        if param.default is not inspect.Parameter.empty:
            continue
        lname = name.lower()
        if "pass" in lname:
            kwargs[name] = db_password
        elif "host" in lname:
            kwargs[name] = db.get("HOST") or "localhost"
        elif "port" in lname:
            kwargs[name] = db.get("PORT") or "5432"
        elif "user" in lname:
            kwargs[name] = db.get("USER") or "faya"
        elif "name" in lname:
            kwargs[name] = db.get("NAME") or "faya"
        elif any(k in lname for k in ("setting", "database", "db", "conn", "config")):
            kwargs[name] = db
        elif any(k in lname for k in ("output", "file", "path", "dest", "target")):
            kwargs[name] = output_file
        else:
            pytest.fail(f"Paramètre inconnu de build_pg_dump_command : {name}")

    cmd = func(**kwargs)

    assert db_password not in _cmd_text(cmd)


def test_backup_passes_password_via_env_and_purges_old_backups(db_password, fake_pg_tools, tmp_path):
    now = time.time()
    day = 86400

    def make_file(name, age_days):
        path = tmp_path / name
        path.write_bytes(b"x")
        os.utime(path, (now - age_days * day, now - age_days * day))
        return path

    old_backup = make_file("faya_20200101_000000.dump", 30)
    just_old = make_file("faya_20200102_000000.dump", 8)
    recent_backup = make_file("faya_20991231_000000.dump", 1)
    notes = make_file("notes.txt", 60)
    foreign_dump = make_file("other_20200101.dump", 60)

    call_command("backup_database", output_dir=str(tmp_path), retention_days=7)

    assert len(fake_pg_tools["calls"]) == 1
    call = fake_pg_tools["calls"][0]
    env = call["kwargs"].get("env")
    assert env is not None, "PGPASSWORD doit être transmis via env="
    assert env.get("PGPASSWORD") == db_password
    assert db_password not in _cmd_text(call["cmd"])

    assert not old_backup.exists()
    assert not just_old.exists()
    assert recent_backup.exists()
    assert notes.exists()
    assert foreign_dump.exists()


def test_backup_negative_retention_raises_command_error(db_password, fake_pg_tools, tmp_path):
    with pytest.raises(CommandError):
        call_command("backup_database", "--retention-days=-1", output_dir=str(tmp_path))

    assert fake_pg_tools["calls"] == []
