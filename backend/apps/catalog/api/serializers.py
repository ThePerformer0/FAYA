"""Serializers publics du catalogue central."""

from decimal import Decimal

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.catalog.models import Brand, Product, ProductType


class BrandSerializer(serializers.ModelSerializer):
    class Meta:
        model = Brand
        fields = ("id", "name", "logo_url")
        read_only_fields = fields


class ProductSerializer(serializers.ModelSerializer):
    brand = BrandSerializer(read_only=True)
    image_url = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = (
            "id",
            "brand",
            "capacity_kg",
            "product_type",
            "name",
            "description",
            "characteristics",
            "image_url",
        )
        read_only_fields = fields

    @extend_schema_field(serializers.CharField())
    def get_image_url(self, obj: Product) -> str:
        if obj.image:
            try:
                return obj.image.url
            except ValueError:
                pass
        return obj.image_url or ""


class ProductImageUploadSerializer(serializers.Serializer):
    image = serializers.FileField()


class ProductFilterQuerySerializer(serializers.Serializer):
    brand = serializers.UUIDField(required=False)
    capacity_kg = serializers.DecimalField(
        max_digits=5,
        decimal_places=2,
        min_value=Decimal("0.01"),
        required=False,
    )
    product_type = serializers.ChoiceField(choices=ProductType.choices, required=False)
