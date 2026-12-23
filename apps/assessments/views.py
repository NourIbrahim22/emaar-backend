from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, generics, permissions, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.viewsets import ModelViewSet
from .utils import log_action

from .models import (
    AuditLog,
    FieldTask,
    ProcessingJob,
    SecurityHazard,
    SmartNotification,
)
from .permissions import IsEngineerOrGov, IsFieldTeam, IsGovEmployee
from .serializers import (
    AuditLogSerializer,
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
    permission_classes = [permissions.IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['user', 'action_type']
    ordering_fields = ['timestamp']
    ordering = ['-timestamp']


class FieldTaskViewSet(ModelViewSet):
    queryset = FieldTask.objects.select_related(
        'asset', 'assigned_user__role'
    ).all()
    serializer_class = FieldTaskSerializer
    permission_classes = [permissions.IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['asset', 'assigned_user']
    ordering_fields = ['id']

    def get_serializer_class(self):
        if self.action == 'create':
            return FieldTaskCreateSerializer
        return FieldTaskSerializer

    def get_permissions(self):
        if self.action in ('create', 'destroy'):
            return [IsEngineerOrGov()]
        if self.action in ('partial_update', 'update'):
            return [IsFieldTeam() | IsEngineerOrGov()]
        return [permissions.IsAuthenticated()]

    def perform_create(self, serializer):
        task = serializer.save()
        log_action(self.request.user, 'field_task_created')
        if task.assigned_user:
            SmartNotification.objects.create(
                recipient=task.assigned_user,
                notification_type='field_task_assigned',
                message_content=f'تم تعيين مهمة ميدانية جديدة لك: {task.id}',
            )

    @action(detail=False, methods=['get'], url_path='my')
    def my_tasks(self, request):
        if not request.user.role or request.user.role.role_name != 'field_team':
            return Response(
                {'detail': 'هذا الإجراء متاح للفريق الميداني فقط.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        qs = self.get_queryset().filter(assigned_user=request.user)
        serializer = self.get_serializer(qs, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=['patch'], url_path='complete')
    def complete(self, request, pk=None):
        task = self.get_object()
        if task.assigned_user != request.user and not (
            request.user.role
            and request.user.role.role_name in ('engineer', 'gov_employee')
        ):
            return Response(
                {'detail': 'غير مصرح لك بإكمال هذه المهمة.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        drone_path = request.data.get('drone_image_path')
        if drone_path:
            task.drone_image_path = drone_path
        task.save()
        log_action(request.user, 'field_task_completed')
        return Response(FieldTaskSerializer(task).data)


class ProcessingJobViewSet(ModelViewSet):
    queryset = ProcessingJob.objects.select_related('initiated_by').all()
    serializer_class = ProcessingJobSerializer
    permission_classes = [permissions.IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ['job_type', 'status']

    def get_permissions(self):
        if self.action == 'create':
            return [IsEngineerOrGov()]
        return [permissions.IsAuthenticated()]

    def perform_create(self, serializer):
        serializer.save(initiated_by=self.request.user)
        log_action(self.request.user, 'processing_job_created')


class SecurityHazardViewSet(ModelViewSet):
    queryset = SecurityHazard.objects.select_related('reported_by').all()
    serializer_class = SecurityHazardGeoSerializer
    permission_classes = [permissions.IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ['hazard_type', 'is_cleared']

    def get_permissions(self):
        if self.action == 'create':
            return [IsFieldTeam()]
        if self.action == 'clear':
            return [IsGovEmployee()]
        return [permissions.IsAuthenticated()]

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


class SmartNotificationListView(generics.ListAPIView):
    serializer_class = SmartNotificationSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return SmartNotification.objects.filter(
            recipient=self.request.user
        ).order_by('-created_at')


class SmartNotificationMarkReadView(generics.UpdateAPIView):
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