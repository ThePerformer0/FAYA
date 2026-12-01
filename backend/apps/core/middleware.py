"""Middleware d'en-têtes de sécurité HTTP (CSP, Referrer-Policy, Permissions-Policy, nosniff)."""

from django.conf import settings

API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
DEFAULT_PERMISSIONS_POLICY = "camera=(), microphone=(), geolocation=(self)"
DEFAULT_REFERRER_POLICY = "strict-origin-when-cross-origin"


class SecurityHeadersMiddleware:
    """Applique les en-têtes défensifs sur toutes les réponses sans casser Swagger en dev."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        response.setdefault("X-Content-Type-Options", "nosniff")
        response.setdefault(
            "Referrer-Policy",
            getattr(settings, "SECURE_REFERRER_POLICY", DEFAULT_REFERRER_POLICY),
        )
        response.setdefault(
            "Permissions-Policy",
            getattr(settings, "SECURE_PERMISSIONS_POLICY", DEFAULT_PERMISSIONS_POLICY),
        )

        if "Content-Security-Policy" not in response:
            path = getattr(request, "path", "")
            if path.startswith("/api/") and not (settings.DEBUG and path.startswith("/api/v1/docs")):
                response["Content-Security-Policy"] = getattr(
                    settings, "SECURE_API_CONTENT_SECURITY_POLICY", API_CSP
                )
            elif getattr(settings, "SECURE_CONTENT_SECURITY_POLICY", ""):
                response["Content-Security-Policy"] = settings.SECURE_CONTENT_SECURITY_POLICY

        return response
