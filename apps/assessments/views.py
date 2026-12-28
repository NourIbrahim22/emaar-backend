from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, generics, permissions, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.viewsets import ModelViewSet
from django.db import transaction
from django.db.models import F

from .models import (
    AuditLog,
    FieldTask,
    ProcessingJob,
    SecurityHazard,
    SmartNotification,
)
from .permissions import IsEngineerOrGov, IsFieldTeam, IsGovEmployee, CanSubmitPlan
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
        if IsFieldTeam().has_permission(self.request, self):
            return qs.filter(assigned_user=self.request.user)
        return qs

    def get_permissions(self):
        if self.action in ('create', 'destroy'):
            return [IsEngineerOrGov()]
        return [(IsFieldTeam | IsEngineerOrGov)()]

    @transaction.atomic
    def perform_create(self, serializer):
        serializer.save()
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

    @action(detail=True, methods=['patch'], url_path='complete')
    @transaction.atomic
    def complete(self, request, pk=None):
        task = self.get_object()
        serializer = self.get_serializer(task, data={
            'status': 'completed',
            'field_notes': request.data.get('field_notes', task.field_notes),
            'observed_damage': request.data.get('observed_damage', task.observed_damage),
            'drone_image_path': request.data.get('drone_image_path', task.drone_image_path),
        }, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        log_action(request.user, 'field_task_completed')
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
