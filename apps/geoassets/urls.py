from django.urls import path
from .views import (
    AdminBoundaryListView,
    SpatialAssetListView,
    SpatialAssetDetailView,
    VitalFacilityListView,
)

urlpatterns = [
    path('admin-boundaries/', AdminBoundaryListView.as_view(), name='admin-boundaries'),
    path('assets/', SpatialAssetListView.as_view(), name='assets'),
    path('assets/<uuid:pk>/', SpatialAssetDetailView.as_view(), name='asset-detail'),
    path('facilities/', VitalFacilityListView.as_view(), name='facilities'),
]