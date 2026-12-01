"""Routage racine du monolithe modulaire Faya."""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from apps.core.api.views import HealthCheckView, PublicPlatformSettingsView
from apps.core.exceptions import json_handler404

admin.site.site_header = "Faya — Administration"
admin.site.site_title = "Faya Admin"
admin.site.index_title = "Tableau de bord de la plateforme"

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/health/", HealthCheckView.as_view(), name="health-check"),
    path("api/v1/settings/public/", PublicPlatformSettingsView.as_view(), name="settings-public"),
    path("api/v1/auth/", include("apps.accounts.api.urls")),
    path("api/v1/catalog/", include("apps.catalog.api.urls")),
    path("api/v1/depots/", include("apps.depots.api.urls")),
    path("api/v1/geo/", include("apps.depots.api.geo_urls")),
    path("api/v1/depot/", include("apps.depots.api.portal_urls")),
    path("api/v1/orders/", include("apps.orders.api.urls")),
    path("api/v1/notifications/", include("apps.notifications.api.urls")),
]

if settings.DEBUG:
    urlpatterns += [
        path("api/v1/schema/", SpectacularAPIView.as_view(), name="schema"),
        path(
            "api/v1/docs/",
            SpectacularSwaggerView.as_view(url_name="schema"),
            name="swagger-ui",
        ),
    ]
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

# Toute route /api/* non reconnue renvoie le format d'erreur JSON unifié
urlpatterns += [
    re_path(r"^api/.*", json_handler404),
]

handler404 = "apps.core.exceptions.json_handler404"
handler500 = "apps.core.exceptions.json_handler500"
