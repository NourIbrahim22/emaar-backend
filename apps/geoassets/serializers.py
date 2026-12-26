from django.core.validators import FileExtensionValidator
from rest_framework_gis.serializers import GeoFeatureModelSerializer
from rest_framework import serializers
from .models import (
    AdminBoundary,
    SpatialAsset,
    VitalFacility,
    SatelliteImageUpload,
    OSMImportLog, RoadSegment,
)

class AdminBoundarySerializer(serializers.ModelSerializer):
    parent_pcode = serializers.CharField(source='parent.p_code', read_only=True, default=None)

    class Meta:
        model = AdminBoundary
        fields = ('id', 'p_code', 'governorate_district', 'h3_index', 'level', 'parent', 'parent_pcode')


class SpatialAssetGeoSerializer(GeoFeatureModelSerializer):
    p_code_name = serializers.CharField(source='p_code.governorate_district', read_only=True)

    class Meta:
        model = SpatialAsset
        geo_field = 'geometry'
        fields = (
            'id', 'p_code', 'p_code_name', 'area_sqm',
            'damage_level', 'verified', 'minio_image_path',
        )


class VitalFacilityGeoSerializer(GeoFeatureModelSerializer):
    p_code_name = serializers.CharField(source='p_code.governorate_district', read_only=True)

    class Meta:
        model = VitalFacility
        geo_field = 'geometry'
        fields = ('id', 'facility_type', 'p_code', 'p_code_name')


class SatelliteImageUploadSerializer(serializers.ModelSerializer):
    image = serializers.FileField(validators=[FileExtensionValidator(['jpg', 'jpeg', 'png', 'webp'])])

    class Meta:
        model = SatelliteImageUpload
        fields = ('id', 'image', 'minio_raw_path', 'capture_date', 'resolution_type')
        read_only_fields = ('id', 'minio_raw_path')

    def validate_image(self, image):
        if image.size > 20 * 1024 * 1024:
            raise serializers.ValidationError('حجم الصورة يتجاوز الحد الأقصى البالغ 20 م.ب.')
        header = image.read(12)
        image.seek(0)
        if not (header.startswith((b'\xff\xd8\xff', b'\x89PNG\r\n\x1a\n')) or
                (header[:4] == b'RIFF' and header[8:] == b'WEBP')):
            raise serializers.ValidationError('يرجى اختيار صورة بصيغة JPG أو PNG أو WEBP.')
        return image


class RoadSegmentSerializer(GeoFeatureModelSerializer):
    class Meta:
        model = RoadSegment
        fields = ('id', 'geometry', 'p_code', 'osm_way_id')
        geo_field = 'geometry'


class OSMImportLogSerializer(serializers.ModelSerializer):
    p_code = serializers.UUIDField(source='p_code_id', read_only=True, allow_null=True)
    status = serializers.CharField(read_only=True)
    import_timestamp = serializers.DateTimeField(read_only=True)
    features_added_count = serializers.IntegerField(read_only=True, default=0)
    p_code_name = serializers.CharField(source='p_code.governorate_district', read_only=True, default=None)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if data['features_added_count'] is None:
            data['features_added_count'] = 0
        return data

    class Meta:
        model = OSMImportLog
        fields = ('id', 'imported_layer', 'p_code', 'p_code_name', 'bbox', 'status',
                  'import_timestamp', 'features_added_count')
        read_only_fields = fields


class Coordinates(serializers.ListField):
    def to_internal_value(self, data):
        if not isinstance(data, list) or len(data) != 4 or any(type(n) not in (int, float) for n in data):
            raise serializers.ValidationError('أدخل أربعة أرقام لحدود المنطقة.')
        south, west, north, east = data
        if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
            raise serializers.ValidationError('تحقق من حدود العرض والطول وترتيب الحد الأدنى والأقصى.')
        return [south, west, north, east]


class OSMRequest(serializers.Serializer):
    p_code = serializers.PrimaryKeyRelatedField(
        queryset=AdminBoundary.objects.all(),
        pk_field=serializers.UUIDField(error_messages={'invalid': 'معرّف المنطقة غير صالح.'}),
        error_messages={'does_not_exist': 'المنطقة المحددة غير موجودة.', 'required': 'اختر المنطقة.'},
    )
    imported_layer = serializers.ChoiceField(choices=OSMImportLog.LAYERS,
        error_messages={'invalid_choice': 'اختر المباني أو الطرق.'})
    bbox = Coordinates(required=False)


class FetchCoordinates(Coordinates):
    def to_internal_value(self, data):
        if data == [] or (isinstance(data, str) and not data.strip()):
            return None
        return super().to_internal_value(data)


class OSMFetchRequest(OSMRequest):
    imported_layer = None
    layer = serializers.ChoiceField(choices=OSMImportLog.LAYERS, source='imported_layer',
        error_messages={'invalid_choice': 'اختر المباني أو الطرق.'})
    bbox = FetchCoordinates(required=False, allow_null=True)
