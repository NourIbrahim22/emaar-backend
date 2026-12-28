import requests
from django.db import transaction
from rest_framework.response import Response
from rest_framework.parsers import FormParser, MultiPartParser
from apps.assessments.utils import log_action
from .osm_service import get_bbox_from_admin_boundary, import_osm_buildings, import_osm_roads
from rest_framework import generics, filters
from django_filters.rest_framework import DjangoFilterBackend

from .models import (
    AdminBoundary,
    SpatialAsset,
    VitalFacility,
    SatelliteImageUpload,
    OSMImportLog, RoadSegment,
)
from .serializers import (
    AdminBoundarySerializer,
    SpatialAssetGeoSerializer,
    VitalFacilityGeoSerializer,
    SatelliteImageUploadSerializer,
    OSMImportLogSerializer, OSMRequest, OSMFetchRequest, RoadSegmentSerializer,
)
from .permissions import (
    CanReadGeoassets,
    CanUploadSatellite,
    CanImportOSM,
)


class AdminBoundaryListView(generics.ListAPIView):
    queryset = AdminBoundary.objects.select_related('parent').defer(
        'geom', 'parent__geom'
    ).order_by('level', 'p_code')
    serializer_class = AdminBoundarySerializer
    permission_classes = [CanReadGeoassets]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ['level', 'parent']
    search_fields = ['governorate_district', 'p_code']


class SpatialAssetListView(generics.ListAPIView):
    queryset = SpatialAsset.objects.select_related('p_code').all()
    serializer_class = SpatialAssetGeoSerializer
    permission_classes = [CanReadGeoassets]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ['damage_level', 'p_code', 'verified']
    search_fields = ['id', 'p_code__governorate_district']

    def list(self, request, *args, **kwargs):
        if request.query_params.get('fields') == 'options':
            # The analysis selector needs neither building nor boundary geometries.
            assets = self.filter_queryset(self.get_queryset())
            return Response(list(assets.order_by('p_code_id', 'id').values(
                'id', 'p_code', 'area_sqm', 'p_code__governorate_district',
            )))
        return super().list(request, *args, **kwargs)


class SpatialAssetDetailView(generics.RetrieveAPIView):
    queryset = SpatialAsset.objects.select_related('p_code').all()
    serializer_class = SpatialAssetGeoSerializer
    permission_classes = [CanReadGeoassets]


class VitalFacilityListView(generics.ListAPIView):
    queryset = VitalFacility.objects.select_related('p_code').all()
    serializer_class = VitalFacilityGeoSerializer
    permission_classes = [CanReadGeoassets]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ['facility_type', 'p_code']


class SatelliteImageUploadCreateView(generics.CreateAPIView):
    parser_classes = (MultiPartParser, FormParser)
    queryset = SatelliteImageUpload.objects.all()
    serializer_class = SatelliteImageUploadSerializer
    permission_classes = [CanUploadSatellite]

    def perform_create(self, serializer):
        serializer.save(analyst_user=self.request.user)


class RoadSegmentListView(generics.ListAPIView):
    queryset = RoadSegment.objects.all()
    permission_classes = [CanReadGeoassets]
    serializer_class = RoadSegmentSerializer
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ['p_code']


class OSMLogScope:
    serializer_class = OSMImportLogSerializer
    permission_classes = [CanReadGeoassets]

    def get_queryset(self):
        logs = (OSMImportLog.objects.select_related('p_code').defer('p_code__geom')
                .order_by('-import_timestamp', '-pk'))
        user = self.request.user
        if user.role.role_name in ('admin', 'gov_employee'):
            return logs
        return logs.filter(analyst_user=user)


class OSMImportLogDetailView(OSMLogScope, generics.RetrieveAPIView):
    pass


class OSMImportLogListView(OSMLogScope, generics.ListCreateAPIView):
    def get_permissions(self):
        if self.request.method == 'POST':
            return [CanImportOSM()]
        return super().get_permissions()

    def get_serializer_class(self):
        return OSMRequest if self.request.method == 'POST' else OSMImportLogSerializer

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        data = self.get_serializer(data=request.data)
        data.is_valid(raise_exception=True)
        # Registration only. No worker or network request is started here.
        log = OSMImportLog.objects.create(analyst_user=request.user, **data.validated_data)
        log_action(request.user, 'osm_import_requested')
        return Response(OSMImportLogSerializer(log).data, status=201)


class OSMFetchView(generics.CreateAPIView):
    serializer_class = OSMFetchRequest
    permission_classes = [CanImportOSM]

    def create(self, request, *args, **kwargs):
        data = self.get_serializer(data=request.data)
        data.is_valid(raise_exception=True)
        params = data.validated_data
        if params.get('bbox') is None:
            params['bbox'] = list(get_bbox_from_admin_boundary(params['p_code']))
        log = OSMImportLog.objects.create(analyst_user=request.user, status='running', **params)
        importer = import_osm_buildings if log.imported_layer == 'buildings' else import_osm_roads
        try:
            result = importer(log.bbox, log.p_code, request.user, log=log)
        except requests.RequestException:
            return Response({
                'id': str(log.pk), 'status': 'failed', 'features_added_count': 0,
                'detail': 'خدمة Overpass مزدحمة حالياً. حاول مرة أخرى أو اختر منطقة أصغر.',
            }, status=502)
        return Response({**OSMImportLogSerializer(log).data, **result}, status=201)
