from django.db import models
from django.contrib.gis.db import models
from apps.common.models import UUIDModel


class ProcessingJob(UUIDModel):
    created_at = models.DateTimeField(auto_now_add=True, null=True)
    asset = models.ForeignKey('geoassets.SpatialAsset', null=True, on_delete=models.SET_NULL)
    JOB_TYPES = [
        ('segmentation', 'تجزئة'),
        ('damage_detection', 'كشف أضرار'),
        ('osm_import', 'استيراد OSM'),
    ]
    STATUS_CHOICES = [
        ('pending', 'قيد الانتظار'),
        ('running', 'قيد التنفيذ'),
        ('completed', 'مكتمل'),
        ('failed', 'فشل'),
    ]
    initiated_by = models.ForeignKey('accounts.User', on_delete=models.PROTECT)
    job_type = models.CharField(max_length=30, choices=JOB_TYPES)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    minio_source_path = models.CharField(max_length=500)


class AuditLog(UUIDModel):
    user = models.ForeignKey('accounts.User', on_delete=models.PROTECT)
    action_type = models.CharField(max_length=100)
    timestamp = models.DateTimeField(auto_now_add=True)


class RegionDamageReport(UUIDModel):
    field_task = models.OneToOneField('FieldTask', null=True, blank=True, on_delete=models.PROTECT,
                                       related_name='approved_report')
    sender = models.ForeignKey('accounts.User', related_name='sent_damage_reports', on_delete=models.PROTECT)
    recipient = models.ForeignKey('accounts.User', related_name='received_damage_reports', on_delete=models.PROTECT)
    region = models.ForeignKey('geoassets.AdminBoundary', on_delete=models.PROTECT)
    results = models.JSONField()
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class SmartNotification(UUIDModel):
    related_region = models.ForeignKey('geoassets.AdminBoundary', null=True, blank=True,
                                       on_delete=models.SET_NULL)
    recipient = models.ForeignKey('accounts.User', on_delete=models.CASCADE, related_name='notifications')
    notification_type = models.CharField(max_length=50)
    message_content = models.TextField()
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)


class SecurityHazard(UUIDModel):
    reported_by = models.ForeignKey('accounts.User', on_delete=models.PROTECT)
    geometry = models.PointField()
    hazard_type = models.CharField(max_length=50)
    is_cleared = models.BooleanField(default=False)


class FieldTask(UUIDModel):
    rejected_reports = models.JSONField(default=list, editable=False)

    @property
    def recheck_reason(self):
        if self.status != 'completed' and self.rejected_reports:
            return self.rejected_reports[-1]['reason']
        return ''

    created_by = models.ForeignKey('accounts.User', on_delete=models.SET_NULL, null=True,
                                   related_name='created_field_tasks', editable=False)
    completed_at = models.DateTimeField(null=True, editable=False)

    def save(self, *args, **kwargs):
        fields = kwargs.get('update_fields')
        if fields and 'status' in fields:
            kwargs['update_fields'] = set(fields) | {'completed_at'}
        return super().save(*args, **kwargs)

    asset = models.ForeignKey('geoassets.SpatialAsset', on_delete=models.CASCADE, related_name='tasks')
    assigned_user = models.ForeignKey('accounts.User', on_delete=models.SET_NULL, null=True)
    status = models.CharField(max_length=16, default='pending', choices=[
        (s, s) for s in ('pending', 'in_progress', 'completed')
    ])
    priority = models.CharField(max_length=8, default='medium', choices=[
        (s, s) for s in ('low', 'medium', 'high')
    ])
    created_at = models.DateTimeField(auto_now_add=True, null=True)
    due_date = models.DateField(null=True, blank=True)
    observed_damage = models.CharField(max_length=20, blank=True, choices=[
        (s, s) for s in ('intact', 'minor', 'major', 'destroyed')
    ])
    field_notes = models.TextField(blank=True)
    security_warning = models.TextField(blank=True)
    drone_image_path = models.CharField(max_length=500, blank=True)
