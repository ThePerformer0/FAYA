"""Jalon 4 — Notifications : modèles, services, Web Push (mocké) et notifications du cycle de vie des commandes."""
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

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

pytestmark = pytest.mark.django_db

NT = _sym("NotificationType")
PDS = _sym("PushDeliveryStatus")
PushDeliveryError = _scan("push", "PushDeliveryError")
Notification = _model("Notification")
PushSubscription = _model("PushSubscription")
DB_ERRORS = (IntegrityError, ValidationError)


def _sub(user, **kw):
    p = sub_payload(**kw)
    return unwrap(_svc("register_push_subscription")(
        user=user, endpoint=p["endpoint"], p256dh=p["p256dh"], auth=p["auth"]))


def _n(**kw):
    kw.setdefault("notification_type", NT.ORDER_CREATED)
    return kw


# ===================================================================== enums
class TestEnums:
    def test_notification_types(self):
        expected = {"ORDER_CREATED", "ORDER_CONFIRMED", "ORDER_REFUSED", "ORDER_CANCELLED",
                    "ORDER_PICKED_UP", "ORDER_EXPIRED_NO_RESPONSE", "ORDER_EXPIRED_NO_PICKUP",
                    "CUSTOMER_SUSPENDED", "CUSTOMER_SUSPENSION_LIFTED"}
        assert expected <= {m.name for m in NT}

    def test_push_statuses(self):
        assert {"PENDING", "SENT", "SKIPPED", "FAILED"} <= {m.name for m in PDS}

    def test_max_attempts_is_3(self):
        assert _scan("services", "MAX_PUSH_ATTEMPTS") == 3


# ============================================================ Notification model
class TestNotificationModel:
    def _create(self, user, **kw):
        base = dict(recipient=user, notification_type=NT.ORDER_CREATED, title="T", body="B")
        base.update(kw)
        with transaction.atomic():
            return Notification.objects.create(**base)

    def test_is_read_true_requires_read_at(self):
        user = new_user()
        with pytest.raises(IntegrityError):
            self._create(user, is_read=True, read_at=None)

    def test_is_read_true_with_read_at_ok(self):
        n = self._create(new_user(), is_read=True, read_at=timezone.now())
        assert n.is_read and n.read_at

    @pytest.mark.parametrize("field", ["title", "body"])
    def test_blank_title_or_body_forbidden(self, field):
        with pytest.raises(IntegrityError):
            self._create(new_user(), **{field: ""})

    def test_dedup_key_unique_when_not_null(self):
        user, key = new_user(), uniq("dk")
        self._create(user, dedup_key=key)
        with pytest.raises(IntegrityError):
            self._create(user, dedup_key=key)

    def test_multiple_null_dedup_keys_allowed(self):
        user = new_user()
        self._create(user, dedup_key=None)
        self._create(user, dedup_key=None)
        assert Notification.objects.filter(recipient=user, dedup_key__isnull=True).count() == 2

    def test_defaults(self):
        n = self._create(new_user())
        assert n.is_read is False and n.read_at is None
        assert _val(n.push_status) == "PENDING" and n.push_attempts == 0


# ========================================================== PushSubscription model
class TestPushSubscriptionModel:
    def _create(self, user, **kw):
        p = sub_payload(**kw)
        with transaction.atomic():
            return PushSubscription.objects.create(user=user, **{
                k: p[k] for k in ("endpoint", "p256dh", "auth")})

    def test_endpoint_unique(self):
        ep = f"https://push.example.com/{uniq()}"
        self._create(new_user(), endpoint=ep)
        with pytest.raises(IntegrityError):
            self._create(new_user(), endpoint=ep)

    @pytest.mark.parametrize("field", ["p256dh", "auth"])
    def test_blank_keys_db_constraint(self, field):
        with pytest.raises(IntegrityError):
            self._create(new_user(), **{field: ""})

    @pytest.mark.parametrize("field", ["p256dh", "auth"])
    def test_blank_keys_clean(self, field):
        p = sub_payload(**{field: ""})
        sub = PushSubscription(user=new_user(), endpoint=p["endpoint"],
                               p256dh=p["p256dh"], auth=p["auth"])
        with pytest.raises(ValidationError):
            sub.clean()

    def test_http_endpoint_clean_rejected(self):
        p = sub_payload(endpoint="http://push.example.com/x")
        sub = PushSubscription(user=new_user(), endpoint=p["endpoint"],
                               p256dh=p["p256dh"], auth=p["auth"])
        with pytest.raises(ValidationError):
            sub.clean()


# ============================================================ create_notification
class TestCreateNotification:
    def test_returns_tuple_created(self):
        user = new_user()
        n, created = _svc("create_notification")(
            recipient=user, notification_type=NT.ORDER_CREATED, title="Titre", body="Corps",
            data={"k": "v"}, dispatch_push=False)
        assert created is True and n.recipient == user and n.data == {"k": "v"}

    def test_idempotent_with_dedup_key(self):
        user, key = new_user(), uniq("dk")
        kw = dict(recipient=user, notification_type=NT.ORDER_CREATED, title="A", body="B",
                  dedup_key=key, dispatch_push=False)
        n1, c1 = _svc("create_notification")(**kw)
        n2, c2 = _svc("create_notification")(**{**kw, "title": "autre"})
        assert (c1, c2) == (True, False) and n1.pk == n2.pk
        assert Notification.objects.filter(dedup_key=key).count() == 1
        assert refresh(n1).title == "A"

    def test_without_dedup_key_creates_each_time(self):
        user = new_user()
        for _ in range(2):
            notify(user)
        assert Notification.objects.filter(recipient=user).count() == 2

    @pytest.mark.parametrize("bad", [
        {"title": ""}, {"title": "   "}, {"body": ""}, {"body": "  "},
        {"notification_type": "NOT_A_TYPE"}])
    def test_validation(self, bad):
        user = new_user()
        args = dict(recipient=user, notification_type=NT.ORDER_CREATED, title="T", body="B",
                    dispatch_push=False)
        args.update(bad)
        with pytest.raises(Exception):
            _svc("create_notification")(**args)
        assert not Notification.objects.filter(recipient=user).exists()


# ======================================================================= Web Push
class TestPushDelivery:
    def _status(self, n):
        return _val(refresh(n).push_status)

    def test_skipped_when_vapid_not_configured(self, push_off):
        user = new_user()
        _sub(user)
        n = notify(user)
        _svc("deliver_notification_push")(notification=n)
        assert self._status(n) == "SKIPPED"

    def test_skipped_without_active_subscription(self, push_on):
        n = notify(new_user())
        _svc("deliver_notification_push")(notification=n)
        assert self._status(n) == "SKIPPED" and push_on.calls == []

    def test_skipped_when_only_inactive_subscription(self, push_on):
        user = new_user()
        sub = _sub(user)
        PushSubscription.objects.filter(pk=sub.pk).update(is_active=False)
        n = notify(user)
        _svc("deliver_notification_push")(notification=n)
        assert self._status(n) == "SKIPPED"

    def test_sent_success(self, push_on):
        user = new_user()
        sub = _sub(user)
        n = notify(user)
        _svc("deliver_notification_push")(notification=n)
        refresh(n), refresh(sub)
        assert _val(n.push_status) == "SENT" and n.push_sent_at is not None
        assert n.push_attempts == 1 and sub.last_used_at is not None and sub.is_active
        assert len(push_on.calls) == 1

    def test_gone_deactivates_subscription(self, push_on):
        def behaviour(i):
            raise PushDeliveryError("gone", gone=True)
        push_on.behaviour = behaviour
        user = new_user()
        sub = _sub(user)
        n = notify(user)
        _svc("deliver_notification_push")(notification=n)  # aucune exception
        assert refresh(sub).is_active is False and self._status(n) == "FAILED"

    @pytest.mark.parametrize("exc", [
        lambda: PushDeliveryError("temporary", gone=False), lambda: RuntimeError("boom")])
    def test_transient_error_keeps_subscription(self, push_on, exc):
        def behaviour(i):
            raise exc()
        push_on.behaviour = behaviour
        user = new_user()
        sub = _sub(user)
        n = notify(user)
        _svc("deliver_notification_push")(notification=n)
        refresh(n)
        assert _val(n.push_status) == "FAILED" and n.push_last_error
        assert refresh(sub).is_active is True

    def test_retry_until_max_attempts(self, push_on):
        def behaviour(i):
            raise RuntimeError("down")
        push_on.behaviour = behaviour
        user = new_user()
        _sub(user)
        n = notify(user)
        _svc("deliver_notification_push")(notification=n)
        for _ in range(5):
            _svc("process_pending_push_notifications")(batch_size=50)
        assert len(push_on.calls) == 3 and refresh(n).push_attempts == 3
        assert self._status(n) == "FAILED"

    def test_retry_recovers(self, push_on):
        def behaviour(i):
            if i == 1:
                raise RuntimeError("blip")
        push_on.behaviour = behaviour
        user = new_user()
        _sub(user)
        n = notify(user)
        _svc("deliver_notification_push")(notification=n)
        assert self._status(n) == "FAILED"
        _svc("process_pending_push_notifications")(batch_size=50)
        refresh(n)
        assert _val(n.push_status) == "SENT" and n.push_attempts == 2

    def test_process_pending_handles_pending(self, push_on):
        user = new_user()
        _sub(user)
        n = notify(user)
        _svc("process_pending_push_notifications")(batch_size=10)
        assert self._status(n) == "SENT"

    def test_sent_and_skipped_never_resent(self, push_on):
        user = new_user()
        _sub(user)
        sent = notify(user)
        _svc("deliver_notification_push")(notification=sent)
        skipped = notify(new_user())
        _svc("deliver_notification_push")(notification=skipped)
        calls = len(push_on.calls)
        _svc("deliver_notification_push")(notification=sent)
        _svc("process_pending_push_notifications")(batch_size=50)
        assert len(push_on.calls) == calls
        assert (self._status(sent), self._status(skipped)) == ("SENT", "SKIPPED")
        assert refresh(sent).push_attempts == 1

    def test_batch_size_respected(self, push_on):
        user = new_user()
        _sub(user)
        ns = [notify(user) for _ in range(4)]
        _svc("process_pending_push_notifications")(batch_size=2)
        assert len(push_on.calls) <= 2
        assert sum(1 for n in ns if self._status(n) == "SENT") <= 2


# ===================================================== subscriptions & lecture
class TestSubscriptionServices:
    @pytest.mark.parametrize("endpoint", [
        "http://push.example.com/x", "javascript:alert(1)", "not a url", "", "file:///etc/passwd"])
    def test_register_rejects_bad_endpoint(self, endpoint):
        with pytest.raises(Exception):
            _svc("register_push_subscription")(user=new_user(), endpoint=endpoint,
                                               p256dh="k", auth="a")
        assert PushSubscription.objects.count() == 0

    @pytest.mark.parametrize("keys", [{"p256dh": ""}, {"auth": ""}, {"p256dh": "  "}])
    def test_register_rejects_blank_keys(self, keys):
        args = dict(user=new_user(), endpoint=f"https://p.example.com/{uniq()}",
                    p256dh="k", auth="a")
        args.update(keys)
        with pytest.raises(Exception):
            _svc("register_push_subscription")(**args)
        assert PushSubscription.objects.count() == 0

    def test_upsert_reactivates_and_updates_keys(self):
        user = new_user()
        ep = f"https://push.example.com/{uniq()}"
        s1 = unwrap(_svc("register_push_subscription")(user=user, endpoint=ep, p256dh="k1",
                                                        auth="a1"))
        PushSubscription.objects.filter(pk=s1.pk).update(is_active=False)
        s2 = unwrap(_svc("register_push_subscription")(user=user, endpoint=ep, p256dh="k2",
                                                        auth="a2", user_agent="UA"))
        refresh(s2)
        assert s1.pk == s2.pk and s2.is_active and (s2.p256dh, s2.auth) == ("k2", "a2")
        assert PushSubscription.objects.filter(endpoint=ep).count() == 1

    def test_delete_own(self):
        user = new_user()
        sub = _sub(user)
        _svc("delete_push_subscription")(user=user, subscription_id=sub.pk)
        assert not PushSubscription.objects.filter(pk=sub.pk).exists()

    def test_delete_foreign_or_unknown_is_404(self):
        NotFound = _sym("NotFoundDomainError")
        owner, other = new_user(), new_user()
        sub = _sub(owner)
        with pytest.raises(NotFound):
            _svc("delete_push_subscription")(user=other, subscription_id=sub.pk)
        with pytest.raises(NotFound):
            _svc("delete_push_subscription")(user=other, subscription_id=987654321)
        assert PushSubscription.objects.filter(pk=sub.pk).exists()

    def test_mark_read_idempotent_keeps_read_at(self):
        user = new_user()
        n = notify(user)
        _svc("mark_notification_read")(notification_id=n.pk, user=user)
        first = refresh(n).read_at
        assert refresh(n).is_read and first is not None
        _svc("mark_notification_read")(notification_id=n.pk, user=user)
        assert refresh(n).read_at == first

    def test_mark_read_foreign_404(self):
        NotFound = _sym("NotFoundDomainError")
        n = notify(new_user())
        with pytest.raises(NotFound):
            _svc("mark_notification_read")(notification_id=n.pk, user=new_user())
        assert refresh(n).is_read is False

    def test_mark_all_read_exact_count_and_isolation(self):
        a, b = new_user(), new_user()
        for _ in range(3):
            notify(a)
        for _ in range(2):
            notify(b)
        assert _svc("mark_all_notifications_read")(user=a) == 3
        assert Notification.objects.filter(recipient=a, is_read=False).count() == 0
        assert Notification.objects.filter(recipient=b, is_read=False).count() == 2
        assert _svc("mark_all_notifications_read")(user=a) == 0


# ============================================ notifications du cycle de vie commande
class TestOrderLifecycleNotifications:
    def test_create_order(self, push_off):
        w = make_world()
        order = place_order(w.customer, w.offer)
        mgr = notifs(w.manager, "ORDER_CREATED", order)
        cus = notifs(w.customer, "ORDER_CREATED", order)
        assert mgr.count() == 1 and cus.count() == 1
        assert mgr.first().dedup_key != cus.first().dedup_key

    def test_accept_order_contains_deadline(self, push_off):
        w = make_world()
        order = place_order(w.customer, w.offer)
        accept(order, w.manager)
        n = notifs(w.customer, "ORDER_CONFIRMED", order).get()
        assert "pickup_deadline_at" in n.data and n.data["pickup_deadline_at"]

    def test_refuse_order_contains_reason(self, push_off):
        w = make_world()
        order = place_order(w.customer, w.offer)
        reason = uniq("motif")
        order_action("refuse_order", order, w.manager, reason=reason, refusal_reason=reason,
                     motif=reason)
        n = notifs(w.customer, "ORDER_REFUSED", order).get()
        assert reason in n.body or reason in str(n.data)

    def test_cancel_by_customer_notifies_manager(self, push_off):
        w = make_world()
        order = place_order(w.customer, w.offer)
        order_action("cancel_order_by_customer", order, w.customer)
        assert notifs(w.manager, "ORDER_CANCELLED", order).count() == 1

    def test_cancel_non_conformity_notifies_customer(self, push_off):
        w = make_world()
        order = place_order(w.customer, w.offer)
        accept(order, w.manager)
        reason = uniq("nonconf")
        order_action("cancel_order_non_conformity", order, w.manager, reason=reason,
                     non_conformity_reason=reason, motif=reason)
        n = notifs(w.customer, "ORDER_CANCELLED", order).get()
        assert reason in n.body or reason in str(n.data)

    def test_complete_pickup_notifies_customer(self, push_off):
        w = make_world()
        order = place_order(w.customer, w.offer)
        accept(order, w.manager)
        code = getattr(refresh(order), "pickup_code", None)
        order_action(
            "complete_pickup", order, w.manager, payment_method="CASH", pickup_code=code, code=code
        )
        assert notifs(w.customer, "ORDER_PICKED_UP", order).count() == 1

    def test_expired_pending_notifies_both(self, push_off):
        w = make_world()
        order = overdue_pending(w)
        expire()
        assert notifs(w.customer, "ORDER_EXPIRED_NO_RESPONSE", order).count() == 1
        assert notifs(w.manager, "ORDER_EXPIRED_NO_RESPONSE", order).count() == 1

    def test_expired_confirmed_notifies_both(self, push_off):
        w = make_world()
        order = overdue_confirmed(w)
        expire()
        assert notifs(w.customer, "ORDER_EXPIRED_NO_PICKUP", order).count() == 1
        assert notifs(w.manager, "ORDER_EXPIRED_NO_PICKUP", order).count() == 1


# ======================================== panne Web Push != panne métier (rollback)
@pytest.fixture
def push_broken(push_on):
    def behaviour(i):
        raise RuntimeError("push provider down")
    push_on.behaviour = behaviour
    return push_on


class TestPushOutageNeverBreaksBusiness:
    def _with_subs(self, w):
        _sub(w.customer)
        _sub(w.manager)

    def test_create_and_accept(self, push_broken, django_capture_on_commit_callbacks):
        w = make_world()
        self._with_subs(w)
        with django_capture_on_commit_callbacks(execute=True):
            order = place_order(w.customer, w.offer)
        assert status_of(order) == "PENDING"
        with django_capture_on_commit_callbacks(execute=True):
            accept(order, w.manager)
        assert status_of(order) == "CONFIRMED"
        _svc("process_pending_push_notifications")(batch_size=50)  # ne lève pas

    def test_pickup(self, push_broken, django_capture_on_commit_callbacks):
        w = make_world()
        self._with_subs(w)
        order = place_order(w.customer, w.offer)
        accept(order, w.manager)
        code = getattr(refresh(order), "pickup_code", None)
        with django_capture_on_commit_callbacks(execute=True):
            order_action(
                "complete_pickup",
                order,
                w.manager,
                payment_method="CASH",
                pickup_code=code,
                code=code,
            )
        assert status_of(order) == "PICKED_UP"

    def test_expiration(self, push_broken, django_capture_on_commit_callbacks):
        w = make_world()
        self._with_subs(w)
        o1, o2 = overdue_pending(w), overdue_confirmed(w, customer=new_user())
        with django_capture_on_commit_callbacks(execute=True):
            res = expire()
        assert (status_of(o1), status_of(o2)) == ("EXPIRED", "EXPIRED")
        assert res["total_expired"] == 2
        assert reserved(w) == 0
