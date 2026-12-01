"""Tests d'intégration boîte noire — Upload & optimisation WebP d'images produits (Jalon 5).

Endpoint : POST /api/v1/catalog/products/{product_id}/image/ (multipart, champ ``image``)
"""
from __future__ import annotations

import importlib
import inspect
import io
import uuid

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image
from rest_framework.test import APIClient

from tests.factories_catalog import make_brand, make_product
from tests.helpers import assert_unified_error, create_user

pytestmark = pytest.mark.django_db

UNKNOWN_UUID = "00000000-0000-0000-0000-000000000000"
CATALOG_LIST_URL = "/api/v1/catalog/products/"
MAX_DIMENSION = 1200


def _import_attr(name, *modules):
    """Importe ``name`` depuis le premier module qui l'expose."""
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
AuditLog = _import_attr("AuditLog", "apps.audit.models", "apps.core.models", "apps.accounts.models")
ForbiddenDomainError = _import_attr(
    "ForbiddenDomainError",
    "apps.core.exceptions",
    "apps.core.errors",
    "apps.catalog.services",
)
try:
    MAX_PRODUCT_IMAGE_BYTES = _import_attr(
        "MAX_PRODUCT_IMAGE_BYTES", "apps.catalog.services", "apps.catalog.constants", "apps.catalog.validators"
    )
except ImportError:  # valeur du contrat : 2 Mo
    MAX_PRODUCT_IMAGE_BYTES = 2 * 1024 * 1024


# --------------------------------------------------------------------------- #
# Outils
# --------------------------------------------------------------------------- #
@pytest.fixture(autouse=True)
def _media_root(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)


def image_bytes(fmt="PNG", size=(64, 64), color=(200, 30, 30)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format=fmt)
    return buf.getvalue()


def upload_url(product_id):
    return f"/api/v1/catalog/products/{product_id}/image/"


def post_image(client, product_id, content, name="photo.png", content_type="image/png"):
    f = SimpleUploadedFile(name, content, content_type=content_type)
    return client.post(upload_url(product_id), {"image": f}, format="multipart")


def stored_files(tmp_path):
    return sorted(p for p in tmp_path.rglob("*") if p.is_file())


def extract_image_url(resp):
    data = resp.json()
    url = data.get("image_url")
    if url is None and isinstance(data.get("product"), dict):
        url = data["product"].get("image_url")
    return url


@pytest.fixture
def admin():
    return create_user(role=UserRole.ADMIN, is_staff=True)


@pytest.fixture
def admin_client(admin):
    c = APIClient()
    c.force_authenticate(user=admin)
    return c


@pytest.fixture
def product():
    return make_product(brand=make_brand())


# --------------------------------------------------------------------------- #
# Autorisations
# --------------------------------------------------------------------------- #
def test_anonymous_gets_401(product):
    resp = post_image(APIClient(), product.pk, image_bytes())

    assert_unified_error(resp, status=401)


@pytest.mark.parametrize("role_name", ["CUSTOMER", "DEPOT_MANAGER"])
def test_non_admin_roles_get_403(product, tmp_path, role_name):
    user = create_user(role=getattr(UserRole, role_name))
    c = APIClient()
    c.force_authenticate(user=user)

    resp = post_image(c, product.pk, image_bytes())

    assert_unified_error(resp, status=403)
    assert stored_files(tmp_path) == []


def test_admin_on_unknown_product_gets_404(admin_client, tmp_path):
    resp = post_image(admin_client, UNKNOWN_UUID, image_bytes())

    assert_unified_error(resp, status=404)
    assert stored_files(tmp_path) == []


# --------------------------------------------------------------------------- #
# Cas nominaux
# --------------------------------------------------------------------------- #
def test_png_upload_is_converted_to_real_webp(admin_client, product, tmp_path):
    resp = post_image(admin_client, product.pk, image_bytes("PNG"))

    assert resp.status_code == 200
    assert resp["Cache-Control"] == "no-store"
    url = extract_image_url(resp)
    assert url and url.endswith(".webp")
    files = stored_files(tmp_path)
    assert len(files) == 1
    assert files[0].suffix == ".webp"
    with Image.open(files[0]) as img:
        img.load()
        assert img.format == "WEBP"


@pytest.mark.parametrize(
    "fmt, name, content_type",
    [
        ("JPEG", "photo.jpg", "image/jpeg"),
        ("WEBP", "photo.webp", "image/webp"),
    ],
)
def test_jpeg_and_webp_are_stored_as_webp_with_uuid_name(admin_client, product, tmp_path, fmt, name, content_type):
    resp = post_image(admin_client, product.pk, image_bytes(fmt), name=name, content_type=content_type)

    assert resp.status_code == 200
    url = extract_image_url(resp)
    assert url.endswith(".webp")
    files = stored_files(tmp_path)
    assert len(files) == 1
    with Image.open(files[0]) as img:
        assert img.format == "WEBP"
    assert str(uuid.UUID(files[0].stem)) == files[0].stem  # nom = UUID


def test_malicious_original_filename_is_never_used(admin_client, product, tmp_path):
    resp = post_image(
        admin_client, product.pk, image_bytes("JPEG"), name="../../evil.jpg", content_type="image/jpeg"
    )

    assert resp.status_code == 200
    assert "evil" not in extract_image_url(resp)
    files = stored_files(tmp_path)
    assert len(files) == 1
    assert "evil" not in files[0].name
    uuid.UUID(files[0].stem)
    # aucune évasion hors de MEDIA_ROOT
    assert not (tmp_path.parent / "evil.jpg").exists()
    assert not (tmp_path.parent.parent / "evil.jpg").exists()


@pytest.mark.parametrize("size", [(2400, 1800), (1800, 2400)], ids=["paysage", "portrait"])
def test_large_image_is_downscaled_preserving_ratio(admin_client, product, tmp_path, size):
    resp = post_image(admin_client, product.pk, image_bytes("PNG", size=size))

    assert resp.status_code == 200
    files = stored_files(tmp_path)
    assert len(files) == 1
    with Image.open(files[0]) as img:
        width, height = img.size
    assert max(width, height) <= MAX_DIMENSION
    assert abs((width / height) - (size[0] / size[1])) < 0.01


def test_upload_creates_audit_log(admin_client, admin, product):
    before = AuditLog.objects.filter(action="PRODUCT_IMAGE_UPDATED").count()

    resp = post_image(admin_client, product.pk, image_bytes())

    assert resp.status_code == 200
    logs = AuditLog.objects.filter(action="PRODUCT_IMAGE_UPDATED")
    assert logs.count() == before + 1
    log = logs.order_by("-pk").first()
    assert log.resource_type == "Product"
    assert log.actor == admin


def test_catalog_list_exposes_new_webp_image_url(admin_client, product):
    resp = post_image(admin_client, product.pk, image_bytes())
    assert resp.status_code == 200

    listing = APIClient().get(CATALOG_LIST_URL)

    assert listing.status_code == 200
    data = listing.json()
    items = data["results"] if isinstance(data, dict) and "results" in data else data
    match = [item for item in items if str(item.get("id")) == str(product.pk)]
    assert match, "Le produit doit apparaître dans le catalogue (produit publié)"
    assert match[0]["image_url"].endswith(".webp")


def test_replacing_image_creates_new_file_and_deletes_old_after_commit(
    admin_client, product, tmp_path, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        first = post_image(admin_client, product.pk, image_bytes("PNG", color=(10, 10, 200)))
    assert first.status_code == 200
    first_files = stored_files(tmp_path)
    assert len(first_files) == 1

    with django_capture_on_commit_callbacks(execute=True):
        second = post_image(admin_client, product.pk, image_bytes("PNG", color=(10, 200, 10)))
    assert second.status_code == 200

    second_files = stored_files(tmp_path)
    assert len(second_files) == 1
    assert second_files[0] != first_files[0]
    assert not first_files[0].exists()
    assert extract_image_url(first) != extract_image_url(second)


# --------------------------------------------------------------------------- #
# Rejets stricts
# --------------------------------------------------------------------------- #
def test_missing_file_returns_400(admin_client, product, tmp_path):
    resp = admin_client.post(upload_url(product.pk), {}, format="multipart")

    assert_unified_error(resp, status=400)
    assert stored_files(tmp_path) == []


def test_empty_file_returns_400(admin_client, product, tmp_path):
    resp = post_image(admin_client, product.pk, b"")

    assert_unified_error(resp, status=400)
    assert stored_files(tmp_path) == []


def test_file_over_2mb_returns_image_too_large(admin_client, product, tmp_path):
    base = image_bytes("PNG")
    content = base + b"\x00" * (MAX_PRODUCT_IMAGE_BYTES + 1 - len(base))
    assert len(content) == MAX_PRODUCT_IMAGE_BYTES + 1

    resp = post_image(admin_client, product.pk, content)

    assert_unified_error(resp, status=400, code="IMAGE_TOO_LARGE")
    assert stored_files(tmp_path) == []


@pytest.mark.parametrize(
    "name, content, content_type",
    [
        pytest.param("note.png", b"just some text", "image/png", id="texte-png"),
        pytest.param("page.jpg", b"<html><script>alert(1)</script></html>", "image/jpeg", id="html-jpg"),
        pytest.param("doc.png", b"%PDF-1.4\n1 0 obj<<>>endobj\n%%EOF", "image/png", id="pdf-png"),
        pytest.param("run.jpg", b"#!/bin/sh\nrm -rf /\n", "image/jpeg", id="script-jpg"),
        pytest.param("trunc.png", b"\x89PNG\r\n\x1a\n" + b"garbage", "image/png", id="png-tronque"),
    ],
)
def test_fake_image_bytes_are_rejected(admin_client, product, tmp_path, name, content, content_type):
    resp = post_image(admin_client, product.pk, content, name=name, content_type=content_type)

    assert_unified_error(resp, status=400)
    assert resp.json()["code"] in ("INVALID_IMAGE", "INVALID_IMAGE_TYPE")
    assert stored_files(tmp_path) == []


def test_svg_is_rejected(admin_client, product, tmp_path):
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'

    resp = post_image(admin_client, product.pk, svg, name="logo.svg", content_type="image/svg+xml")

    assert_unified_error(resp, status=400, code="INVALID_IMAGE_TYPE")
    assert stored_files(tmp_path) == []


def test_valid_gif_is_rejected(admin_client, product, tmp_path):
    resp = post_image(admin_client, product.pk, image_bytes("GIF"), name="anim.gif", content_type="image/gif")

    assert_unified_error(resp, status=400, code="INVALID_IMAGE_TYPE")
    assert stored_files(tmp_path) == []


# --------------------------------------------------------------------------- #
# Service : attach_product_image (test unitaire direct)
# --------------------------------------------------------------------------- #
def _call_attach(actor, product, upload):
    attach_product_image = _import_attr("attach_product_image", "apps.catalog.services")
    kwargs = {}
    for name in inspect.signature(attach_product_image).parameters:
        lname = name.lower()
        if "actor" in lname or lname in ("user", "admin"):
            kwargs[name] = actor
        elif "product" in lname:
            kwargs[name] = product.pk if lname.endswith("_id") else product
        elif any(k in lname for k in ("image", "file", "upload")):
            kwargs[name] = upload
    return attach_product_image(**kwargs)


@pytest.mark.parametrize("role_name", ["CUSTOMER", "DEPOT_MANAGER"])
def test_attach_product_image_refuses_non_admin_actor(product, tmp_path, role_name):
    actor = create_user(role=getattr(UserRole, role_name))
    upload = SimpleUploadedFile("photo.png", image_bytes(), content_type="image/png")

    with pytest.raises(ForbiddenDomainError) as excinfo:
        _call_attach(actor, product, upload)

    exc = excinfo.value
    assert "ADMIN_ROLE_REQUIRED" in f"{getattr(exc, 'code', '')} {exc}"
    assert stored_files(tmp_path) == []
