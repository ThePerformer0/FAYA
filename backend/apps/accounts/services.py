"""Logique métier d'écriture du module accounts (inscription, JWT hybride, suspensions)."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework_simplejwt.exceptions import TokenBackendError, TokenError
from rest_framework_simplejwt.state import token_backend
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts.models import CustomerSuspension, SuspensionReason, User, UserRole
from apps.core.exceptions import (
    AuthenticationDomainError,
    ConflictDomainError,
    ValidationDomainError,
)
from apps.core.models import PlatformSetting
from apps.core.services import record_audit_log

_FORBIDDEN_CONTROL_CHARS = ("\n", "\r", "\t", "\x00")


def _normalize_phone(phone: str) -> str:
    """Valide l'absence de caractères de contrôle avant normalisation."""
    if not isinstance(phone, str) or any(ch in phone for ch in _FORBIDDEN_CONTROL_CHARS):
        raise ValidationDomainError(
            "Le numéro de téléphone est invalide.",
            details={"phone": ["Le numéro de téléphone contient des caractères invalides."]},
        )
    return phone.strip(" ")


def _revoke_all_user_refresh_tokens(user_id) -> None:
    """Révoque toute la famille de refresh tokens d'un utilisateur (détection de rejeu)."""
    with transaction.atomic():
        active_tokens = OutstandingToken.objects.filter(
            user_id=user_id,
            blacklistedtoken__isnull=True,
        )
        BlacklistedToken.objects.bulk_create(
            [BlacklistedToken(token=token) for token in active_tokens],
            ignore_conflicts=True,
        )


def _handle_possible_token_replay(raw_refresh_token: str) -> None:
    """Détecte le rejeu d'un refresh token déjà blacklisté et révoque la famille."""
    try:
        payload = token_backend.decode(raw_refresh_token, verify=True)
    except (TokenBackendError, TokenError):
        return

    jti = payload.get("jti")
    if not jti or payload.get("token_type") != "refresh":
        return

    outstanding = OutstandingToken.objects.filter(jti=jti).first()
    if (
        outstanding is not None
        and outstanding.user_id is not None
        and BlacklistedToken.objects.filter(token=outstanding).exists()
    ):
        _revoke_all_user_refresh_tokens(outstanding.user_id)


@dataclass(frozen=True)
class AuthTokens:
    access_token: str
    refresh_token: str


def register_customer(
    *,
    email: str,
    phone: str,
    full_name: str,
    password: str,
) -> User:
    """Inscrit un nouveau compte client (rôle CUSTOMER forcé côté serveur)."""
    if any(ch in email for ch in _FORBIDDEN_CONTROL_CHARS):
        raise ValidationDomainError(
            "L'adresse e-mail est invalide.",
            details={"email": ["L'adresse e-mail contient des caractères invalides."]},
        )
    normalized_email = email.strip().lower()
    normalized_phone = _normalize_phone(phone)

    if User.objects.filter(email__iexact=normalized_email).exists():
        raise ConflictDomainError(
            "Un compte existe déjà avec cette adresse e-mail.",
            code="EMAIL_ALREADY_EXISTS",
            details={"email": ["Cette adresse e-mail est déjà utilisée."]},
        )

    if User.objects.filter(phone=normalized_phone).exists():
        raise ConflictDomainError(
            "Un compte existe déjà avec ce numéro de téléphone.",
            code="PHONE_ALREADY_EXISTS",
            details={"phone": ["Ce numéro de téléphone est déjà utilisé."]},
        )

    candidate = User(
        email=normalized_email,
        phone=normalized_phone,
        full_name=full_name.strip(),
        role=UserRole.CUSTOMER,
    )
    try:
        candidate.full_clean(exclude=["password"], validate_unique=False)
    except DjangoValidationError as exc:
        raise ValidationDomainError(
            "Les informations d'inscription sont invalides.",
            details=exc.message_dict,
        ) from exc

    try:
        validate_password(password, user=candidate)
    except DjangoValidationError as exc:
        raise ValidationDomainError(
            "Le mot de passe ne respecte pas les exigences de sécurité.",
            details={"password": list(exc.messages)},
        ) from exc

    try:
        return User.objects.create_user(
            email=normalized_email,
            phone=normalized_phone,
            full_name=full_name.strip(),
            password=password,
            role=UserRole.CUSTOMER,
        )
    except DjangoValidationError as exc:
        raise ValidationDomainError(
            "Les informations d'inscription sont invalides.",
            details=exc.message_dict,
        ) from exc
    except IntegrityError as exc:
        if User.objects.filter(email__iexact=normalized_email).exists():
            raise ConflictDomainError(
                "Un compte existe déjà avec cette adresse e-mail.",
                code="EMAIL_ALREADY_EXISTS",
                details={"email": ["Cette adresse e-mail est déjà utilisée."]},
            ) from exc
        if User.objects.filter(phone=normalized_phone).exists():
            raise ConflictDomainError(
                "Un compte existe déjà avec ce numéro de téléphone.",
                code="PHONE_ALREADY_EXISTS",
                details={"phone": ["Ce numéro de téléphone est déjà utilisé."]},
            ) from exc
        raise ConflictDomainError(
            "Un compte avec cet e-mail ou ce téléphone existe déjà.",
            code="ACCOUNT_ALREADY_EXISTS",
        ) from exc


def authenticate_user(*, email: str, password: str) -> User:
    """Authentifie un utilisateur par e-mail et mot de passe."""
    if not email or not password or "\x00" in email or "\x00" in password:
        raise AuthenticationDomainError(
            "Identifiants invalides.",
            code="INVALID_CREDENTIALS",
        )

    normalized_email = email.strip().lower()
    user = User.objects.filter(email__iexact=normalized_email).first()

    if user is None:
        # Exécute un hachage factice pour atténuer les attaques par temps de réponse
        User().set_password(password)
        raise AuthenticationDomainError(
            "Identifiants invalides.",
            code="INVALID_CREDENTIALS",
        )

    if not user.check_password(password):
        raise AuthenticationDomainError(
            "Identifiants invalides.",
            code="INVALID_CREDENTIALS",
        )

    if not user.is_active:
        raise AuthenticationDomainError(
            "Ce compte est désactivé.",
            code="ACCOUNT_DISABLED",
        )
    return user


def issue_auth_tokens(*, user: User) -> AuthTokens:
    """Émet une paire Access/Refresh JWT pour l'utilisateur."""
    refresh = RefreshToken.for_user(user)
    refresh["role"] = user.role
    return AuthTokens(
        access_token=str(refresh.access_token),
        refresh_token=str(refresh),
    )


def rotate_refresh_token(*, raw_refresh_token: str | None) -> AuthTokens:
    """Valide, verrouille et révoque atomiquement l'ancien refresh token, puis émet une nouvelle paire."""
    if not raw_refresh_token:
        raise AuthenticationDomainError(
            "Jeton de renouvellement manquant.",
            code="REFRESH_TOKEN_MISSING",
        )

    try:
        old_refresh = RefreshToken(raw_refresh_token)
        user_id = old_refresh["user_id"]
        jti = old_refresh["jti"]
    except (TokenError, KeyError) as exc:
        _handle_possible_token_replay(raw_refresh_token)
        raise AuthenticationDomainError(
            "Jeton de renouvellement invalide ou expiré.",
            code="REFRESH_TOKEN_INVALID",
        ) from exc

    with transaction.atomic():
        try:
            user = User.objects.get(pk=user_id, is_active=True)
        except User.DoesNotExist as exc:
            raise AuthenticationDomainError(
                "Compte introuvable ou désactivé.",
                code="ACCOUNT_DISABLED",
            ) from exc

        outstanding = (
            OutstandingToken.objects.select_for_update(of=("self",))
            .order_by()
            .filter(jti=jti)
            .first()
        )
        if outstanding is not None:
            if BlacklistedToken.objects.filter(token=outstanding).exists():
                # Un thread concurrent vient tout juste de consommer ce jeton
                raise AuthenticationDomainError(
                    "Jeton de renouvellement déjà utilisé.",
                    code="REFRESH_TOKEN_INVALID",
                )
            BlacklistedToken.objects.create(token=outstanding)
        else:
            try:
                old_refresh.blacklist()
            except (TokenError, IntegrityError) as exc:
                raise AuthenticationDomainError(
                    "Jeton de renouvellement déjà révoqué.",
                    code="REFRESH_TOKEN_INVALID",
                ) from exc

        return issue_auth_tokens(user=user)


def revoke_refresh_token(*, raw_refresh_token: str | None) -> None:
    """Révoque le refresh token lors de la déconnexion (idempotent sous concurrence)."""
    if not raw_refresh_token:
        return
    try:
        token = RefreshToken(raw_refresh_token)
        jti = token.get("jti")
    except TokenError:
        return

    with transaction.atomic():
        outstanding = (
            OutstandingToken.objects.select_for_update(of=("self",))
            .order_by()
            .filter(jti=jti)
            .first()
            if jti
            else None
        )
        if outstanding is not None:
            BlacklistedToken.objects.get_or_create(token=outstanding)
            return
        try:
            token.blacklist()
        except (TokenError, IntegrityError):
            return


def update_profile(
    *,
    user: User,
    full_name: str | None = None,
    phone: str | None = None,
) -> User:
    """Met à jour les informations autorisées du profil utilisateur."""
    update_fields: list[str] = ["updated_at"]

    if full_name is not None:
        user.full_name = full_name.strip()
        update_fields.append("full_name")

    if phone is not None:
        normalized_phone = _normalize_phone(phone)
        if (
            normalized_phone != user.phone
            and User.objects.filter(phone=normalized_phone).exclude(pk=user.pk).exists()
        ):
            raise ConflictDomainError(
                "Ce numéro de téléphone est déjà associé à un autre compte.",
                code="PHONE_ALREADY_EXISTS",
                details={"phone": ["Ce numéro de téléphone est déjà utilisé."]},
            )
        user.phone = normalized_phone
        update_fields.append("phone")

    try:
        user.full_clean(validate_unique=False)
        user.save(update_fields=update_fields)
    except DjangoValidationError as exc:
        raise ValidationDomainError(
            "Les informations du profil sont invalides.",
            details=exc.message_dict,
        ) from exc
    except IntegrityError as exc:
        raise ConflictDomainError(
            "Ce numéro de téléphone est déjà associé à un autre compte.",
            code="PHONE_ALREADY_EXISTS",
            details={"phone": ["Ce numéro de téléphone est déjà utilisé."]},
        ) from exc

    return user


@transaction.atomic
def lift_suspension(
    *,
    suspension: CustomerSuspension,
    actor: User,
    reason: str,
) -> CustomerSuspension:
    """Lève de manière anticipée une suspension client et journalise l'action."""
    locked = CustomerSuspension.objects.select_for_update().get(pk=suspension.pk)
    if locked.lifted_at is not None:
        raise ConflictDomainError(
            "Cette suspension a déjà été levée.",
            code="SUSPENSION_ALREADY_LIFTED",
        )
    if not reason.strip():
        raise ValidationDomainError(
            "Un motif est obligatoire pour lever une suspension.",
            details={"reason": ["Ce champ est obligatoire."]},
        )

    before = {"lifted_at": None, "ends_at": locked.ends_at.isoformat()}
    locked.lifted_at = timezone.now()
    locked.lifted_by = actor
    locked.lift_reason = reason.strip()
    locked.save(update_fields=["lifted_at", "lifted_by", "lift_reason", "updated_at"])

    record_audit_log(
        actor=actor,
        action="CUSTOMER_SUSPENSION_LIFTED",
        resource_type="CustomerSuspension",
        resource_id=locked.pk,
        before_state=before,
        after_state={"lifted_at": locked.lifted_at.isoformat(), "lifted_by": str(actor.pk)},
        reason=locked.lift_reason,
    )

    from apps.notifications.models import NotificationType
    from apps.notifications.services import create_notification

    create_notification(
        recipient=locked.customer,
        notification_type=NotificationType.CUSTOMER_SUSPENSION_LIFTED,
        title="Suspension levée",
        body="Votre suspension a été levée par l'administration. Vous pouvez de nouveau passer commande.",
        data={"suspension_id": str(locked.pk), "url": "/"},
        dedup_key=f"suspension:{locked.pk}:lifted",
    )
    return locked


def evaluate_customer_no_show_suspension(
    *,
    customer: User,
    now: datetime | None = None,
) -> CustomerSuspension | None:
    """Applique la règle anti-abus (CDC §7.9) : 3 retraits non effectués / 30 j => suspension 7 j."""
    from apps.notifications.models import NotificationType
    from apps.notifications.services import create_notification
    from apps.orders.models import Order, OrderStatus

    reference_now = now or timezone.now()
    cfg = PlatformSetting.load()

    with transaction.atomic():
        locked_customer = User.objects.select_for_update().get(pk=customer.pk)

        # Ne pas empiler une seconde suspension si le client est déjà suspendu
        already_suspended = CustomerSuspension.objects.filter(
            customer=locked_customer,
            lifted_at__isnull=True,
            starts_at__lte=reference_now,
            ends_at__gt=reference_now,
        ).exists()
        if already_suspended:
            return None

        rolling_start = reference_now - timedelta(days=cfg.no_show_window_days)
        last_suspension = (
            CustomerSuspension.objects.filter(customer=locked_customer)
            .order_by("-starts_at", "-created_at")
            .first()
        )

        no_show_qs = Order.objects.filter(
            customer=locked_customer,
            status=OrderStatus.EXPIRED,
            counted_as_no_show=True,
            expired_at__lte=reference_now,
        )
        if last_suspension is not None:
            cutoff_after = max(
                rolling_start, last_suspension.lifted_at or last_suspension.starts_at
            )
            no_show_qs = no_show_qs.filter(expired_at__gt=cutoff_after)
        else:
            no_show_qs = no_show_qs.filter(expired_at__gte=rolling_start)

        no_show_count = no_show_qs.count()
        if no_show_count < cfg.no_show_threshold:
            return None

        ends_at = reference_now + timedelta(days=cfg.suspension_duration_days)
        suspension = CustomerSuspension.objects.create(
            customer=locked_customer,
            starts_at=reference_now,
            ends_at=ends_at,
            reason=SuspensionReason.NO_SHOW_THRESHOLD,
            triggering_no_show_count=no_show_count,
        )

        record_audit_log(
            actor=None,
            action="CUSTOMER_SUSPENDED_AUTO",
            resource_type="CustomerSuspension",
            resource_id=suspension.pk,
            after_state={
                "customer_id": str(locked_customer.pk),
                "starts_at": reference_now.isoformat(),
                "ends_at": ends_at.isoformat(),
                "triggering_no_show_count": no_show_count,
            },
            reason=(
                f"Seuil automatique atteint : {no_show_count} retraits non effectués "
                f"sur {cfg.no_show_window_days} jours."
            ),
        )

        tz = ZoneInfo(cfg.timezone)
        ends_local = ends_at.astimezone(tz).strftime("%d/%m/%Y à %H:%M")
        create_notification(
            recipient=locked_customer,
            notification_type=NotificationType.CUSTOMER_SUSPENDED,
            title="Commandes temporairement suspendues",
            body=(
                f"Suite à {no_show_count} retraits non effectués sur {cfg.no_show_window_days} jours, "
                f"votre compte ne peut plus passer de commande jusqu'au {ends_local}. "
                "La recherche et la consultation des dépôts restent accessibles."
            ),
            data={
                "suspension_id": str(suspension.pk),
                "ends_at": ends_at.isoformat(),
                "no_show_count": no_show_count,
                "url": "/profile",
            },
            dedup_key=f"suspension:{suspension.pk}:created",
        )
        return suspension
