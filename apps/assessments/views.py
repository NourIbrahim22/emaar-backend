from uuid import uuid4

from django.core.files.storage import default_storage
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework.exceptions import ValidationError
from rest_framework import filters, generics, permissions, serializers, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.viewsets import ModelViewSet
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .models import (
    AuditLog,
    FieldTask,
    ProcessingJob,
    RegionDamageReport,
    SecurityHazard,
    SmartNotification,
)
from .permissions import IsEngineer, IsEngineerOrGov, IsFieldTeam, IsGovEmployee, CanSubmitPlan, field_task_scope
from .serializers import (
    AuditLogSerializer,
    AnalysisNoticeSerializer,
    FieldTaskCreateSerializer,
    FieldTaskSerializer,
    ProcessingJobSerializer,
    SecurityHazardGeoSerializer,
    SmartNotificationSerializer,
)
from .utils import log_action


class AuditLogListView(generics.ListAPIView):
    queryset = AuditLog.objects.select_related('user__role').all()
    serializer_class = AuditLogSerializer
    permission_classes = [IsGovEmployee]
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['user', 'action_type']
    ordering_fields = ['timestamp']
    ordering = ['-timestamp']


class FieldTaskViewSet(ModelViewSet):
    queryset = FieldTask.objects.select_related(
        'asset__p_code', 'assigned_user__role'
    ).all()
    serializer_class = FieldTaskSerializer
    permission_classes = [permissions.IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['asset', 'assigned_user', 'status']
    ordering_fields = ['id']

    def get_serializer_class(self):
        if self.action == 'create':
            return FieldTaskCreateSerializer
        return FieldTaskSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action in ('complete', 'reject_reverify'):
            qs = qs.select_for_update(of=('self',))
        if IsFieldTeam().has_permission(self.request, self):
            return qs.filter(assigned_user=self.request.user)
        if self.request.user.role.role_name == 'engineer':
            return qs.filter(field_task_scope(self.request.user))
        return qs

    def get_permissions(self):
        if self.action == 'reject_reverify':
            return [IsEngineer()]
        if self.action in ('my_tasks', 'complete'):
            return [IsFieldTeam()]
        if self.action in ('create', 'destroy'):
            return [IsEngineerOrGov()]
        return [(IsFieldTeam | IsEngineerOrGov)()]

    @transaction.atomic
    def perform_create(self, serializer):
        task = serializer.save(created_by=self.request.user)
        if task.assigned_user.role.role_name == 'field_team':
            asset = task.asset
            asset.status = 'field_verification'
            asset.verified = False
            asset.reviewed_by = self.request.user
            asset.reviewed_at = timezone.now()
            asset.save(update_fields=['status', 'verified', 'reviewed_by', 'reviewed_at'])
            log_action(self.request.user, 'assessment_sent_to_field')
        log_action(self.request.user, 'field_task_created')

    @transaction.atomic
    def perform_update(self, serializer):
        previous = serializer.instance.assigned_user_id
        task = serializer.save()
        if task.assigned_user_id and task.assigned_user_id != previous:
            SmartNotification.objects.create(
                recipient=task.assigned_user, notification_type='field_task_assigned',
                message_content=f'تم تعيين مهمة ميدانية جديدة لك: {task.pk}',
            )
        log_action(self.request.user, 'field_task_updated')

    @action(detail=False, methods=['get'], url_path='my')
    def my_tasks(self, request):
        if not request.user.role or request.user.role.role_name != 'field_team':
            return Response(
                {'detail': 'هذا الإجراء متاح للفريق الميداني فقط.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        qs = self.filter_queryset(self.get_queryset())
        serializer = self.get_serializer(qs, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=['post'], url_path='reject-reverify')
    @transaction.atomic
    def reject_reverify(self, request, pk=None):
        task = self.get_object()
        reason = serializers.CharField(max_length=2000).run_validation(request.data.get('reason', ''))
        if task.status != 'completed' or RegionDamageReport.objects.filter(field_task=task).exists():
            return Response({'detail': 'يمكن إعادة التقارير المكتملة غير المعتمدة فقط.'}, status=409)
        team = task.assigned_user
        if not team or not team.is_active or getattr(team.role, 'role_name', None) != 'field_team':
            raise ValidationError({'detail': 'لا يوجد فريق ميداني نشط معيّن لهذه المهمة.'})
        task.rejected_reports.append({
            'reason': reason, 'rejected_by': str(request.user.pk), 'rejected_at': timezone.now().isoformat(),
            'assigned_user': str(team.pk), 'completed_at': task.completed_at.isoformat() if task.completed_at else None,
            'field_notes': task.field_notes, 'observed_damage': task.observed_damage,
            'drone_image_path': task.drone_image_path,
        })
        task.status = 'pending'
        task.field_notes = task.observed_damage = task.drone_image_path = ''
        task.save(update_fields=['status', 'rejected_reports', 'field_notes', 'observed_damage', 'drone_image_path'])
        log_action(request.user, 'field_report_rejected', task.pk)
        return Response(self.get_serializer(task).data)

    @action(detail=True, methods=['patch'], url_path='complete')
    @transaction.atomic
    def complete(self, request, pk=None):
        task = self.get_object()
        if task.status == 'completed':
            return Response({'detail': 'تم إرسال تقرير التحقق مسبقاً.'}, status=409)
        if RegionDamageReport.objects.filter(field_task=task).exists():
            return Response({'detail': 'تم اعتماد التقرير مسبقاً.'}, status=409)
        serializer = self.get_serializer(task, data={
            'status': 'completed',
            'field_notes': request.data.get('notes', request.data.get('field_notes', task.field_notes)),
            'observed_damage': request.data.get('observed_damage', task.observed_damage),
            'drone_image_path': request.data.get('drone_image_path', task.drone_image_path),
        }, partial=True)
        serializer.is_valid(raise_exception=True)
        photo = request.FILES.get('image')
        stored = None
        if photo is not None:
            if request.data.get('drone_image_path', '').strip():
                raise ValidationError({'detail': 'اختر ملفاً أو مساراً واحداً للصورة.'})
            if photo.size > 10 * 1024 * 1024:
                raise ValidationError({'detail': 'الحد الأقصى لحجم الصورة 10 ميغابايت.'})
            header = photo.read(12)
            photo.seek(0)
            if header.startswith(b'\xff\xd8\xff'):
                extension = 'jpg'
            elif header.startswith(b'\x89PNG\r\n\x1a\n'):
                extension = 'png'
            elif header[:4] == b'RIFF' and header[8:] == b'WEBP':
                extension = 'webp'
            else:
                raise ValidationError({'detail': 'اختر صورة JPG أو PNG أو WEBP.'})
            stored = default_storage.save(f'field-verification/{uuid4().hex}.{extension}', photo)
        try:
            serializer.save(**({'drone_image_path': stored} if stored else {}))
            log_action(request.user, 'field_task_completed')
        except Exception:
            if stored:
                default_storage.delete(stored)
            raise
        return Response(FieldTaskSerializer(task).data)


class ProcessingJobViewSet(ModelViewSet):
    queryset = ProcessingJob.objects.select_related('initiated_by').all()
    serializer_class = ProcessingJobSerializer
    permission_classes = [permissions.IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ['job_type', 'status', 'asset']

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request.query_params.get('mine') == 'true':
            qs = qs.filter(initiated_by=self.request.user)
        return qs.order_by(F('created_at').desc(nulls_last=True), '-pk')

    def get_permissions(self):
        if self.action in ('update', 'partial_update', 'destroy'):
            return [IsGovEmployee()]
        return [IsEngineerOrGov()]

    def perform_create(self, serializer):
        serializer.save(initiated_by=self.request.user)
        log_action(self.request.user, 'processing_job_created')


class SecurityHazardViewSet(ModelViewSet):
    queryset = SecurityHazard.objects.select_related('reported_by').all()
    serializer_class = SecurityHazardGeoSerializer
    permission_classes = [permissions.IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ['hazard_type', 'is_cleared']

    def get_queryset(self):
        qs = super().get_queryset()
        if IsFieldTeam().has_permission(self.request, self):
            return qs.filter(reported_by=self.request.user)
        return qs

    def get_permissions(self):
        if self.action == 'create':
            return [IsFieldTeam()]
        if self.action in ('clear', 'update', 'partial_update', 'destroy'):
            return [IsGovEmployee()]
        return [(IsFieldTeam | IsEngineerOrGov)()]

    def perform_create(self, serializer):
        hazard = serializer.save(reported_by=self.request.user)
        log_action(self.request.user, 'security_hazard_reported')
        # إشعار موظفي الإدارة
        from apps.accounts.models import User

        gov_users = User.objects.filter(role__role_name='gov_employee')
        for user in gov_users:
            SmartNotification.objects.create(
                recipient=user,
                notification_type='security_hazard_reported',
                message_content=f'خطر أمني جديد: {hazard.hazard_type}',
            )

    @action(detail=True, methods=['patch'], url_path='clear')
    def clear(self, request, pk=None):
        hazard = self.get_object()
        hazard.is_cleared = True
        hazard.save()
        log_action(request.user, 'security_hazard_cleared')
        return Response({'status': 'cleared'})


class SmartNotificationListView(generics.ListCreateAPIView):
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ['is_read']
    serializer_class = SmartNotificationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_permissions(self):
        if self.request.method == 'POST':
            return [CanSubmitPlan()]
        return super().get_permissions()

    def get_serializer_class(self):
        if self.request.method == 'POST':
            return AnalysisNoticeSerializer
        return super().get_serializer_class()

    @transaction.atomic
    def perform_create(self, serializer):
        notice = serializer.save(is_read=False)
        log_action(self.request.user, 'notification_sent', notice.pk)

    def get_queryset(self):
        return SmartNotification.objects.filter(
            recipient=self.request.user
        ).select_related('related_region').order_by('-created_at')


class SmartNotificationMarkReadView(generics.UpdateAPIView):
    http_method_names = ['patch', 'options']
    queryset = SmartNotification.objects.all()
    serializer_class = SmartNotificationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return SmartNotification.objects.filter(recipient=self.request.user)

    def patch(self, request, *args, **kwargs):
        notification = self.get_object()
        notification.is_read = True
        notification.save()
        return Response(SmartNotificationSerializer(notification).data)
