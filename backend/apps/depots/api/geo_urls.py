"""Routage public de la façade de géocodage (/api/v1/geo/...)."""

from django.urls import path

from apps.depots.api.geo_views import GeocodeView

urlpatterns = [
    path("geocode/", GeocodeView.as_view(), name="geo-geocode"),
]
