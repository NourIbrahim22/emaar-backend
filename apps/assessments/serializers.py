from rest_framework import serializers
from rest_framework_gis.serializers import GeoFeatureModelSerializer

from .models import (
    AuditLog,
    FieldTask,
    ProcessingJob,
    SecurityHazard,
    SmartNotification,
)


class AuditLogSerializer(serializers.ModelSerializer):
    user_name = serializers.CharField(source='user.username', read_only=True)
    role_name = serializers.CharField(source='user.role.role_name', read_only=True)

    class Meta:
        model = AuditLog
        fields = ('id', 'user', 'user_name', 'role_name', 'action_type', 'timestamp')
        read_only_fields = ('id', 'timestamp')


class FieldTaskSerializer(serializers.ModelSerializer):
    asset_damage = serializers.CharField(source='asset.damage_level', read_only=True)
    asset_area = serializers.DecimalField(
        source='asset.area_sqm', read_only=True, max_digits=12, decimal_places=2
    )
    assigned_user_name = serializers.CharField(
        source='assigned_user.username', read_only=True
    )
    assigned_user_role = serializers.CharField(
        source='assigned_user.role.role_name', read_only=True
    )

    class Meta:
        model = FieldTask
        fields = (
            'id', 'asset', 'asset_damage', 'asset_area',
            'assigned_user', 'assigned_user_name', 'assigned_user_role',
            'security_warning', 'drone_image_path',
        )
        read_only_fields = ('id',)


class FieldTaskCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = FieldTask
        fields = ('asset', 'assigned_user', 'security_warning')


class ProcessingJobSerializer(serializers.ModelSerializer):
    initiated_by_name = serializers.CharField(
        source='initiated_by.username', read_only=True
    )

    class Meta:
        model = ProcessingJob
        fields = (
            'id', 'initiated_by', 'initiated_by_name', 'job_type',
            'status', 'minio_source_path',
        )
        read_only_fields = ('id', 'initiated_by', 'status')


class SecurityHazardGeoSerializer(GeoFeatureModelSerializer):
    reported_by_name = serializers.CharField(
        source='reported_by.username', read_only=True
    )

    class Meta:
        model = SecurityHazard
        geo_field = 'geometry'
        fields = (
            'id', 'reported_by', 'reported_by_name',
            'hazard_type', 'is_cleared',
        )
        read_only_fields = ('id', 'reported_by')


class SmartNotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = SmartNotification
        fields = (
            'id', 'recipient', 'notification_type',
            'message_content', 'is_read', 'created_at',
        )
        read_only_fields = ('id', 'recipient', 'created_at')