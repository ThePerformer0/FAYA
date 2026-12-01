from django.urls import path

from apps.catalog.api.views import BrandListView, ProductImageUploadView, ProductListView

urlpatterns = [
    path("brands/", BrandListView.as_view(), name="catalog-brands"),
    path("products/", ProductListView.as_view(), name="catalog-products"),
    path(
        "products/<uuid:product_id>/image/",
        ProductImageUploadView.as_view(),
        name="catalog-product-image-upload",
    ),
]
