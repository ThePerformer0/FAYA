"""Vues API du catalogue central (lecture publique + upload image produit admin)."""

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.generics import ListAPIView
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import UserRole
from apps.catalog import selectors, services
from apps.catalog.api.serializers import (
    BrandSerializer,
    ProductFilterQuerySerializer,
    ProductImageUploadSerializer,
    ProductSerializer,
)
from apps.catalog.models import Product
from apps.core.api.mixins import NoStoreResponseMixin
from apps.core.api.serializers import ApiErrorSerializer
from apps.core.exceptions import NotFoundDomainError


class IsAdminRole(BasePermission):
    """Autorise strictement les comptes au rôle ADMIN."""

    message = "Cette action est réservée aux administrateurs."

    def has_permission(self, request, view) -> bool:
        user = getattr(request, "user", None)
        return bool(user and user.is_authenticated and user.role == UserRole.ADMIN)


class BrandListView(ListAPIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = BrandSerializer
    pagination_class = None

    def get_queryset(self):
        return selectors.list_active_brands()

    @extend_schema(
        tags=["Catalog"],
        summary="Liste des marques actives du catalogue central",
        responses={200: BrandSerializer(many=True)},
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)


class ProductListView(ListAPIView):
    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = ProductSerializer

    def get_queryset(self):
        query = ProductFilterQuerySerializer(data=self.request.query_params.dict())
        query.is_valid(raise_exception=True)
        params = query.validated_data
        return selectors.list_published_products(
            brand_id=params.get("brand"),
            capacity_kg=params.get("capacity_kg"),
            product_type=params.get("product_type"),
        )

    @extend_schema(
        tags=["Catalog"],
        summary="Liste paginée des produits publiés du catalogue central",
        parameters=[ProductFilterQuerySerializer],
        responses={200: ProductSerializer(many=True), 400: ApiErrorSerializer},
    )
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)


class ProductImageUploadView(NoStoreResponseMixin, APIView):
    permission_classes = [IsAuthenticated, IsAdminRole]
    parser_classes = [MultiPartParser, FormParser]

    @extend_schema(
        tags=["Catalog"],
        summary="Téléverser et optimiser (WebP) l'image d'un produit du catalogue (Admin)",
        request={"multipart/form-data": ProductImageUploadSerializer},
        responses={
            200: ProductSerializer,
            400: ApiErrorSerializer,
            401: ApiErrorSerializer,
            403: ApiErrorSerializer,
            404: ApiErrorSerializer,
        },
    )
    def post(self, request, product_id) -> Response:
        product = Product.objects.select_related("brand").filter(pk=product_id).first()
        if product is None:
            raise NotFoundDomainError("Produit introuvable.", code="NOT_FOUND")

        serializer = ProductImageUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        updated = services.attach_product_image(
            product=product,
            uploaded_file=serializer.validated_data["image"],
            actor=request.user,
        )
        return Response(ProductSerializer(updated).data, status=status.HTTP_200_OK)
