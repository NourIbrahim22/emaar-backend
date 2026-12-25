from django.contrib.gis.db import models
from apps.common.models import UUIDModel


class AdminBoundary(UUIDModel):
    p_code = models.CharField(max_length=20, unique=True)
    governorate_district = models.CharField(max_length=200)
    h3_index = models.CharField(max_length=50, blank=True)
    level = models.PositiveSmallIntegerField(null=True, blank=True)
    parent = models.ForeignKey('self', null=True, blank=True, on_delete=models.PROTECT,
                               related_name='children')
    geom = models.MultiPolygonField(srid=4326, null=True, blank=True)

    def __str__(self):
        return f"{self.governorate_district} ({self.p_code})"


class SpatialAsset(UUIDModel):
    DAMAGE_LEVELS = [
        ('intact', 'سليم'),
        ('minor', 'ضرر طفيف'),
        ('major', 'ضرر كبير'),
        ('destroyed', 'مدمر'),
    ]
    status = models.CharField(max_length=24, default='pending', choices=[
        (s, s) for s in ('pending', 'approved', 'revision_requested', 'field_verification')
    ])
    engineer_notes = models.TextField(blank=True)
    reviewed_by = models.ForeignKey('accounts.User', null=True, on_delete=models.SET_NULL)
    reviewed_at = models.DateTimeField(null=True)
    before_image_path = models.CharField(max_length=500, blank=True)
    after_image_path = models.CharField(max_length=500, blank=True)
    confidence = models.DecimalField(max_digits=5, decimal_places=2, null=True)
    spatial_confidence = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    probabilities = models.JSONField(null=True, blank=True)
    verified = models.BooleanField(default=False)
    osm_way_id = models.PositiveBigIntegerField(null=True, blank=True, unique=True)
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
    image = models.FileField(upload_to='satellite/%Y/%m/', null=True, blank=True)
    minio_raw_path = models.CharField(max_length=500, blank=True)
    upload_timestamp = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if self.image and not self.minio_raw_path:
            # Let storage resolve the dated directory and any filename collision first.
            if not self.image._committed:
                self.image.save(self.image.name, self.image.file, save=False)
            self.minio_raw_path = self.image.name
            if kwargs.get('update_fields') is not None:
                kwargs['update_fields'] = set(kwargs['update_fields']) | {'image', 'minio_raw_path'}
        super().save(*args, **kwargs)


class RoadSegment(UUIDModel):
    osm_way_id = models.PositiveBigIntegerField(unique=True)
    geometry = models.LineStringField(srid=4326)
    p_code = models.ForeignKey(AdminBoundary, on_delete=models.PROTECT, related_name='roads')


class OSMImportLog(UUIDModel):
    LAYERS = [('buildings', 'المباني'), ('roads', 'الطرق')]
    STATUSES = [(s, s) for s in ('queued', 'running', 'completed', 'failed')]
    p_code = models.ForeignKey(AdminBoundary, null=True, blank=True, on_delete=models.PROTECT)
    status = models.CharField(max_length=12, choices=STATUSES, default='queued')
    bbox = models.JSONField(null=True, blank=True)
    analyst_user = models.ForeignKey('accounts.User', on_delete=models.PROTECT)
    imported_layer = models.CharField(max_length=50, choices=LAYERS)
    import_timestamp = models.DateTimeField(auto_now_add=True)
    features_added_count = models.IntegerField(default=0)
