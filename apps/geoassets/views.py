from rest_framework import generics, filters
from rest_framework.permissions import IsAuthenticated
from django_filters.rest_framework import DjangoFilterBackend

from .models import AdminBoundary, SpatialAsset, VitalFacility
from .serializers import (
    AdminBoundarySerializer,
    SpatialAssetGeoSerializer,
    VitalFacilityGeoSerializer,
)


class AdminBoundaryListView(generics.ListAPIView):
    queryset = AdminBoundary.objects.all()
    serializer_class = AdminBoundarySerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [filters.SearchFilter]
    search_fields = ['governorate_district', 'p_code']


class SpatialAssetListView(generics.ListAPIView):
    queryset = SpatialAsset.objects.select_related('p_code').all()
    serializer_class = SpatialAssetGeoSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ['damage_level', 'p_code']
    search_fields = ['id']


class SpatialAssetDetailView(generics.RetrieveAPIView):
    queryset = SpatialAsset.objects.select_related('p_code').all()
    serializer_class = SpatialAssetGeoSerializer
    permission_classes = [IsAuthenticated]


class VitalFacilityListView(generics.ListAPIView):
    queryset = VitalFacility.objects.select_related('p_code').all()
    serializer_class = VitalFacilityGeoSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ['facility_type', 'p_code']