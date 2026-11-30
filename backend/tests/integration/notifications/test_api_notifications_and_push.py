"""Jalon 4 — API REST /api/v1/notifications/ et Web Push."""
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

PushSubscription = _model("PushSubscription")
Notification = _model("Notification")
BASE = "/api/v1/notifications/"
FORBIDDEN_KEYS = {"p256dh", "auth", "password", "vapid_private_key", "private_key"}


def _keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from _keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _keys(v)


def assert_no_store(resp):
    assert "no-store" in resp.headers.get("Cache-Control", "")


def _mk(user, n):
    return [notify(user) for _ in range(n)]


# ================================================================== liste
class TestListNotifications:
    def test_anonymous_401(self):
        assert_flat_error(api().get(BASE), 401)

    def test_pagination_shape_and_no_store(self):
        user = new_user()
        _mk(user, 3)
        resp = api(user).get(BASE)
        assert resp.status_code == 200
        assert {"count", "next", "previous", "results"} <= set(resp.json())
        assert resp.json()["count"] == 3
        assert_no_store(resp)

    def test_result_fields(self):
        user = new_user()
        _mk(user, 1)
        item = items_of(api(user).get(BASE))[0]
        assert {"id", "notification_type", "title", "body", "is_read", "created_at"} <= set(item)

    def test_filter_is_read(self):
        user = new_user()
        read, unread = _mk(user, 2)
        api(user).post(f"{BASE}{read.pk}/read/")
        r_true = items_of(api(user).get(BASE, {"is_read": "true"}))
        r_false = items_of(api(user).get(BASE, {"is_read": "false"}))
        assert [i["id"] for i in r_true] == [str(read.pk)]
        assert [i["id"] for i in r_false] == [str(unread.pk)]

    @pytest.mark.parametrize("value", ["", "invalid", "2", "yes!"])
    def test_invalid_is_read_400(self, value):
        user = new_user()
        resp = api(user).get(BASE, {"is_read": value})
        assert_flat_error(resp, 400)

    def test_ordering_desc_created_at(self):
        user = new_user()
        ns = _mk(user, 4)
        for i, n in enumerate(ns):
            Notification.objects.filter(pk=n.pk).update(
                created_at=timezone.now() - timedelta(hours=10 - i))
        ids = [i["id"] for i in items_of(api(user).get(BASE))]
        assert ids == [str(n.pk) for n in reversed(ns)]

    def test_strict_isolation(self):
        a, b, mgr = new_user(), new_user(), new_user("DEPOT_MANAGER")
        mine = _mk(a, 2)
        _mk(b, 3)
        _mk(mgr, 1)
        ids = {i["id"] for i in items_of(api(a).get(BASE))}
        assert ids == {str(n.pk) for n in mine}
        assert api(a).get(BASE).json()["count"] == 2

    def test_constant_query_count(self):
        w = make_world()
        user = w.customer
        _mk(user, 2)
        client = api(user)
        client.get(BASE)  # chauffe
        with CaptureQueriesContext(connection) as small:
            client.get(BASE)
        for _ in range(15):
            notify(user, order=place_order(new_user(), w.offer))
        with CaptureQueriesContext(connection) as large:
            assert client.get(BASE).status_code == 200
        assert len(large) <= len(small)


# =============================================================== unread-count
class TestUnreadCount:
    def test_requires_auth(self):
        assert_flat_error(api().get(f"{BASE}unread-count/"), 401)

    def test_consistency_before_after_read(self):
        user = new_user()
        ns = _mk(user, 3)
        _mk(new_user(), 5)
        client = api(user)
        resp = client.get(f"{BASE}unread-count/")
        assert resp.json() == {"unread_count": 3}
        assert_no_store(resp)
        client.post(f"{BASE}{ns[0].pk}/read/")
        assert client.get(f"{BASE}unread-count/").json() == {"unread_count": 2}


# ==================================================================== read
class TestMarkRead:
    def test_anonymous_401(self):
        n = notify(new_user())
        assert_flat_error(api().post(f"{BASE}{n.pk}/read/"), 401)

    def test_read_and_idempotent(self):
        user = new_user()
        n = notify(user)
        r1 = api(user).post(f"{BASE}{n.pk}/read/")
        assert r1.status_code == 200 and r1.json()["is_read"] is True
        assert r1.json()["read_at"]
        assert_no_store(r1)
        r2 = api(user).post(f"{BASE}{n.pk}/read/")
        assert r2.status_code == 200 and r2.json()["read_at"] == r1.json()["read_at"]

    def test_foreign_and_unknown_404(self):
        owner, other = new_user(), new_user()
        n = notify(owner)
        assert_flat_error(api(other).post(f"{BASE}{n.pk}/read/"), 404)
        assert_flat_error(api(other).post(f"{BASE}987654321/read/"), 404)
        assert refresh(n).is_read is False


class TestReadAll:
    def test_anonymous_401(self):
        assert_flat_error(api().post(f"{BASE}read-all/"), 401)

    def test_marks_only_own(self):
        a, b = new_user(), new_user()
        _mk(a, 3)
        _mk(b, 2)
        resp = api(a).post(f"{BASE}read-all/")
        assert resp.status_code == 200 and resp.json() == {"marked_count": 3}
        assert_no_store(resp)
        assert api(a).get(f"{BASE}unread-count/").json() == {"unread_count": 0}
        assert api(b).get(f"{BASE}unread-count/").json() == {"unread_count": 2}
        assert api(a).post(f"{BASE}read-all/").json() == {"marked_count": 0}


# ============================================================== push-config
class TestPushConfig:
    def test_anonymous_401(self):
        assert_flat_error(api().get(f"{BASE}push-config/"), 401)

    def test_disabled(self, push_off):
        resp = api(new_user()).get(f"{BASE}push-config/")
        assert resp.status_code == 200
        assert resp.json() == {"enabled": False, "vapid_public_key": ""}
        assert_no_store(resp)

    def test_enabled_never_leaks_private_key(self, push_on):
        resp = api(new_user()).get(f"{BASE}push-config/")
        body = resp.json()
        assert body == {"enabled": True, "vapid_public_key": push_on.public_key}
        assert push_on.private_key not in resp.content.decode()
        assert_no_store(resp)


# ===================================================== push-subscriptions
class TestPushSubscriptionsApi:
    URL = f"{BASE}push-subscriptions/"

    def test_anonymous_401(self):
        assert_flat_error(api().get(self.URL), 401)
        assert_flat_error(api().post(self.URL, sub_payload(), format="json"), 401)

    def test_create_201_without_keys(self):
        user = new_user()
        payload = sub_payload()
        resp = api(user).post(self.URL, payload, format="json")
        assert resp.status_code == 201, resp.content
        body = resp.json()
        assert {"id", "endpoint", "user_agent", "is_active", "last_used_at", "created_at"} <= set(body)
        assert body["endpoint"] == payload["endpoint"] and body["is_active"] is True
        assert not (FORBIDDEN_KEYS & set(_keys(body)))
        assert payload["p256dh"] not in resp.content.decode()
        assert payload["auth"] not in resp.content.decode()
        assert_no_store(resp)

    def test_list_without_keys_and_isolated(self):
        a, b = new_user(), new_user()
        pa, pb = sub_payload(), sub_payload()
        api(a).post(self.URL, pa, format="json")
        api(b).post(self.URL, pb, format="json")
        resp = api(a).get(self.URL)
        assert resp.status_code == 200
        eps = [i["endpoint"] for i in items_of(resp)]
        assert eps == [pa["endpoint"]]
        assert not (FORBIDDEN_KEYS & set(_keys(resp.json())))
        assert pb["endpoint"] not in resp.content.decode()
        assert_no_store(resp)

    @pytest.mark.parametrize("override", [
        {"endpoint": "http://push.example.com/x"}, {"endpoint": "not-a-url"},
        {"endpoint": "javascript:alert(1)"}, {"endpoint": ""},
        {"p256dh": ""}, {"p256dh": "   "}, {"auth": ""}, {"auth": "   "}])
    def test_invalid_payload_400(self, override):
        resp = api(new_user()).post(self.URL, sub_payload(**override), format="json")
        assert_flat_error(resp, 400)
        assert PushSubscription.objects.count() == 0

    def test_missing_fields_400(self):
        resp = api(new_user()).post(self.URL, {"endpoint": "https://p.example.com/x"},
                                    format="json")
        assert_flat_error(resp, 400)

    def test_same_endpoint_upsert(self):
        user = new_user()
        p = sub_payload()
        r1 = api(user).post(self.URL, p, format="json")
        r2 = api(user).post(self.URL, {**p, "p256dh": "new-key", "auth": "new-auth"},
                            format="json")
        assert r1.status_code == 201 and r2.status_code in (200, 201)
        assert r1.json()["id"] == r2.json()["id"]
        sub = PushSubscription.objects.get(endpoint=p["endpoint"])
        assert (sub.p256dh, sub.auth) == ("new-key", "new-auth") and sub.is_active

    def test_delete_own_204(self):
        user = new_user()
        sid = api(user).post(self.URL, sub_payload(), format="json").json()["id"]
        resp = api(user).delete(f"{self.URL}{sid}/")
        assert resp.status_code == 204
        assert not PushSubscription.objects.filter(pk=sid).exists()

    def test_delete_foreign_or_unknown_404(self):
        owner, other = new_user(), new_user()
        sid = api(owner).post(self.URL, sub_payload(), format="json").json()["id"]
        assert_flat_error(api(other).delete(f"{self.URL}{sid}/"), 404)
        assert_flat_error(api(other).delete(f"{self.URL}987654321/"), 404)
        assert PushSubscription.objects.filter(pk=sid).exists()

    def test_delete_anonymous_401(self):
        assert_flat_error(api().delete(f"{self.URL}00000000-0000-0000-0000-000000000000/"), 401)
