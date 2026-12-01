"""Tests d'intégration boîte noire — Façade de géocodage (Backend Jalon 5).

Endpoint : GET /api/v1/geo/geocode/?q=<str>&limit=<int>

Aucun appel réseau réel : ``fetch_geocode_from_provider`` ou ``urlopen`` sont
systématiquement monkeypatchés.

Hypothèse unique sur le code interne : ``fetch_geocode_from_provider`` renvoie
une liste de dicts ``{"label", "city", "country", "latitude", "longitude"}``.
Si le contrat interne diffère, ajuster uniquement ``FAKE_RESULTS`` /
``FetchRecorder.__call__``.
"""
from __future__ import annotations

import copy
import json
import urllib.error

import pytest
from rest_framework.test import APIClient

from apps.depots import geocoding
from apps.depots.geocoding import GeocodingProviderUnavailableError
from tests.factories_depots import make_depot
from tests.helpers import assert_unified_error

pytestmark = pytest.mark.django_db

GEOCODE_URL = "/api/v1/geo/geocode/"
DEPOTS_URL = "/api/v1/depots/"
GEOCODE_QUOTA = 30  # requêtes/minute/IP autorisées (scope "geo_geocode")

FAKE_RESULTS = [
    {
        "label": "Akwa, Douala, Cameroun",
        "city": "Douala",
        "country": "Cameroun",
        "latitude": 4.0511,
        "longitude": 9.7085,
    },
    {
        "label": "Akwa Nord, Douala, Cameroun",
        "city": "Douala",
        "country": "Cameroun",
        "latitude": 4.0612,
        "longitude": 9.7186,
    },
]


# --------------------------------------------------------------------------- #
# Outils de test
# --------------------------------------------------------------------------- #
class FetchRecorder:
    """Double de ``fetch_geocode_from_provider`` qui compte les appels.

    ``outcomes`` : liste de résultats successifs (liste de dicts) ou
    d'exceptions (classe/instance) ; le dernier élément est répété.
    """

    def __init__(self, outcomes=None):
        self.outcomes = list(outcomes) if outcomes else [FAKE_RESULTS]
        self.calls = []

    @property
    def call_count(self):
        return len(self.calls)

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        index = min(len(self.calls) - 1, len(self.outcomes) - 1)
        outcome = self.outcomes[index]
        if isinstance(outcome, BaseException) or (
            isinstance(outcome, type) and issubclass(outcome, BaseException)
        ):
            raise outcome
        return copy.deepcopy(outcome)


@pytest.fixture
def install_fetch(monkeypatch):
    def _install(outcomes=None):
        recorder = FetchRecorder(outcomes)
        monkeypatch.setattr(geocoding, "fetch_geocode_from_provider", recorder)
        return recorder

    return _install


@pytest.fixture
def client():
    return APIClient()


def _assert_no_leak(resp, *sentinels):
    text = resp.content.decode("utf-8", errors="replace")
    for sentinel in (*sentinels, "Traceback", 'File "'):
        assert sentinel not in text, f"Fuite détectée dans la réponse : {sentinel!r}"


class _FakeHTTPResponse:
    status = 200

    def __init__(self, payload):
        self._body = json.dumps(payload).encode("utf-8")
        self.headers = {"Content-Type": "application/json"}

    def read(self, *args, **kwargs):
        return self._body

    def getcode(self):
        return 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


# --------------------------------------------------------------------------- #
# Contrat nominal
# --------------------------------------------------------------------------- #
def test_geocode_is_public_and_returns_expected_shape(client, install_fetch):
    install_fetch()

    resp = client.get(GEOCODE_URL, {"q": "Akwa Douala"})

    assert resp.status_code == 200
    body = resp.json()
    assert set(body) >= {"query", "provider", "cached", "results"}
    assert isinstance(body["query"], str)
    assert isinstance(body["provider"], str) and body["provider"]
    assert body["cached"] is False
    assert isinstance(body["results"], list) and body["results"]
    for item in body["results"]:
        assert set(item) >= {"label", "city", "country", "latitude", "longitude"}


def test_geocode_sets_public_cache_control(client, install_fetch):
    install_fetch()

    resp = client.get(GEOCODE_URL, {"q": "Akwa Douala"})

    assert resp.status_code == 200
    cache_control = resp["Cache-Control"]
    assert "public" in cache_control
    assert "max-age=300" in cache_control


def test_cached_response_also_sets_public_cache_control(client, install_fetch):
    install_fetch()
    client.get(GEOCODE_URL, {"q": "Akwa Douala"})

    resp = client.get(GEOCODE_URL, {"q": "Akwa Douala"})

    assert resp.status_code == 200
    assert "public" in resp["Cache-Control"]
    assert "max-age=300" in resp["Cache-Control"]


@pytest.mark.parametrize("q", ["abc", "a" * 200])
def test_geocode_accepts_boundary_query_lengths(client, install_fetch, q):
    install_fetch()

    resp = client.get(GEOCODE_URL, {"q": q})

    assert resp.status_code == 200


@pytest.mark.parametrize("limit", ["1", "10"])
def test_geocode_accepts_boundary_limits(client, install_fetch, limit):
    install_fetch()

    resp = client.get(GEOCODE_URL, {"q": "Akwa Douala", "limit": limit})

    assert resp.status_code == 200


# --------------------------------------------------------------------------- #
# Validation 400
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "params",
    [
        pytest.param({}, id="q-manquant"),
        pytest.param({"q": ""}, id="q-vide"),
        pytest.param({"q": "   "}, id="q-espaces"),
        pytest.param({"q": "ab"}, id="q-trop-court"),
        pytest.param({"q": "a" * 201}, id="q-trop-long"),
        pytest.param({"q": "Akwa\r\nDouala"}, id="q-crlf"),
        pytest.param({"q": "Akwa\x00"}, id="q-nul"),
    ],
)
def test_geocode_rejects_invalid_q(client, install_fetch, params):
    recorder = install_fetch()

    resp = client.get(GEOCODE_URL, params)

    assert_unified_error(resp, status=400, code="VALIDATION_ERROR")
    assert recorder.call_count == 0


@pytest.mark.parametrize("limit", ["", "0", "-1", "11", "abc"])
def test_geocode_rejects_invalid_limit(client, install_fetch, limit):
    recorder = install_fetch()

    resp = client.get(GEOCODE_URL, {"q": "Akwa Douala", "limit": limit})

    assert_unified_error(resp, status=400, code="VALIDATION_ERROR")
    assert recorder.call_count == 0


# --------------------------------------------------------------------------- #
# Cache
# --------------------------------------------------------------------------- #
def test_first_call_hits_provider_second_identical_call_is_cached(client, install_fetch):
    recorder = install_fetch()

    first = client.get(GEOCODE_URL, {"q": "Akwa Douala"})
    second = client.get(GEOCODE_URL, {"q": "Akwa Douala"})

    assert first.status_code == second.status_code == 200
    assert first.json()["cached"] is False
    assert second.json()["cached"] is True
    assert recorder.call_count == 1
    assert second.json()["results"] == first.json()["results"]


def test_cache_key_is_normalized_for_case_and_spaces(client, install_fetch):
    recorder = install_fetch()

    first = client.get(GEOCODE_URL, {"q": "akwa douala"})
    second = client.get(GEOCODE_URL, {"q": "  AKWA   douala "})

    assert first.status_code == second.status_code == 200
    assert first.json()["cached"] is False
    assert second.json()["cached"] is True
    assert recorder.call_count == 1
    assert second.json()["results"] == first.json()["results"]


def test_different_limit_uses_distinct_cache_key(client, install_fetch):
    recorder = install_fetch()

    first = client.get(GEOCODE_URL, {"q": "Akwa Douala", "limit": "1"})
    second = client.get(GEOCODE_URL, {"q": "Akwa Douala", "limit": "2"})

    assert first.status_code == second.status_code == 200
    assert first.json()["cached"] is False
    assert second.json()["cached"] is False
    assert recorder.call_count == 2


# --------------------------------------------------------------------------- #
# Indisponibilité du fournisseur
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "error",
    [
        GeocodingProviderUnavailableError("http://photon.internal.faya:2322/api?q=Akwa"),
        TimeoutError("http://photon.internal.faya:2322 timed out"),
        RuntimeError("http://photon.internal.faya:2322 exploded"),
    ],
    ids=["provider-unavailable", "timeout", "runtime-error"],
)
def test_provider_failure_returns_503_without_leak(client, install_fetch, error):
    install_fetch([error])

    resp = client.get(GEOCODE_URL, {"q": "Akwa Douala"})

    assert_unified_error(resp, status=503, code="GEOCODING_UNAVAILABLE")
    _assert_no_leak(resp, "photon.internal.faya", "2322")


@pytest.mark.parametrize(
    "error",
    [
        urllib.error.URLError("http://secret-geocoder.internal/api?q=Akwa"),
        TimeoutError("read timed out on 10.1.2.3"),
        OSError("connection reset by 10.1.2.3"),
    ],
    ids=["urlerror", "timeout", "oserror"],
)
def test_urlopen_failure_returns_503_without_leak(client, monkeypatch, error):
    def boom(*args, **kwargs):
        raise error

    monkeypatch.setattr(geocoding, "urlopen", boom)

    resp = client.get(GEOCODE_URL, {"q": "Akwa Douala"})

    assert_unified_error(resp, status=503, code="GEOCODING_UNAVAILABLE")
    _assert_no_leak(resp, "secret-geocoder.internal", "10.1.2.3")


def test_failure_is_not_cached_and_provider_recovery_returns_fresh_200(client, install_fetch):
    recorder = install_fetch([GeocodingProviderUnavailableError("down"), FAKE_RESULTS])

    down = client.get(GEOCODE_URL, {"q": "Akwa Douala"})
    up = client.get(GEOCODE_URL, {"q": "Akwa Douala"})

    assert_unified_error(down, status=503, code="GEOCODING_UNAVAILABLE")
    assert up.status_code == 200
    assert up.json()["cached"] is False
    assert up.json()["results"]
    assert recorder.call_count == 2


def test_depot_search_by_coordinates_still_works_during_geocoding_outage(client, install_fetch):
    install_fetch([GeocodingProviderUnavailableError("down")])
    make_depot()

    geo = client.get(GEOCODE_URL, {"q": "Akwa Douala"})
    depots = client.get(DEPOTS_URL, {"lat": "4.0511", "lng": "9.7085"})

    assert_unified_error(geo, status=503, code="GEOCODING_UNAVAILABLE")
    assert depots.status_code == 200


# --------------------------------------------------------------------------- #
# Parsers Photon / Nominatim (via urlopen factice, sans réseau)
# --------------------------------------------------------------------------- #
def _photon_payload():
    def feature(name, coords):
        return {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": coords},
            "properties": {"name": name, "city": "Douala", "country": "Cameroun"},
        }

    return {
        "type": "FeatureCollection",
        "features": [
            feature("BadLat Place", [9.7, 95.0]),
            feature("BadLon Place", [200.0, 4.0]),
            feature("BadCoords Place", ["x", "y"]),
            {"type": "Feature", "properties": {"name": "NoGeom Place"}},
            feature("Akwa Centre", [9.7085, 4.0511]),
            feature("Akwa Nord", [9.7186, 4.0612]),
            feature("Akwa Sud", [9.7287, 4.0413]),
        ],
    }


def _nominatim_payload():
    def row(name, lat, lon):
        return {
            "display_name": f"{name}, Douala, Cameroun",
            "lat": lat,
            "lon": lon,
            "address": {"city": "Douala", "country": "Cameroun"},
        }

    return [
        row("BadLat Place", "95.0", "9.7"),
        row("BadLon Place", "4.0", "200.0"),
        row("BadCoords Place", "abc", "def"),
        row("Akwa Centre", "4.0511", "9.7085"),
        row("Akwa Nord", "4.0612", "9.7186"),
        row("Akwa Sud", "4.0413", "9.7287"),
    ]


@pytest.fixture
def fake_provider_http(monkeypatch):
    """Remplace ``urlopen`` : sert un payload Photon ou Nominatim selon l'URL."""

    def fake_urlopen(request, *args, **kwargs):
        url = request if isinstance(request, str) else request.full_url
        lowered = url.lower()
        if "nominatim" in lowered or "format=json" in lowered:
            return _FakeHTTPResponse(_nominatim_payload())
        return _FakeHTTPResponse(_photon_payload())

    monkeypatch.setattr(geocoding, "urlopen", fake_urlopen)


def test_provider_parsers_ignore_out_of_bounds_and_invalid_coordinates(client, fake_provider_http):
    resp = client.get(GEOCODE_URL, {"q": "Akwa Douala", "limit": "10"})

    assert resp.status_code == 200
    results = resp.json()["results"]
    labels = " | ".join(item["label"] for item in results)
    assert "BadLat" not in labels
    assert "BadLon" not in labels
    assert "BadCoords" not in labels
    assert "NoGeom" not in labels
    assert len(results) == 3
    for item in results:
        assert -90 <= float(item["latitude"]) <= 90
        assert -180 <= float(item["longitude"]) <= 180


def test_provider_parsers_respect_limit(client, fake_provider_http):
    resp = client.get(GEOCODE_URL, {"q": "Akwa Douala", "limit": "2"})

    assert resp.status_code == 200
    assert len(resp.json()["results"]) == 2


# --------------------------------------------------------------------------- #
# Rate limiting (GeocodeRateThrottle, scope "geo_geocode")
# --------------------------------------------------------------------------- #
def test_geocode_is_rate_limited_per_ip(client, install_fetch):
    install_fetch()

    statuses = [
        client.get(GEOCODE_URL, {"q": "Akwa Douala"}, REMOTE_ADDR="203.0.113.7").status_code
        for _ in range(GEOCODE_QUOTA)
    ]
    assert statuses == [200] * GEOCODE_QUOTA

    resp = client.get(GEOCODE_URL, {"q": "Akwa Douala"}, REMOTE_ADDR="203.0.113.7")

    assert_unified_error(resp, status=429, code="RATE_LIMITED")


def test_rate_limit_is_not_bypassed_by_spoofed_x_forwarded_for(client, install_fetch):
    install_fetch()

    for i in range(GEOCODE_QUOTA):
        resp = client.get(
            GEOCODE_URL,
            {"q": "Akwa Douala"},
            REMOTE_ADDR="203.0.113.8",
            HTTP_X_FORWARDED_FOR=f"198.51.100.{i + 1}",
        )
        assert resp.status_code == 200

    resp = client.get(
        GEOCODE_URL,
        {"q": "Akwa Douala"},
        REMOTE_ADDR="203.0.113.8",
        HTTP_X_FORWARDED_FOR="192.0.2.250",
    )

    assert_unified_error(resp, status=429, code="RATE_LIMITED")
