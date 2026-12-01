"""Endpoint public de géocodage (/api/v1/geo/geocode/) avec cache et rate-limiting IP."""

from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.api.throttling import AuthIPRateThrottle
from apps.core.api.serializers import ApiErrorSerializer
from apps.depots import geocoding


class GeocodeRateThrottle(AuthIPRateThrottle):
    scope = "geo_geocode"


class GeocodeQuerySerializer(serializers.Serializer):
    q = serializers.CharField(
        min_length=geocoding.MIN_QUERY_LENGTH,
        max_length=geocoding.MAX_QUERY_LENGTH,
    )
    limit = serializers.IntegerField(
        min_value=1,
        max_value=geocoding.MAX_LIMIT,
        required=False,
        default=geocoding.DEFAULT_LIMIT,
    )

    def validate_q(self, value: str) -> str:
        clean = value.strip()
        if len(clean) < geocoding.MIN_QUERY_LENGTH:
            raise serializers.ValidationError(
                f"Saisissez au moins {geocoding.MIN_QUERY_LENGTH} caractères."
            )
        if any(ord(ch) < 32 for ch in clean):
            raise serializers.ValidationError("Caractères de contrôle non autorisés.")
        return clean


class GeocodeResultSerializer(serializers.Serializer):
    label = serializers.CharField(read_only=True)
    city = serializers.CharField(read_only=True)
    country = serializers.CharField(read_only=True)
    latitude = serializers.FloatField(read_only=True)
    longitude = serializers.FloatField(read_only=True)


class GeocodeResponseSerializer(serializers.Serializer):
    query = serializers.CharField(read_only=True)
    provider = serializers.CharField(read_only=True)
    cached = serializers.BooleanField(read_only=True)
    results = GeocodeResultSerializer(many=True, read_only=True)


class GeocodeView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = [GeocodeRateThrottle]

    @extend_schema(
        tags=["Geo"],
        summary="Géocoder une adresse ou un quartier (façade Photon/Nominatim cachée et rate-limitée)",
        parameters=[GeocodeQuerySerializer],
        responses={
            200: GeocodeResponseSerializer,
            400: ApiErrorSerializer,
            429: ApiErrorSerializer,
            503: ApiErrorSerializer,
        },
    )
    def get(self, request) -> Response:
        query = GeocodeQuerySerializer(data=request.query_params.dict())
        query.is_valid(raise_exception=True)
        payload = geocoding.geocode_address(
            query=query.validated_data["q"],
            limit=query.validated_data["limit"],
        )
        response = Response(GeocodeResponseSerializer(payload).data, status=status.HTTP_200_OK)
        response["Cache-Control"] = "public, max-age=300"
        return response
