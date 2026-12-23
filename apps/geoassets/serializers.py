from rest_framework_gis.serializers import GeoFeatureModelSerializer
from rest_framework import serializers
from .models import AdminUnit, Building


class AdminUnitSerializer(serializers.ModelSerializer):
    class Meta:
        model = AdminUnit
        fields = ('id', 'pcode', 'name', 'parent')


class BuildingGeoSerializer(GeoFeatureModelSerializer):
    admin_unit_name = serializers.CharField(source='admin_unit.name', read_only=True)

    class Meta:
        model = Building
        geo_field = 'geom'
        fields = (
            'id', 'osm_id', 'admin_unit', 'admin_unit_name',
            'area_sqm', 'damage_level', 'confidence', 'verified',
        )