"""Jalon 4 — API REST /api/v1/depot/metrics/."""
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
    return M.objects.filter(**{field: "RESERVATION_RELEASE"}).count()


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
        if isinstance(r, BaseException):
            out.append(r)
        elif getattr(r, "exception", None) is not None:
            out.append(r.exception)
        elif getattr(r, "error", None) is not None:
            out.append(r.error)
    return out


def run_concurrently_safe(callables):
    return _helper("run_concurrently")(callables)


# ------------------------------------------------------------------ fin du prélude

from django.db import connection
from django.test.utils import CaptureQueriesContext

pytestmark = pytest.mark.django_db

Order = _model("Order")
URL = "/api/v1/depot/metrics/"
KEYS = {"window_days", "total_orders", "pending_orders", "confirmed_orders", "picked_up_orders",
        "refused_orders", "cancelled_orders", "expired_no_response_orders",
        "expired_no_pickup_orders", "expiration_rate_percent", "completed_revenue_fcfa"}
COUNTERS = KEYS - {"window_days", "expiration_rate_percent", "completed_revenue_fcfa"}


def _total(order):
    for name in ("total_fcfa", "total_amount_fcfa", "total_price_fcfa", "total_amount", "total"):
        if _has_field(Order, name):
            return getattr(refresh(order), name)
    raise AssertionError("champ total de commande introuvable : adapter _total()")


def _set(order, status, days_ago=0):
    fields = {"status": getattr(_sym("OrderStatus"), status)}
    if days_ago:
        fields["created_at"] = timezone.now() - timedelta(days=days_ago)
    if status == "CONFIRMED":
        fields["pickup_deadline_at"] = timezone.now() + timedelta(hours=2)
    if status == "PICKED_UP" and _has_field(Order, "picked_up_at"):
        fields["picked_up_at"] = timezone.now() - timedelta(days=days_ago)
    Order.objects.filter(pk=order.pk).update(**fields)
    return refresh(order)


def _get(w, **params):
    return api(w.manager).get(URL, params)


class TestAccess:
    def test_anonymous_401(self):
        assert_flat_error(api().get(URL), 401)

    def test_customer_403(self):
        assert_flat_error(api(new_user("CUSTOMER")).get(URL), 403)

    def test_admin_403(self):
        assert_flat_error(api(new_user("ADMIN")).get(URL), 403)

    def test_manager_without_depot_403(self):
        assert_flat_error(api(new_user("DEPOT_MANAGER")).get(URL), 403)

    def test_manager_200_no_store(self):
        w = make_world()
        resp = _get(w)
        assert resp.status_code == 200
        assert KEYS <= set(resp.json())
        assert "no-store" in resp.headers.get("Cache-Control", "")


class TestCalculations:
    def test_empty_depot(self):
        body = _get(make_world()).json()
        assert all(body[k] == 0 for k in COUNTERS)
        assert body["expiration_rate_percent"] == 0.0 and body["completed_revenue_fcfa"] == 0

    def test_counters_and_revenue_only_picked_up(self, push_off):
        w = make_world(price=2000)
        o_pending = place_order(new_user(), w.offer)
        o_conf = place_order(new_user(), w.offer)
        accept(o_conf, w.manager)
        o_pick = _set(place_order(new_user(), w.offer, qty=2), "PICKED_UP")
        o_ref = _set(place_order(new_user(), w.offer), "REFUSED")
        o_can = _set(place_order(new_user(), w.offer), "CANCELLED")
        o_exp_nr = overdue_pending(w, customer=new_user())
        o_exp_np = overdue_confirmed(w, customer=new_user())
        expire()
        body = _get(w).json()
        assert body["pending_orders"] == 1 and body["confirmed_orders"] == 1
        assert body["picked_up_orders"] == 1 and body["refused_orders"] == 1
        assert body["cancelled_orders"] == 1
        assert body["expired_no_response_orders"] == 1 and body["expired_no_pickup_orders"] == 1
        assert body["total_orders"] == 7
        assert body["completed_revenue_fcfa"] == _total(o_pick) and _total(o_pick) > 0
        for o in (o_pending, o_conf, o_ref, o_can, o_exp_nr, o_exp_np):
            assert _total(o) >= 0  # seules les PICKED_UP sont sommées (vérifié ci-dessus)

    def test_revenue_sums_multiple_picked_up(self):
        w = make_world()
        orders = [_set(place_order(w.customer, w.offer, qty=q), "PICKED_UP") for q in (1, 3)]
        assert _get(w).json()["completed_revenue_fcfa"] == sum(_total(o) for o in orders)

    @pytest.mark.parametrize("status", ["PENDING", "CONFIRMED", "CANCELLED", "REFUSED", "EXPIRED"])
    def test_revenue_ignores_non_picked_up(self, status):
        w = make_world()
        _set(place_order(w.customer, w.offer), status)
        assert _get(w).json()["completed_revenue_fcfa"] == 0

    def test_expiration_rate_counts_only_no_response(self, push_off):
        w = make_world()
        for _ in range(1):
            overdue_pending(w, customer=new_user())
        for _ in range(2):
            overdue_confirmed(w, customer=new_user())  # no-shows client : exclus du taux
        place_order(new_user(), w.offer)
        place_order(new_user(), w.offer)
        expire()
        body = _get(w).json()
        assert body["total_orders"] == 5 and body["expired_no_response_orders"] == 1
        assert body["expiration_rate_percent"] == round(1 / 5 * 100, 1) == 20.0

    def test_expiration_rate_rounding(self, push_off):
        w = make_world()
        overdue_pending(w, customer=new_user())
        place_order(new_user(), w.offer)
        place_order(new_user(), w.offer)
        expire()
        assert _get(w).json()["expiration_rate_percent"] == round(1 / 3 * 100, 1) == 33.3

    def test_isolation_between_depots(self):
        a, b = make_world(), make_world()
        place_order(a.customer, a.offer)
        for _ in range(3):
            _set(place_order(b.customer, b.offer), "PICKED_UP")
        body_a, body_b = _get(a).json(), _get(b).json()
        assert body_a["total_orders"] == 1 and body_a["completed_revenue_fcfa"] == 0
        assert body_b["total_orders"] == 3 and body_b["picked_up_orders"] == 3


class TestWindow:
    def test_days_filter(self):
        w = make_world()
        place_order(new_user(), w.offer)
        _set(place_order(new_user(), w.offer), "PICKED_UP", days_ago=10)
        _set(place_order(new_user(), w.offer), "PICKED_UP", days_ago=3)
        body = _get(w, days=7).json()
        assert body["window_days"] == 7 and body["total_orders"] == 2
        assert body["picked_up_orders"] == 1
        wide = _get(w, days=30).json()
        assert wide["total_orders"] == 3 and wide["picked_up_orders"] == 2

    @pytest.mark.parametrize("value", ["", "0", "-5", "366", "abc", "1.5"])
    def test_invalid_days_400(self, value):
        assert_flat_error(_get(make_world(), days=value), 400)

    @pytest.mark.parametrize("value", [1, 365])
    def test_days_bounds_ok(self, value):
        resp = _get(make_world(), days=value)
        assert resp.status_code == 200 and resp.json()["window_days"] == value


class TestQueryComplexity:
    def test_bounded_and_independent_of_volume(self):
        w = make_world(stock=500)
        client = api(w.manager)
        place_order(new_user(), w.offer)
        client.get(URL)
        with CaptureQueriesContext(connection) as small:
            client.get(URL)
        for _ in range(30):
            _set(place_order(new_user(), w.offer), "PICKED_UP")
        with CaptureQueriesContext(connection) as large:
            assert client.get(URL).status_code == 200
        assert len(large) <= len(small) and len(large) <= 8
