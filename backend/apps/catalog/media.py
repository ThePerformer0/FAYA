"""Validation stricte (MIME, taille, pixels, anti-bombe) et optimisation WebP des images produits."""

from __future__ import annotations

import io
import uuid

from django.core.files.base import ContentFile
from PIL import Image, ImageOps, UnidentifiedImageError

from apps.core.exceptions import ValidationDomainError

MAX_PRODUCT_IMAGE_BYTES = 2 * 1024 * 1024  # 2 Mo
ALLOWED_IMAGE_FORMATS = frozenset({"JPEG", "PNG", "WEBP"})
ALLOWED_IMAGE_CONTENT_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})
MAX_IMAGE_DIMENSION = 1200
MAX_IMAGE_PIXELS = 16_000_000
WEBP_QUALITY = 82


def _read_bounded_bytes(uploaded_file) -> bytes:
    if uploaded_file is None:
        raise ValidationDomainError(
            "Le fichier image est obligatoire.",
            code="INVALID_IMAGE",
            details={"image": ["Aucun fichier fourni."]},
        )

    declared_size = getattr(uploaded_file, "size", None)
    if declared_size is not None and declared_size > MAX_PRODUCT_IMAGE_BYTES:
        raise ValidationDomainError(
            "L'image dépasse la taille maximale autorisée (2 Mo).",
            code="IMAGE_TOO_LARGE",
            details={"image": ["Taille maximale autorisée : 2 Mo."]},
        )

    if hasattr(uploaded_file, "seek"):
        uploaded_file.seek(0)
    raw = uploaded_file.read(MAX_PRODUCT_IMAGE_BYTES + 1)
    if not raw:
        raise ValidationDomainError(
            "Le fichier image est vide.",
            code="INVALID_IMAGE",
            details={"image": ["Le fichier ne peut pas être vide."]},
        )
    if len(raw) > MAX_PRODUCT_IMAGE_BYTES:
        raise ValidationDomainError(
            "L'image dépasse la taille maximale autorisée (2 Mo).",
            code="IMAGE_TOO_LARGE",
            details={"image": ["Taille maximale autorisée : 2 Mo."]},
        )
    return raw


def validate_and_optimize_product_image(uploaded_file) -> ContentFile:
    """Valide les octets réels d'une image (JPEG/PNG/WEBP <= 2 Mo), supprime les métadonnées et convertit en WebP."""
    raw = _read_bounded_bytes(uploaded_file)

    declared_ct = (getattr(uploaded_file, "content_type", "") or "").split(";")[0].strip().lower()
    if declared_ct and declared_ct not in ALLOWED_IMAGE_CONTENT_TYPES:
        raise ValidationDomainError(
            "Format de fichier non autorisé. Formats acceptés : JPEG, PNG ou WebP.",
            code="INVALID_IMAGE_TYPE",
            details={"image": ["Formats acceptés : image/jpeg, image/png, image/webp."]},
        )

    previous_max_pixels = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        try:
            with Image.open(io.BytesIO(raw)) as probe:
                detected_format = (probe.format or "").upper()
                probe.verify()
        except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as exc:
            raise ValidationDomainError(
                "Le fichier envoyé n'est pas une image valide.",
                code="INVALID_IMAGE",
                details={"image": ["Image corrompue ou format non reconnu."]},
            ) from exc

        if detected_format not in ALLOWED_IMAGE_FORMATS:
            raise ValidationDomainError(
                "Format d'image non pris en charge. Utilisez JPEG, PNG ou WebP.",
                code="INVALID_IMAGE_TYPE",
                details={"image": [f"Format {detected_format or 'inconnu'} non autorisé."]},
            )

        try:
            with Image.open(io.BytesIO(raw)) as img:
                img = ImageOps.exif_transpose(img)
                if img.width <= 0 or img.height <= 0 or (img.width * img.height) > MAX_IMAGE_PIXELS:
                    raise ValidationDomainError(
                        "Dimensions d'image invalides.",
                        code="INVALID_IMAGE",
                        details={"image": ["Dimensions hors limites."]},
                    )

                if img.width > MAX_IMAGE_DIMENSION or img.height > MAX_IMAGE_DIMENSION:
                    img.thumbnail(
                        (MAX_IMAGE_DIMENSION, MAX_IMAGE_DIMENSION),
                        Image.Resampling.LANCZOS,
                    )

                if img.mode not in ("RGB", "RGBA"):
                    img = img.convert("RGBA" if "A" in img.getbands() else "RGB")

                out = io.BytesIO()
                img.save(out, format="WEBP", quality=WEBP_QUALITY, method=4)
                optimized_bytes = out.getvalue()
        except ValidationDomainError:
            raise
        except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as exc:
            raise ValidationDomainError(
                "Impossible de traiter cette image.",
                code="INVALID_IMAGE",
                details={"image": ["Échec de décodage de l'image."]},
            ) from exc
    finally:
        Image.MAX_IMAGE_PIXELS = previous_max_pixels

    return ContentFile(optimized_bytes, name=f"{uuid.uuid4()}.webp")
