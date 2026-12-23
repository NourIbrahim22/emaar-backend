from rest_framework_gis.serializers import GeoFeatureModelSerializer
from rest_framework import serializers
from .models import AdminBoundary, SpatialAsset, VitalFacility


class AdminBoundarySerializer(serializers.ModelSerializer):
    class Meta:
        model = AdminBoundary
        fields = ('id', 'p_code', 'governorate_district', 'h3_index')


class SpatialAssetGeoSerializer(GeoFeatureModelSerializer):
    p_code_name = serializers.CharField(source='p_code.governorate_district', read_only=True)

    class Meta:
        model = SpatialAsset
        geo_field = 'geometry'
        fields = (
            'id', 'p_code', 'p_code_name', 'area_sqm',
            'damage_level', 'minio_image_path',
        )


class VitalFacilityGeoSerializer(GeoFeatureModelSerializer):
    p_code_name = serializers.CharField(source='p_code.governorate_district', read_only=True)

    class Meta:
        model = VitalFacility
        geo_field = 'geometry'
        fields = ('id', 'facility_type', 'p_code', 'p_code_name')