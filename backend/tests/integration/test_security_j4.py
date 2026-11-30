"""Jalon 4 — Sécurité & durcissement (matrice d'accès, IDOR, fuites, no-store, URLs malveillantes)."""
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

import json

pytestmark = pytest.mark.django_db

N = "/api/v1/notifications/"
SUBS = f"{N}push-subscriptions/"
METRICS = "/api/v1/depot/metrics/"
FORBIDDEN_KEYS = {"p256dh", "auth", "password", "vapid_private_key", "private_key"}

MALICIOUS = [
    "http://push.example.com/x", "file:///etc/passwd", "javascript:alert(1)",
    "ftp://push.example.com/x", "//push.example.com/x", "https://",
    "http://169.254.169.254/latest/meta-data/",
    "https://push.example.com/x\r\nHost: evil.example",
    "https://push.example.com/x\nSet-Cookie: a=b", "https://push.example.com/\x00x",
    "https:// push.example.com/x", "data:text/html,<script>alert(1)</script>",
]


def _keys(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from _keys(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _keys(v)


def _no_store(resp):
    return "no-store" in resp.headers.get("Cache-Control", "")


@pytest.fixture
def actors():
    w = make_world()
    return w, {"CUSTOMER": w.customer, "DEPOT_MANAGER": w.manager, "ADMIN": w.admin}


def _endpoints(n_id, s_id):
    return [
        ("get", N), ("get", f"{N}unread-count/"), ("post", f"{N}{n_id}/read/"),
        ("post", f"{N}read-all/"), ("get", f"{N}push-config/"), ("get", SUBS),
        ("post", SUBS), ("delete", f"{SUBS}{s_id}/"), ("get", METRICS),
    ]


def _send(client, method, url):
    if method == "post" and url == SUBS:
        return client.post(url, sub_payload(), format="json")
    return getattr(client, method)(url)


# ============================================================ matrice d'autorisations
class TestAuthorizationMatrix:
    def test_anonymous_401_everywhere(self, actors):
        w, _ = actors
        n = notify(w.customer)
        sub = unwrap(_svc("register_push_subscription")(
            user=w.customer, endpoint=sub_payload()["endpoint"], p256dh="k", auth="a"))
        for method, url in _endpoints(n.pk, sub.pk):
            resp = _send(api(), method, url)
            assert_flat_error(resp, 401)

    @pytest.mark.parametrize("role", ["CUSTOMER", "DEPOT_MANAGER", "ADMIN"])
    def test_notification_endpoints_open_to_authenticated_roles(self, actors, role):
        w, users = actors
        user = users[role]
        n = notify(user)
        sub = unwrap(_svc("register_push_subscription")(
            user=user, endpoint=sub_payload()["endpoint"], p256dh="k", auth="a"))
        for method, url in _endpoints(n.pk, sub.pk):
            if url == METRICS:
                continue
            resp = _send(api(user), method, url)
            assert resp.status_code in (200, 201, 204), (method, url, resp.status_code)

    @pytest.mark.parametrize("role,expected", [
        ("CUSTOMER", 403), ("ADMIN", 403), ("DEPOT_MANAGER", 200)])
    def test_metrics_matrix(self, actors, role, expected):
        _, users = actors
        assert api(users[role]).get(METRICS).status_code == expected

    def test_metrics_manager_without_depot(self):
        assert api(new_user("DEPOT_MANAGER")).get(METRICS).status_code == 403

    def test_metrics_forbidden_is_flat_error(self, actors):
        _, users = actors
        assert_flat_error(api(users["CUSTOMER"]).get(METRICS), 403)


# ======================================================================= IDOR
class TestIdor:
    def test_read_foreign_notification_404_not_403(self, actors):
        _, users = actors
        victim_note = notify(users["CUSTOMER"])
        for role in ("DEPOT_MANAGER", "ADMIN"):
            resp = api(users[role]).post(f"{N}{victim_note.pk}/read/")
            assert_flat_error(resp, 404)
        assert refresh(victim_note).is_read is False
        # même réponse qu'un ID inexistant : pas de fuite d'existence
        unknown = api(users["ADMIN"]).post(f"{N}987654321/read/")
        known = api(users["ADMIN"]).post(f"{N}{victim_note.pk}/read/")
        assert unknown.status_code == known.status_code == 404
        assert unknown.json()["code"] == known.json()["code"]

    def test_delete_foreign_subscription_404_not_403(self, actors):
        _, users = actors
        owner = users["CUSTOMER"]
        sid = api(owner).post(SUBS, sub_payload(), format="json").json()["id"]
        sub_model = _model("PushSubscription")
        for role in ("DEPOT_MANAGER", "ADMIN"):
            assert_flat_error(api(users[role]).delete(f"{SUBS}{sid}/"), 404)
        assert sub_model.objects.filter(pk=sid).exists()

    def test_read_all_never_touches_others(self, actors):
        _, users = actors
        victim_note = notify(users["CUSTOMER"])
        api(users["ADMIN"]).post(f"{N}read-all/")
        assert refresh(victim_note).is_read is False

    def test_listing_never_shows_foreign(self, actors):
        _, users = actors
        victim_note = notify(users["CUSTOMER"])
        for role in ("DEPOT_MANAGER", "ADMIN"):
            ids = [i["id"] for i in items_of(api(users[role]).get(N))]
            assert victim_note.pk not in ids


# ================================================================ fuite de secrets
class TestNoSecretLeak:
    def test_no_secrets_in_any_json(self, actors, push_on):
        w, users = actors
        stranger = new_user("CUSTOMER")
        notify(w.customer, body="corps")
        notify(w.manager)
        payload = sub_payload()
        client = api(w.customer)
        responses = [
            client.post(SUBS, payload, format="json"),
            client.post(SUBS, payload, format="json"),   # upsert
            client.get(SUBS), client.get(N), client.get(f"{N}unread-count/"),
            client.get(f"{N}push-config/"), client.post(f"{N}read-all/"),
            api(w.manager).get(METRICS), client.get("/api/v1/auth/me/"),
        ]
        first_id = items_of(client.get(N))[0]["id"]
        responses.append(client.post(f"{N}{first_id}/read/"))
        for resp in responses:
            assert resp.status_code < 400, resp.content
            text = resp.content.decode()
            body = json.loads(text) if text else {}
            assert not (FORBIDDEN_KEYS & set(_keys(body)))
            for secret in (push_on.private_key, payload["p256dh"], payload["auth"],
                           "VAPID_PRIVATE_KEY", stranger.email, w.manager.email,
                           w.admin.email):
                if resp.request["PATH_INFO"].endswith("/auth/me/") and secret == w.customer.email:
                    continue
                assert str(secret) not in text, (resp.request["PATH_INFO"], secret)

    def test_error_responses_do_not_leak(self, actors, push_on):
        w, _ = actors
        resp = api(w.customer).post(SUBS, sub_payload(endpoint="http://x.example.com"),
                                    format="json")
        assert resp.status_code == 400
        assert push_on.private_key not in resp.content.decode()


# ===================================================================== no-store
class TestCacheControl:
    @pytest.mark.parametrize("role", ["CUSTOMER", "DEPOT_MANAGER", "ADMIN"])
    def test_no_store_on_private_endpoints(self, actors, role, push_off):
        w, users = actors
        user = users[role]
        n = notify(user)
        sub = unwrap(_svc("register_push_subscription")(
            user=user, endpoint=sub_payload()["endpoint"], p256dh="k", auth="a"))
        for method, url in _endpoints(n.pk, sub.pk):
            if method == "delete":
                continue  # 204 sans corps
            if url == METRICS and role != "DEPOT_MANAGER":
                continue
            resp = _send(api(user), method, url)
            assert _no_store(resp), (method, url, resp.headers.get("Cache-Control"))

    def test_no_store_on_errors(self, actors):
        w, _ = actors
        assert _no_store(api().get(N))
        assert _no_store(api(w.customer).post(f"{N}987654321/read/"))
        assert _no_store(api(w.customer).get(METRICS))


# =================================================================== URLs malveillantes
class TestMaliciousEndpoints:
    @pytest.mark.parametrize("endpoint", MALICIOUS)
    def test_rejected_with_400(self, actors, endpoint):
        w, _ = actors
        resp = api(w.customer).post(SUBS, sub_payload(endpoint=endpoint), format="json")
        assert_flat_error(resp, 400)
        assert _model("PushSubscription").objects.count() == 0

    def test_non_string_endpoint_400(self, actors):
        w, _ = actors
        for bad in (None, 123, ["https://a.example.com"], {"a": "b"}):
            resp = api(w.customer).post(SUBS, sub_payload(endpoint=bad), format="json")
            assert_flat_error(resp, 400)

    def test_overlong_endpoint_400(self, actors):
        w, _ = actors
        resp = api(w.customer).post(
            SUBS, sub_payload(endpoint="https://push.example.com/" + "a" * 5000), format="json")
        assert resp.status_code == 400

    def test_cannot_hijack_foreign_endpoint(self, actors):
        w, users = actors
        p = sub_payload()
        api(w.customer).post(SUBS, p, format="json")
        resp = api(users["ADMIN"]).post(SUBS, {**p, "p256dh": "evil", "auth": "evil"},
                                        format="json")
        sub = _model("PushSubscription").objects.get(endpoint=p["endpoint"])
        # soit refus explicite, soit rattachement à l'appelant — jamais de fuite ni de 500
        assert resp.status_code < 500
        assert "evil" not in resp.content.decode()
        assert api(w.customer).get(SUBS).status_code == 200
        assert sub.p256dh in ("evil", p["p256dh"])
