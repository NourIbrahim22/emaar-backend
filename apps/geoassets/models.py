from django.contrib.gis.db import models
from apps.common.models import UUIDModel


class AdminBoundary(UUIDModel):
    p_code = models.CharField(max_length=20, unique=True)
    governorate_district = models.CharField(max_length=200)
    h3_index = models.CharField(max_length=50, blank=True)

    def __str__(self):
        return f"{self.governorate_district} ({self.p_code})"


class SpatialAsset(UUIDModel):
    DAMAGE_LEVELS = [
        ('intact', 'سليم'),
        ('minor', 'ضرر طفيف'),
        ('major', 'ضرر كبير'),
        ('destroyed', 'مدمر'),
    ]
    geometry = models.PolygonField()
    area_sqm = models.DecimalField(max_digits=12, decimal_places=2)
    damage_level = models.CharField(max_length=20, choices=DAMAGE_LEVELS, null=True, blank=True)
    minio_image_path = models.CharField(max_length=500, blank=True)
    p_code = models.ForeignKey(AdminBoundary, on_delete=models.PROTECT, related_name='assets')


class VitalFacility(UUIDModel):
    FACILITY_TYPES = [
        ('hospital', 'مستشفى'),
        ('school', 'مدرسة'),
        ('water', 'مياه'),
    ]
    facility_type = models.CharField(max_length=50, choices=FACILITY_TYPES)
    geometry = models.PointField()
    p_code = models.ForeignKey(AdminBoundary, on_delete=models.PROTECT, related_name='facilities')


class SatelliteImageUpload(UUIDModel):
    analyst_user = models.ForeignKey('accounts.User', on_delete=models.PROTECT)
    capture_date = models.DateTimeField()
    resolution_type = models.CharField(max_length=50)
    minio_raw_path = models.CharField(max_length=500)
    upload_timestamp = models.DateTimeField(auto_now_add=True)


class OSMImportLog(UUIDModel):
    analyst_user = models.ForeignKey('accounts.User', on_delete=models.PROTECT)
    imported_layer = models.CharField(max_length=50)  # buildings / roads
    import_timestamp = models.DateTimeField(auto_now_add=True)
    features_added_count = models.IntegerField(default=0)