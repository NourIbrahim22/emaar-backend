from django.db import transaction
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.accounts.models import User
from apps.geoassets.models import AdminBoundary, SpatialAsset
from .models import FieldTask, RegionDamageReport, SmartNotification
from .permissions import IsEngineer, IsGovernmentEmployee, field_task_scope
from .reports import image_url
from .utils import log_action


def employees():
    return User.objects.filter(is_active=True, role__role_name='gov_employee')


def summaries():
    # One aggregate per region. Never accept damage counts supplied by the browser.
    damaged = Q(assets__damage_level__in=['minor', 'major', 'destroyed'])
    return AdminBoundary.objects.values('id', 'p_code', 'governorate_district').annotate(
        total=Count('assets'),
        damaged_area=Sum('assets__area_sqm', filter=damaged, default=0),
        **{level: Count('assets', filter=Q(assets__damage_level=level))
           for level, _ in SpatialAsset.DAMAGE_LEVELS},
    ).filter(total__gt=0).order_by('governorate_district', 'p_code')


def snapshot(row):
    analyzed = sum(row[level] for level, _ in SpatialAsset.DAMAGE_LEVELS)
    return {**row, 'id': str(row['id']), 'analyzed': analyzed,
            'damaged_area': str(row['damaged_area'])}


class SendReport(serializers.Serializer):
    region = serializers.UUIDField(required=False)
    field_task = serializers.UUIDField(required=False)
    recipient = serializers.PrimaryKeyRelatedField(queryset=employees())
    notes = serializers.CharField(allow_blank=True, max_length=4000, default='')

    def validate(self, attrs):
        if ('region' in attrs) == ('field_task' in attrs):
            raise serializers.ValidationError({'detail': 'حدّد منطقة أو تقرير تحقق واحداً.'})
        return attrs


class ReportOutput(serializers.ModelSerializer):
    engineer = serializers.CharField(source='sender.username')
    field_image_url = serializers.SerializerMethodField()

    def get_field_image_url(self, obj):
        path = obj.results.get('verification', {}).get('drone_image_path', '')
        return image_url(self.context['request'], path) if path else None

    class Meta:
        model = RegionDamageReport
        fields = ('id', 'engineer', 'results', 'notes', 'created_at', 'field_image_url')


class RegionReports(viewsets.ViewSet):
    def get_permissions(self):
        return [IsGovernmentEmployee()] if self.action == 'list' else [IsEngineer()]

    def list(self, request):
        rows = RegionDamageReport.objects.filter(recipient=request.user).select_related('sender')
        return Response(ReportOutput(rows.order_by('-created_at'), many=True, context={'request': request}).data)

    @action(detail=False, url_path='options')
    def choices(self, request):
        return Response({
            'regions': [snapshot(row) for row in summaries()],
            'employees': employees().order_by('username').values('id', 'username'),
        })

    @transaction.atomic
    def create(self, request):
        form = SendReport(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        task = None
        if 'field_task' in data:
            task = get_object_or_404(
                FieldTask.objects.select_for_update(of=('self',)).filter(field_task_scope(request.user))
                .select_related('asset', 'assigned_user'), pk=data['field_task'])
            if task.status != 'completed':
                raise serializers.ValidationError({'detail': 'المهمة الميدانية غير مكتملة.'})
            if RegionDamageReport.objects.filter(field_task=task).exists():
                return Response({'detail': 'تم اعتماد هذا التقرير وإرساله مسبقاً.'}, status=409)
            data['region'] = task.asset.p_code_id
        row = summaries().filter(pk=data['region']).first()
        if not row:
            raise serializers.ValidationError({'detail': 'لا توجد أصول في المنطقة المحددة.'})
        results = snapshot(row)
        if task:
            asset = task.asset
            results['verification'] = {
                'task_id': str(task.pk), 'asset_id': str(asset.pk), 'area_sqm': str(asset.area_sqm),
                'damage_level': asset.damage_level, 'confidence': str(asset.confidence) if asset.confidence is not None else None,
                'engineer_notes': asset.engineer_notes, 'observed_damage': task.observed_damage,
                'field_team': task.assigned_user.username if task.assigned_user else None,
                'field_notes': task.field_notes, 'security_warning': task.security_warning,
                'drone_image_path': task.drone_image_path,
                'completed_at': task.completed_at.isoformat() if task.completed_at else None,
            }
        elif not results['analyzed']:
            raise serializers.ValidationError({'detail': 'لا توجد نتائج تحليل لإرسالها في هذه المنطقة.'})
        report = RegionDamageReport.objects.create(
            sender=request.user, recipient=data['recipient'], region_id=data['region'],
            results=results, notes=data['notes'], field_task=task)
        if task:
            log_action(request.user, 'field_report_approved', task.pk)
        SmartNotification.objects.create(
            recipient=report.recipient, related_region_id=report.region_id,
            notification_type='damage_report_received',
            message_content=f"أرسل المهندس {request.user.username} تقرير أضرار منطقة {results['governorate_district']}")
        log_action(request.user, 'damage_report_sent', report.pk)
        return Response(ReportOutput(report, context={'request': request}).data, status=201)
