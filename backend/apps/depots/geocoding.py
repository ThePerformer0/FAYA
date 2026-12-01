"""Façade de géocodage d'adresses (Photon / Nominatim) avec cache et dégradation gracieuse."""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.conf import settings
from django.core.cache import cache

from apps.core.exceptions import DomainError, ValidationDomainError

logger = logging.getLogger(__name__)

MIN_QUERY_LENGTH = 3
MAX_QUERY_LENGTH = 200
MAX_LIMIT = 10
DEFAULT_LIMIT = 5
DEFAULT_CACHE_TTL_SECONDS = 86400  # 24 h
DEFAULT_TIMEOUT_SECONDS = 4.0
DEFAULT_PHOTON_URL = "https://photon.komoot.io/api/"
DEFAULT_USER_AGENT = "FayaPWA/1.0 (+https://faya.cm)"


class GeocodingProviderUnavailableError(DomainError):
    """Erreur 503 propre lorsque le fournisseur de géocodage externe est indisponible."""

    default_status_code = 503
    default_code = "GEOCODING_UNAVAILABLE"
    default_message = (
        "La recherche d'adresse est temporairement indisponible. "
        "Vous pouvez toujours rechercher un dépôt par son nom, son quartier ou votre position GPS."
    )

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(
            message=message or self.default_message,
            code=code or self.default_code,
            status_code=self.default_status_code,
            details=details,
        )


def _normalize_query(raw_query: str) -> str:
    return " ".join((raw_query or "").strip().lower().split())


def _cache_key(normalized_query: str, limit: int) -> str:
    digest = hashlib.sha256(f"{normalized_query}|{limit}".encode()).hexdigest()
    return f"geo:geocode:v1:{digest}"


def _parse_photon_payload(payload: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    features = payload.get("features")
    if not isinstance(features, list):
        return []

    results: list[dict[str, Any]] = []
    for feat in features:
        if not isinstance(feat, dict):
            continue
        geom = feat.get("geometry") or {}
        coords = geom.get("coordinates")
        if not isinstance(coords, list) or len(coords) < 2:
            continue
        try:
            lng = float(coords[0])
            lat = float(coords[1])
        except (TypeError, ValueError):
            continue
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0):
            continue

        props = feat.get("properties") or {}
        parts = [
            props.get("name"),
            props.get("street"),
            props.get("district"),
            props.get("city") or props.get("county"),
            props.get("state"),
            props.get("country"),
        ]
        unique_parts: list[str] = []
        for part in parts:
            if isinstance(part, str):
                cleaned = part.strip()
                if cleaned and cleaned not in unique_parts:
                    unique_parts.append(cleaned)
        label = ", ".join(unique_parts) or f"{lat:.5f}, {lng:.5f}"

        results.append(
            {
                "label": label[:255],
                "city": str(props.get("city") or props.get("county") or "").strip()[:100],
                "country": str(props.get("country") or "").strip()[:100],
                "latitude": round(lat, 6),
                "longitude": round(lng, 6),
            }
        )
        if len(results) >= limit:
            break
    return results


def _parse_nominatim_payload(payload: list[Any], limit: int) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        try:
            lat = float(item["lat"])
            lng = float(item["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0):
            continue

        address = item.get("address") if isinstance(item.get("address"), dict) else {}
        label = str(item.get("display_name") or "").strip() or f"{lat:.5f}, {lng:.5f}"
        city = str(
            address.get("city")
            or address.get("town")
            or address.get("village")
            or address.get("state")
            or ""
        ).strip()
        country = str(address.get("country") or "").strip()
        results.append(
            {
                "label": label[:255],
                "city": city[:100],
                "country": country[:100],
                "latitude": round(lat, 6),
                "longitude": round(lng, 6),
            }
        )
        if len(results) >= limit:
            break
    return results


def fetch_geocode_from_provider(*, query: str, limit: int) -> list[dict[str, Any]]:
    """Appelle le fournisseur externe (Photon par défaut ou Nominatim) avec timeout strict."""
    provider = getattr(settings, "GEOCODE_PROVIDER", "photon").strip().lower() or "photon"
    base_url = getattr(settings, "GEOCODE_PROVIDER_URL", DEFAULT_PHOTON_URL).strip()
    timeout = float(getattr(settings, "GEOCODE_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS))
    user_agent = getattr(settings, "GEOCODE_USER_AGENT", DEFAULT_USER_AGENT).strip()

    if provider == "nominatim":
        params = {
            "q": query,
            "format": "jsonv2",
            "addressdetails": 1,
            "limit": limit,
            "countrycodes": getattr(settings, "GEOCODE_COUNTRY_CODES", "cm"),
        }
    else:
        # Photon : biais géographique centré sur Douala / Cameroun
        params = {
            "q": query,
            "limit": limit,
            "lat": getattr(settings, "GEOCODE_BIAS_LAT", 4.0511),
            "lon": getattr(settings, "GEOCODE_BIAS_LNG", 9.7679),
        }

    separator = "&" if "?" in base_url else "?"
    url = f"{base_url}{separator}{urlencode(params)}"
    request = Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": user_agent,
        },
        method="GET",
    )

    try:
        with urlopen(request, timeout=timeout) as resp:  # noqa: S310 - URL configurée par l'administrateur
            status_code = getattr(resp, "status", 200)
            if status_code >= 400:
                raise GeocodingProviderUnavailableError()
            raw_body = resp.read()
    except GeocodingProviderUnavailableError:
        raise
    except (HTTPError, URLError, TimeoutError, OSError) as exc:
        logger.warning("Échec du fournisseur de géocodage (%s) : %s", provider, exc)
        raise GeocodingProviderUnavailableError() from exc

    try:
        decoded = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        logger.warning("Réponse JSON invalide du fournisseur de géocodage (%s)", provider)
        raise GeocodingProviderUnavailableError() from exc

    if isinstance(decoded, dict):
        return _parse_photon_payload(decoded, limit)
    if isinstance(decoded, list):
        return _parse_nominatim_payload(decoded, limit)
    raise GeocodingProviderUnavailableError()


def geocode_address(*, query: str, limit: int = DEFAULT_LIMIT) -> dict[str, Any]:
    """Résout une adresse saisie en coordonnées GPS (avec cache 24 h et erreurs maîtrisées)."""
    clean_query = (query or "").strip()
    if len(clean_query) < MIN_QUERY_LENGTH or len(clean_query) > MAX_QUERY_LENGTH:
        raise ValidationDomainError(
            f"La recherche d'adresse doit contenir entre {MIN_QUERY_LENGTH} et {MAX_QUERY_LENGTH} caractères.",
            details={"q": [f"Longueur requise : {MIN_QUERY_LENGTH} à {MAX_QUERY_LENGTH} caractères."]},
        )
    if any(ord(ch) < 32 for ch in clean_query):
        raise ValidationDomainError(
            "La recherche d'adresse contient des caractères invalides.",
            details={"q": ["Caractères de contrôle interdits."]},
        )
    if isinstance(limit, bool) or not isinstance(limit, int) or not (1 <= limit <= MAX_LIMIT):
        raise ValidationDomainError(
            f"Le paramètre limit doit être un entier compris entre 1 et {MAX_LIMIT}.",
            details={"limit": [f"Doit être compris entre 1 et {MAX_LIMIT}."]},
        )

    provider = getattr(settings, "GEOCODE_PROVIDER", "photon").strip().lower() or "photon"
    normalized = _normalize_query(clean_query)
    key = _cache_key(normalized, limit)
    cached_results = cache.get(key)
    if cached_results is not None:
        return {
            "query": clean_query,
            "provider": provider,
            "cached": True,
            "results": cached_results,
        }

    try:
        results = fetch_geocode_from_provider(query=clean_query, limit=limit)
    except Exception as exc:  # noqa: BLE001 - ne jamais laisser fuiter une erreur ou URL interne
        logger.warning("Indisponibilité du fournisseur de géocodage (%s) : %s", provider, exc)
        raise GeocodingProviderUnavailableError() from exc

    ttl = int(getattr(settings, "GEOCODE_CACHE_TTL_SECONDS", DEFAULT_CACHE_TTL_SECONDS))
    cache.set(key, results, timeout=ttl)

    return {
        "query": clean_query,
        "provider": provider,
        "cached": False,
        "results": results,
    }
