from rest_framework import serializers
from rest_framework_gis.serializers import GeoFeatureModelSerializer
from apps.accounts.models import User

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


class AssignmentMixin:
    def validate_assigned_user(self, user):
        if user and (not user.is_active or getattr(user.role, 'role_name', None) not in ('field_team', 'engineer')):
            raise serializers.ValidationError('Expected an active engineer or field team member.')
        return user


class FieldTaskSerializer(AssignmentMixin, serializers.ModelSerializer):
    location = serializers.CharField(source='asset.p_code.governorate_district', read_only=True)
    coordinates = serializers.SerializerMethodField()

    def get_coordinates(self, obj):
        return obj.asset.geometry.centroid.coords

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
            'priority', 'created_at', 'due_date', 'observed_damage', 'field_notes',
            'security_warning', 'drone_image_path', 'status', 'location', 'coordinates', 'recheck_reason',
        )
        read_only_fields = ('id', 'asset', 'created_at')

    def validate(self, attrs):
        request = self.context.get('request')
        if attrs.get('status') == 'completed' and getattr(self.context.get('view'), 'action', None) != 'complete':
            raise serializers.ValidationError('استخدم إجراء إكمال المهمة لإرسال التقرير.')
        if request and getattr(request.user.role, 'role_name', None) == 'field_team':
            if attrs.keys() & {'assigned_user', 'priority', 'due_date', 'security_warning'}:
                raise serializers.ValidationError('Only managers can change the assignment.')
        return attrs


class FieldTaskCreateSerializer(AssignmentMixin, serializers.ModelSerializer):
    class Meta:
        model = FieldTask
        fields = ('id', 'asset', 'assigned_user', 'security_warning', 'priority', 'due_date')
        extra_kwargs = {'assigned_user': {'required': True, 'allow_null': False}}


class ProcessingJobSerializer(serializers.ModelSerializer):
    initiated_by_name = serializers.CharField(
        source='initiated_by.username', read_only=True
    )

    class Meta:
        model = ProcessingJob
        fields = (
            'id', 'initiated_by', 'initiated_by_name', 'job_type', 'asset', 'created_at',
            'status', 'minio_source_path',
        )
        read_only_fields = ('id', 'initiated_by', 'status', 'asset')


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
        read_only_fields = ('id', 'reported_by', 'is_cleared')


class SmartNotificationSerializer(serializers.ModelSerializer):
    related_region_name = serializers.CharField(source='related_region.governorate_district',
                                                read_only=True, default=None)

    class Meta:
        model = SmartNotification
        fields = (
            'id', 'recipient', 'notification_type',
            'message_content', 'is_read', 'created_at', 'related_region', 'related_region_name',
        )
        read_only_fields = ('id', 'recipient', 'created_at')


class AnalysisNoticeSerializer(SmartNotificationSerializer):
    recipient = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.filter(role__role_name='engineer', is_active=True))
    notification_type = serializers.ChoiceField(choices=['analysis_needed'])

    class Meta(SmartNotificationSerializer.Meta):
        read_only_fields = ('id', 'is_read', 'created_at')
