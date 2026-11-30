"""Jalon 4 — Expirations automatiques, worker, concurrence et suspension anti-abus (CDC §7.9)."""
"""Prélude commun Jalon 4 (couche d'adaptation vers les helpers/factories existants).

Les fonctions de ``tests.factories`` / ``tests.helpers`` et les services métier sont appelés
via ``_call`` qui ne transmet que les arguments réellement présents dans leur signature :
si une signature diffère légèrement, seul ce prélude est à ajuster.
"""
import importlib
import inspect
import uuid
from datetime import timedelta

import pytest
from django.apps import apps as django_apps
from django.utils import timezone
from rest_framework.test import APIClient

_HELPER_MODULES = (
    "tests.factories", "tests.factories_catalog", "tests.factories_depots",
    "tests.factories_inventory", "tests.factories_orders",
    "tests.concurrency_helpers", "tests.time_helpers",
    "tests.helpers", "tests.api_helpers", "tests.conftest",
    "backend.tests.factories", "backend.tests.helpers",
    "backend.tests.api_helpers", "backend.tests.conftest",
)


def _helper(name):
    for mod in _HELPER_MODULES:
        try:
            module = importlib.import_module(mod)
        except ImportError:
            continue
        if hasattr(module, name):
            return getattr(module, name)
    raise ImportError(f"helper {name!r} introuvable dans tests/*")


def _scan(sub, name):
    for cfg in django_apps.get_app_configs():
        try:
            module = importlib.import_module(f"{cfg.name}.{sub}")
        except ImportError:
            continue
        if hasattr(module, name):
            return getattr(module, name)
    raise ImportError(f"{name!r} introuvable dans apps.*.{sub}")


def _sym(name):
    for sub in ("models", "enums", "constants", "exceptions"):
        try:
            return _scan(sub, name)
        except ImportError:
            continue
    raise ImportError(name)


def _svc(name):
    return _scan("services", name)


def _model(name):
    for model in django_apps.get_models():
        if model.__name__ == name:
            return model
    raise LookupError(name)


def _call(fn, kwargs=None, **aliases):
    """Appelle ``fn`` en ne passant que les paramètres existants (alias inclus)."""
    params = inspect.signature(fn).parameters
    has_var = any(p.kind is p.VAR_KEYWORD for p in params.values())
    out = {k: v for k, v in (kwargs or {}).items() if k in params or has_var}
    for key, value in aliases.items():
        if key in params and key not in out:
            out[key] = value
    return fn(**out)


def _val(x):
    return getattr(x, "value", x)


def _has_field(model_or_obj, name):
    meta = model_or_obj._meta
    return name in {f.name for f in meta.get_fields()}


def unwrap(x):
    return x[0] if isinstance(x, tuple) else x


def uniq(prefix="x"):
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


# --------------------------------------------------------------------------- API
def api(user=None):
    client = APIClient()
    if user is not None:
        client.force_authenticate(user=user)
    return client


def assert_flat_error(resp, status, code=None):
    """Format d'erreur unifié PLAT : {code, message, details}."""
    assert resp.status_code == status, getattr(resp, "content", resp)
    body = resp.json()
    assert {"code", "message", "details"} <= set(body), body
    assert "error" not in body, body
    assert isinstance(body["code"], str) and isinstance(body["message"], str)
    assert isinstance(body["details"], (dict, list))
    if code is not None:
        assert body["code"] == code, body


def items_of(resp):
    data = resp.json()
    return data["results"] if isinstance(data, dict) and "results" in data else data


# ------------------------------------------------------------------------- push
@pytest.fixture
def push_off(monkeypatch, settings):
    from apps.notifications import push
    monkeypatch.setattr(push, "is_web_push_configured", lambda *a, **k: False)

    def _boom(*a, **k):  # jamais d'appel réseau réel
        raise AssertionError("send_web_push_message ne doit pas être appelé")
    monkeypatch.setattr(push, "send_web_push_message", _boom)
    for key in ("VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY"):
        setattr(settings, key, "")


@pytest.fixture
def push_on(monkeypatch, settings):
    """Web Push 'configuré' ; renvoie un contrôleur (calls, behaviour)."""
    from apps.notifications import push

    class Ctl:
        calls = []
        behaviour = None  # callable(call_index) -> None | raises

    ctl = Ctl()
    ctl.calls = []
    monkeypatch.setattr(push, "is_web_push_configured", lambda *a, **k: True)

    def _send(*args, **kwargs):
        ctl.calls.append((args, kwargs))
        if ctl.behaviour is not None:
            ctl.behaviour(len(ctl.calls))
    monkeypatch.setattr(push, "send_web_push_message", _send)
    settings.VAPID_PUBLIC_KEY = "BPublicKey" + uuid.uuid4().hex
    settings.VAPID_PRIVATE_KEY = "PRIVATE-" + uuid.uuid4().hex
    ctl.public_key = settings.VAPID_PUBLIC_KEY
    ctl.private_key = settings.VAPID_PRIVATE_KEY
    return ctl


# ------------------------------------------------------------------ users / world
def new_user(role_name="CUSTOMER"):
    role = getattr(_sym("UserRole"), role_name)
    return _helper("create_user")(role=role, is_staff=(role_name == "ADMIN"))


class World:
    pass


def make_world(stock=50, price=1500):
    from datetime import time as dt_time

    w = World()
    w.manager = new_user("DEPOT_MANAGER")
    w.customer = new_user("CUSTOMER")
    w.admin = new_user("ADMIN")
    w.depot = _helper("make_depot")(
        manager=w.manager, opening_time=dt_time(0, 0), closing_time=dt_time(23, 59)
    )
    w.brand = _helper("make_brand")()
    w.product = _helper("make_product")(brand=w.brand)
    w.offer = _helper("make_offer")(depot=w.depot, product=w.product)
    w.operation = _helper("make_operation")(
        offer=w.offer, operation_type=_sym("OperationType").REFILL, gas_price=price
    )
    w.stock = _helper("make_stock")(
        depot=w.depot, product=w.product, physical_quantity=stock
    )
    return w


def place_order(customer, offer, qty=1):
    res = _svc("create_order")(
        customer=customer,
        depot=offer.depot,
        product=offer.product,
        operation_type=_sym("OperationType").REFILL,
        quantity=qty,
    )
    return res[0] if isinstance(res, tuple) else res


def order_action(name, order, actor, **extra):
    res = _call(_svc(name), {}, order=order, order_id=order.pk, actor=actor, user=actor,
                manager=actor, customer=actor, admin=actor, **extra)
    return res[0] if isinstance(res, tuple) else res


def accept(order, manager):
    return order_action("accept_order", order, manager)


def refresh(obj):
    obj.refresh_from_db()
    return obj


def expire(now=None, **kw):
    return _svc("expire_overdue_orders")(now=now or timezone.now(), **kw)


def status_of(order):
    return _val(refresh(order).status)


def overdue_pending(world, customer=None):
    order = place_order(customer or world.customer, world.offer)
    _model("Order").objects.filter(pk=order.pk).update(
        response_deadline_at=timezone.now() - timedelta(minutes=5))
    return order


def overdue_confirmed(world, customer=None, at=None):
    order = place_order(customer or world.customer, world.offer)
    accept(order, world.manager)
    _model("Order").objects.filter(pk=order.pk).update(
        pickup_deadline_at=(at or timezone.now()) - timedelta(minutes=5))
    return order


def notifs(recipient=None, ntype=None, order=None):
    qs = _model("Notification").objects.all()
    if recipient is not None:
        qs = qs.filter(recipient=recipient)
    if ntype is not None:
        qs = qs.filter(notification_type=_val(getattr(_sym("NotificationType"), ntype)))
    if order is not None:
        qs = qs.filter(order=order)
    return qs


def notify(user, **kw):
    NT = _sym("NotificationType")
    args = dict(recipient=user, notification_type=NT.ORDER_CREATED, title=uniq("t"),
                body=uniq("b"), dispatch_push=False)
    args.update(kw)
    return _svc("create_notification")(**args)[0]


def release_movements():
    M = _model("StockMovement")
    field = next(n for n in ("movement_type", "type", "kind") if _has_field(M, n))
    return M.objects.filter(**{field: "RELEASE"}).count()


def reserved(world):
    return refresh(world.stock).reserved_quantity


def sub_payload(**kw):
    p = {"endpoint": f"https://push.example.com/{uniq('ep')}",
         "p256dh": uniq("p256dh"), "auth": uniq("auth"), "user_agent": "pytest"}
    p.update(kw)
    return p


def exceptions_in(results):
    out = []
    for r in results:
        if isinstance(r, tuple) and len(r) == 2 and r[0] == "err":
            out.append(r[1])
        elif isinstance(r, BaseException):
            out.append(r)
        elif getattr(r, "exception", None) is not None:
            out.append(r.exception)
        elif getattr(r, "error", None) is not None:
            out.append(r.error)
    return out


def run_concurrently_safe(callables):
    return _helper("run_concurrently")(callables)


# ------------------------------------------------------------------ fin du prélude

from django.db import DatabaseError, IntegrityError

pytestmark = pytest.mark.django_db

Order = _model("Order")
CustomerSuspension = _model("CustomerSuspension")
AuditLog = _model("AuditLog")
StockReservation = _model("StockReservation")

SUMMARY_KEYS = {"expired_pending", "expired_confirmed", "suspensions_created", "total_expired"}
ZERO = dict.fromkeys(SUMMARY_KEYS, 0)


def _order_payload(w):
    return {
        "depot_id": str(w.depot.pk),
        "product_id": str(w.product.pk),
        "operation_type": "REFILL",
        "quantity": 1,
    }


def _suspension_count(customer):
    return CustomerSuspension.objects.filter(customer=customer).count()


def _confirmed_no_show(w, customer, at):
    """Commande CONFIRMED dont le délai de retrait est dépassé à l'instant `at`."""
    return overdue_confirmed(w, customer=customer, at=at)


def _no_show(w, customer, at):
    order = _confirmed_no_show(w, customer, at)
    expire(now=at)
    refresh(order)
    assert _val(order.status) == "EXPIRED" and order.counted_as_no_show is True
    return order


def _suspend(w, base):
    """3 no-shows récents → suspension automatique."""
    for delta in (2, 1, 0):
        _no_show(w, w.customer, base - timedelta(days=delta))
    return CustomerSuspension.objects.get(customer=w.customer)


# ======================================================================= balayage
class TestExpireOverdueOrders:
    def test_summary_shape(self, push_off):
        res = expire()
        assert set(res) >= SUMMARY_KEYS and all(res[k] == 0 for k in SUMMARY_KEYS)

    def test_expires_overdue_pending(self, push_off):
        w = make_world()
        order = overdue_pending(w)
        res = expire()
        refresh(order)
        assert _val(order.status) == "EXPIRED" and order.counted_as_no_show is False
        assert res["expired_pending"] == 1 and res["expired_confirmed"] == 0
        assert res["total_expired"] == 1

    def test_expires_overdue_confirmed(self, push_off):
        w = make_world()
        order = overdue_confirmed(w)
        res = expire()
        refresh(order)
        assert _val(order.status) == "EXPIRED" and order.counted_as_no_show is True
        assert res["expired_confirmed"] == 1 and res["total_expired"] == 1

    def test_does_not_touch_orders_within_deadlines(self, push_off):
        w = make_world()
        pending = place_order(w.customer, w.offer)
        confirmed = place_order(new_user(), w.offer)
        accept(confirmed, w.manager)
        res = expire()
        assert (status_of(pending), status_of(confirmed)) == ("PENDING", "CONFIRMED")
        assert res["total_expired"] == 0 and reserved(w) == 2

    def test_boundary_deadline_in_future_untouched(self, push_off):
        w = make_world()
        order = place_order(w.customer, w.offer)
        now = timezone.now()
        Order.objects.filter(pk=order.pk).update(response_deadline_at=now + timedelta(seconds=30))
        expire(now=now)
        assert status_of(order) == "PENDING"

    @pytest.mark.parametrize("final", ["PICKED_UP", "REFUSED", "CANCELLED", "EXPIRED"])
    def test_final_statuses_untouched(self, push_off, final):
        w = make_world()
        order = place_order(w.customer, w.offer)
        past = timezone.now() - timedelta(days=1)
        Order.objects.filter(pk=order.pk).update(
            status=getattr(_sym("OrderStatus"), final), response_deadline_at=past,
            pickup_deadline_at=past)
        before = release_movements()
        res = expire()
        assert status_of(order) == final and res["total_expired"] == 0
        assert release_movements() == before

    def test_releases_stock_for_both_kinds(self, push_off):
        w = make_world()
        o1, o2 = overdue_pending(w), overdue_confirmed(w, customer=new_user())
        assert reserved(w) == 2
        before = release_movements()
        expire()
        assert reserved(w) == 0 and release_movements() == before + 2
        for o in (o1, o2):
            res = StockReservation.objects.filter(order=o)
            assert res.exists() and all(_val(r.status) == "RELEASED" for r in res)

    def test_idempotent_second_call(self, push_off):
        w = make_world()
        overdue_pending(w), overdue_confirmed(w, customer=new_user())
        first = expire()
        moves, notif = release_movements(), notifs().count()
        second = expire()
        assert first["total_expired"] == 2
        assert all(second[k] == 0 for k in SUMMARY_KEYS)
        assert release_movements() == moves and notifs().count() == notif

    def test_batch_size(self, push_off):
        w = make_world()
        orders = [overdue_pending(w, customer=new_user()) for _ in range(3)]
        expire(batch_size=2)
        expire(batch_size=2)
        assert all(status_of(o) == "EXPIRED" for o in orders)

    def test_expiry_notification_not_duplicated(self, push_off):
        w = make_world()
        order = overdue_pending(w)
        expire(), expire()
        assert notifs(w.customer, "ORDER_EXPIRED_NO_RESPONSE", order).count() == 1


# ======================================================================== worker
class TestExpirationWorkerCommand:
    def test_once_runs_sweep_and_push_outbox(self, push_off):
        from django.core.management import call_command
        w = make_world()
        order = overdue_pending(w)
        pending_note = notify(w.customer)
        call_command("run_expiration_worker", "--once")
        assert status_of(order) == "EXPIRED"
        assert _val(refresh(pending_note).push_status) == "SKIPPED"

    def test_once_is_idempotent(self, push_off):
        from django.core.management import call_command
        w = make_world()
        overdue_confirmed(w)
        call_command("run_expiration_worker", "--once")
        before = (release_movements(), notifs().count())
        call_command("run_expiration_worker", "--once")
        assert (release_movements(), notifs().count()) == before


# ====================================================================== concurrence
@pytest.mark.django_db(transaction=True)
class TestExpirationConcurrency:
    def _assert_no_db_failure(self, results):
        bad = [e for e in exceptions_in(results) if isinstance(e, (DatabaseError, IntegrityError))]
        assert not bad, bad

    def test_two_sweeps_simultaneously(self, push_off):
        w = make_world()
        order = overdue_pending(w)
        before = release_movements()
        results = run_concurrently_safe([lambda: expire(), lambda: expire()])
        self._assert_no_db_failure(results)
        assert status_of(order) == "EXPIRED"
        assert release_movements() == before + 1 and reserved(w) == 0
        assert notifs(w.customer, "ORDER_EXPIRED_NO_RESPONSE", order).count() == 1
        ok = [
            r[1] if (isinstance(r, tuple) and len(r) == 2 and r[0] == "ok") else r
            for r in results
        ]
        ok = [v for v in ok if isinstance(v, dict)]
        assert sum(r["total_expired"] for r in ok) == 1

    def test_sweep_vs_accept(self, push_off):
        w = make_world()
        order = overdue_pending(w)
        before = release_movements()
        results = run_concurrently_safe(
            [lambda: expire(), lambda: accept(order, w.manager)])
        self._assert_no_db_failure(results)
        final = status_of(order)
        assert final in ("CONFIRMED", "EXPIRED")
        assert reserved(w) >= 0
        if final == "EXPIRED":
            assert reserved(w) == 0 and release_movements() == before + 1
        else:
            assert reserved(w) == 1 and release_movements() == before

    def test_confirmed_sweeps_never_double_release(self, push_off):
        w = make_world()
        orders = [overdue_confirmed(w, customer=new_user()) for _ in range(3)]
        before = release_movements()
        results = run_concurrently_safe([lambda: expire() for _ in range(4)])
        self._assert_no_db_failure(results)
        assert all(status_of(o) == "EXPIRED" for o in orders)
        assert release_movements() == before + 3 and reserved(w) == 0


# ============================================================ suspension anti-abus
class TestNoShowSuspension:
    @pytest.mark.parametrize("count", [1, 2])
    def test_below_threshold_no_suspension(self, push_off, count):
        w = make_world()
        base = timezone.now()
        for i in range(count):
            _no_show(w, w.customer, base - timedelta(days=i))
        assert _suspension_count(w.customer) == 0
        assert not AuditLog.objects.filter(action="CUSTOMER_SUSPENDED_AUTO").exists()
        assert place_order(w.customer, w.offer).pk

    def test_third_no_show_suspends_7_days(self, push_off):
        w = make_world()
        base = timezone.now()
        s = _suspend(w, base)
        assert s.starts_at == base and s.ends_at == base + timedelta(days=7)
        assert s.reason == "NO_SHOW_THRESHOLD" and s.triggering_no_show_count == 3
        assert AuditLog.objects.filter(action="CUSTOMER_SUSPENDED_AUTO").count() == 1
        assert notifs(w.customer, "CUSTOMER_SUSPENDED").count() == 1

    def test_suspension_reported_in_summary(self, push_off):
        w = make_world()
        base = timezone.now()
        o1 = _no_show(w, w.customer, base - timedelta(days=2))
        o2 = _no_show(w, w.customer, base - timedelta(days=1))
        o3 = _confirmed_no_show(w, w.customer, base)
        res = expire(now=base)
        assert res["expired_confirmed"] == 1 and res["suspensions_created"] == 1
        assert all(_val(refresh(o).status) == "EXPIRED" for o in (o1, o2, o3))

    def test_anti_stacking(self, push_off):
        w = make_world()
        base = timezone.now()
        _suspend(w, base)
        _svc("evaluate_customer_no_show_suspension")(
            customer=w.customer, now=base + timedelta(minutes=1)
        )
        expire(now=base + timedelta(minutes=1))
        assert _suspension_count(w.customer) == 1
        assert notifs(w.customer, "CUSTOMER_SUSPENDED").count() == 1

    def test_suspended_customer_api_behaviour(self, push_off):
        w = make_world()
        s = _suspend(w, timezone.now())
        client = api(w.customer)
        resp = client.post("/api/v1/orders/", _order_payload(w), format="json")
        assert_flat_error(resp, 403, "CUSTOMER_SUSPENDED")
        me = client.get("/api/v1/auth/me/")
        assert me.status_code == 200 and me.json()["active_suspension"] is not None
        assert client.get("/api/v1/depots/").status_code == 200
        assert client.get(f"/api/v1/depots/{w.depot.pk}/").status_code == 200
        assert s.pk

    def test_non_suspended_me_has_no_active_suspension(self, push_off):
        w = make_world()
        assert api(w.customer).get("/api/v1/auth/me/").json()["active_suspension"] is None

    def test_customer_cancellations_do_not_count(self, push_off):
        w = make_world()
        for _ in range(3):
            order_action("cancel_order_by_customer", place_order(w.customer, w.offer), w.customer)
        expire()
        assert _suspension_count(w.customer) == 0

    def test_depot_refusals_do_not_count(self, push_off):
        w = make_world()
        for _ in range(3):
            order_action("refuse_order", place_order(w.customer, w.offer), w.manager,
                         reason="rupture", refusal_reason="rupture", motif="rupture")
        expire()
        assert _suspension_count(w.customer) == 0

    def test_pending_expirations_are_not_no_shows(self, push_off):
        w = make_world()
        orders = [overdue_pending(w) for _ in range(3)]
        expire()
        for o in orders:
            refresh(o)
            assert _val(o.status) == "EXPIRED" and o.counted_as_no_show is False
        assert _suspension_count(w.customer) == 0

    def test_sliding_window_30_days(self, push_off):
        w = make_world()
        base = timezone.now()
        _no_show(w, w.customer, base - timedelta(days=31, hours=2))
        _no_show(w, w.customer, base - timedelta(days=31))
        _no_show(w, w.customer, base)
        assert _suspension_count(w.customer) == 0

    def test_no_shows_of_other_customers_not_mixed(self, push_off):
        w = make_world()
        other = new_user("CUSTOMER")
        base = timezone.now()
        _no_show(w, w.customer, base)
        _no_show(w, other, base)
        _no_show(w, other, base)
        assert _suspension_count(w.customer) == 0 and _suspension_count(other) == 0

    def test_manual_lift(self, push_off):
        w = make_world()
        base = timezone.now()
        s = _suspend(w, base)
        _call(_svc("lift_suspension"), {}, suspension=s, suspension_id=s.pk, admin=w.admin,
              actor=w.admin, user=w.admin, customer=w.customer, reason="Levée QA")
        assert notifs(w.customer, "CUSTOMER_SUSPENSION_LIFTED").count() == 1
        assert api(w.customer).get("/api/v1/auth/me/").json()["active_suspension"] is None
        assert place_order(w.customer, w.offer).pk
        resp = api(w.customer).post("/api/v1/orders/", _order_payload(w), format="json")
        assert not (resp.status_code == 403 and resp.json().get("code") == "CUSTOMER_SUSPENDED")

    def test_lift_does_not_reuse_old_no_shows(self, push_off):
        w = make_world()
        base = timezone.now()
        s = _suspend(w, base)
        _call(_svc("lift_suspension"), {}, suspension=s, suspension_id=s.pk, admin=w.admin,
              actor=w.admin, user=w.admin, customer=w.customer, reason="Levée QA")
        _no_show(w, w.customer, base + timedelta(hours=1))
        assert _suspension_count(w.customer) == 1  # pas de re-suspension
        _no_show(w, w.customer, base + timedelta(hours=2))
        assert _suspension_count(w.customer) == 1
        _no_show(w, w.customer, base + timedelta(hours=3))
        assert _suspension_count(w.customer) == 2  # 3 NOUVEAUX no-shows requis

    def test_natural_end_after_7_days(self, push_off):
        w = make_world()
        base = timezone.now()
        s = _suspend(w, base)
        CustomerSuspension.objects.filter(pk=s.pk).update(
            starts_at=base - timedelta(days=8), ends_at=base - timedelta(seconds=1))
        assert api(w.customer).get("/api/v1/auth/me/").json()["active_suspension"] is None
        assert place_order(w.customer, w.offer).pk
        assert _suspension_count(w.customer) == 1
