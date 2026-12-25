from django.urls import path
from .views import (
    AdminBoundaryListView,
    SpatialAssetListView,
    SpatialAssetDetailView,
    VitalFacilityListView,
    SatelliteImageUploadCreateView,
    OSMImportLogListView, OSMImportLogDetailView, OSMFetchView, RoadSegmentListView,
)

urlpatterns = [
    path('admin-boundaries/', AdminBoundaryListView.as_view(), name='admin-boundaries'),
    path('assets/', SpatialAssetListView.as_view(), name='assets'),
    path('assets/<uuid:pk>/', SpatialAssetDetailView.as_view(), name='asset-detail'),
    path('facilities/', VitalFacilityListView.as_view(), name='facilities'),
    path('satellite-uploads/', SatelliteImageUploadCreateView.as_view(), name='satellite-uploads'),
    path('roads/', RoadSegmentListView.as_view(), name='roads'),
    path('osm-imports/', OSMImportLogListView.as_view(), name='osm-imports'),
    path('osm-imports/fetch/', OSMFetchView.as_view(), name='osm-fetch'),
    path('osm-imports/<uuid:pk>/', OSMImportLogDetailView.as_view(), name='osm-import-detail'),
]