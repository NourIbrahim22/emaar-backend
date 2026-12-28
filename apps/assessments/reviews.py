import csv

from django.db import transaction
from django.db.models import Count, F, Max, Q, Sum
from django.db.models.functions import Greatest
from django.http import HttpResponse
from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_gis.serializers import GeoFeatureModelSerializer

from apps.accounts.models import User
from apps.costs.models import ReconstructionProject
from apps.costs.services import estimate_cost
from apps.geoassets.models import SpatialAsset
from apps.geoassets.permissions import CanReadGeoassets
from .models import FieldTask, ProcessingJob, SecurityHazard
from .permissions import (
    CanApproveAssessment, CanExportAssessment, CanRequestRevision,
    CanSendToField, CanReviewAssessment, IsEngineerOrGov, IsFieldTeam,
)
from .serializers import ProcessingJobSerializer
from .signals import GOV, notify
from .utils import log_action


class Assessment(serializers.ModelSerializer):
    class Meta:
        model = SpatialAsset
        fields = ('id', 'p_code', 'damage_level', 'confidence', 'spatial_confidence',
                  'probabilities', 'status', 'verified',
                  'engineer_notes', 'reviewed_by', 'reviewed_at',
                  'before_image_path', 'after_image_path')


class AssessmentDetail(Assessment):
    p_code_name = serializers.CharField(source='p_code.governorate_district', read_only=True)

    class Meta(Assessment.Meta):
        fields = Assessment.Meta.fields + ('area_sqm', 'p_code_name')


class PendingAssessment(AssessmentDetail):
    last_activity = serializers.DateTimeField(read_only=True, allow_null=True)

    class Meta(AssessmentDetail.Meta):
        fields = AssessmentDetail.Meta.fields + ('last_activity',)


class GeoAssessment(GeoFeatureModelSerializer):
    class Meta(Assessment.Meta):
        fields = Assessment.Meta.fields + ('geometry',)
        geo_field = 'geometry'


class RunInput(serializers.Serializer):
    asset_id = serializers.UUIDField()
    before_image_path = serializers.CharField(max_length=500)
    after_image_path = serializers.CharField(max_length=500)


class ReviewInput(serializers.Serializer):
    notes = serializers.CharField(required=False, allow_blank=True)
    reason = serializers.CharField(required=False)
    engineer_notes = serializers.CharField(required=False, allow_blank=True)
    assigned_user = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.filter(is_active=True, role__role_name='field_team'), required=False
    )
    security_warning = serializers.CharField(required=False, allow_blank=True)


class AssessmentViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = Assessment
    permission_classes = [CanReviewAssessment]
    lookup_value_regex = '[a-fA-F0-9-]{36}'

    def get_queryset(self):
        qs = SpatialAsset.objects.all()
        if IsFieldTeam().has_permission(self.request, self):
            qs = qs.filter(pk__in=FieldTask.objects.filter(assigned_user=self.request.user).values('asset'))
        return qs.select_for_update() if self.request.method in ('POST', 'PATCH') else qs

    def get_permissions(self):
        if self.action in ('retrieve', 'list'):
            return [(IsFieldTeam | IsEngineerOrGov)()]
        return super().get_permissions()

    def get_serializer_class(self):
        if self.action == 'retrieve':
            return AssessmentDetail
        return super().get_serializer_class()

    def _pending_assets(self):
        params = self.request.query_params
        legacy = (Q(status='') | Q(status__isnull=True)) & ~Q(damage_level='') & Q(damage_level__isnull=False)
        eligible = Q(status__in=['pending', 'revision_requested', 'field_verification']) | legacy
        if params.get('include_approved', '').lower() == 'true':
            eligible |= Q(status='approved')
        qs = self.get_queryset().filter(eligible)
        status = params.get('status')
        if status:
            qs = qs.filter(Q(status='pending') | legacy) if status == 'pending' else qs.filter(status=status)
        level = params.get('damage_level')
        if level:
            qs = qs.filter(Q(damage_level__isnull=True) | Q(damage_level='')) if level == 'null' else qs.filter(damage_level=level)
        if params.get('p_code'):
            qs = qs.filter(p_code_id=serializers.UUIDField().run_validation(params['p_code']))
        search = params.get('search', '').strip()
        if search:
            qs = qs.filter(Q(pk__icontains=search) | Q(p_code__governorate_district__icontains=search)
                           | Q(p_code__p_code__icontains=search) | Q(engineer_notes__icontains=search))
        return qs

    @action(detail=False, methods=['get'])
    def pending(self, request):
        # SpatialAsset has no creation timestamp. Use its last review or damage job.
        # Avoid loading the same boundary polygon for every asset in the list.
        assets = self._pending_assets().select_related('p_code').defer('geometry', 'p_code__geom').annotate(
            last_activity=Greatest('reviewed_at', Max(
                'processingjob__created_at', filter=Q(processingjob__job_type='damage_detection')
            ))
        ).order_by(F('last_activity').desc(nulls_last=True), 'pk')
        return Response(PendingAssessment(assets, many=True).data)

    @action(detail=False, methods=['get'], url_path='pending/count')
    def pending_count(self, request):
        return Response({'count': self._pending_assets().count()})

    @action(detail=True, methods=['get'], permission_classes=[CanReviewAssessment])
    def cost(self, request, pk=None):
        return Response(estimate_cost(self.get_object()))

    @action(detail=False, methods=['get'], url_path='field-team', permission_classes=[CanSendToField])
    def field_team(self, request):
        users = User.objects.filter(is_active=True, role__role_name='field_team')
        return Response(list(users.order_by('username').values('id', 'username')))

    @action(detail=False, methods=['post'])
    @transaction.atomic
    def run(self, request):
        data = RunInput(data=request.data)
        data.is_valid(raise_exception=True)
        self.kwargs['pk'] = data.validated_data['asset_id']
        asset = self.get_object()
        asset.before_image_path = data.validated_data['before_image_path']
        asset.after_image_path = data.validated_data['after_image_path']
        asset.reviewed_at = asset.reviewed_by = asset.confidence = None
        asset.spatial_confidence = asset.probabilities = None
        asset.status, asset.verified, asset.engineer_notes = 'pending', False, ''
        asset.save()
        # TODO(Celery/AI): dispatch after commit and persist confidence.
        job = ProcessingJob.objects.create(asset=asset, initiated_by=request.user,
            job_type='damage_detection', minio_source_path=asset.after_image_path)
        log_action(request.user, 'processing_job_created')
        return Response(ProcessingJobSerializer(job).data, status=201)

    @transaction.atomic
    def review(self, request, status, event):
        asset = self.get_object()
        form = ReviewInput(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        asset.engineer_notes = data.get('notes', data.get('engineer_notes', asset.engineer_notes))
        if status == 'pending':
            asset.engineer_notes = serializers.CharField().run_validation(request.data.get('reason'))
        if status in ('pending', 'field_verification', 'revision_requested'):
            asset.verified = False
        asset.status = status
        asset.reviewed_at, asset.reviewed_by = timezone.now(), request.user
        asset.save()
        if status == 'field_verification':
            FieldTask.objects.create(asset=asset, assigned_user=data.get('assigned_user'),
                                     security_warning=data.get('reason', data.get('security_warning', '')))
            log_action(request.user, 'field_task_created')
        elif status == 'revision_requested':
            notify(event, f'طلب تعديل التقييم {asset.pk}', GOV)
        log_action(request.user, event)
        result = Assessment(asset).data
        if status == 'approved':
            result['estimated_cost'] = estimate_cost(asset)
        return Response(result)

    @action(detail=True, methods=['post'], permission_classes=[CanApproveAssessment])
    def approve(self, request, pk=None):
        return self.review(request, 'approved', 'assessment_approved')

    @action(detail=True, methods=['post'], url_path='request-revision', permission_classes=[CanRequestRevision])
    def revision(self, request, pk=None):
        return self.review(request, 'revision_requested', 'assessment_revision_requested')

    @action(detail=True, methods=['post'], url_path='send-to-field', permission_classes=[CanSendToField])
    def field(self, request, pk=None):
        return self.review(request, 'field_verification', 'assessment_sent_to_field')

    @action(detail=True, methods=['post'])
    def reopen(self, request, pk=None):
        return self.review(request, 'pending', 'assessment_reopened')

    @action(detail=True, methods=['patch'], permission_classes=[IsFieldTeam | CanReviewAssessment])
    @transaction.atomic
    def verify(self, request, pk=None):
        asset = self.get_object()
        if not isinstance(request.data.get('verified'), bool):
            raise ValidationError({'verified': 'Expected a boolean.'})
        asset.verified = request.data['verified']
        asset.save(update_fields=['verified'])
        log_action(request.user, 'assessment_verified' if asset.verified else 'assessment_unverified')
        return Response(Assessment(asset).data)

    @action(detail=False, methods=['get'], permission_classes=[CanExportAssessment])
    def export(self, request):
        fmt = request.query_params.get('format', 'csv')
        qs = self.get_queryset()
        if fmt == 'geojson':
            return Response(GeoAssessment(qs, many=True).data, content_type='application/geo+json')
        if fmt != 'csv':
            raise ValidationError('Expected csv or geojson.')
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = 'attachment; filename="assessments.csv"'
        writer = csv.writer(response)
        writer.writerow(Assessment.Meta.fields)
        for asset in qs.iterator():
            writer.writerow("'" + v if isinstance(v, str) and v.lstrip().startswith(('=', '+', '-', '@'))
                            else v for v in Assessment(asset).data.values())
        return response


class Dashboard(APIView):
    permission_classes = [CanReadGeoassets]

    def get(self, request):
        user = request.user
        role = user.role.role_name
        levels = [key for key, _ in SpatialAsset.DAMAGE_LEVELS]
        result = dict(total_damage=0, affected_regions=0, active_projects=0, estimated_budget=0,
                      field_tasks_count=0, hazards_active=0,
                      notifications_unread=user.notifications.filter(is_read=False).count())

        if role in ('engineer', 'gov_employee', 'admin'):
            damaged = Q(damage_level__in=['minor', 'major', 'destroyed'])
            counts = SpatialAsset.objects.aggregate(
                affected_regions=Count('p_code', distinct=True, filter=damaged),
                **{level: Count('pk', filter=Q(damage_level=level)) for level in levels},
            )
            result['affected_regions'] = counts.pop('affected_regions')
            result['damage_distribution'] = counts
            result['total_damage'] = counts['minor'] + counts['major'] + counts['destroyed']

        if role in ('gov_employee', 'donor', 'admin'):
            # TODO(costs): project status is absent from the current ERD.
            if any(field.name == 'status' for field in ReconstructionProject._meta.fields):
                active = ReconstructionProject.objects.filter(status__in=['approved', 'in_progress'])
                result.update(active.aggregate(
                    active_projects=Count('pk'), estimated_budget=Sum('allocated_budget', default=0)))

        if role != 'donor':
            tasks = FieldTask.objects.all()
            if role in ('field_team', 'engineer'):
                tasks = tasks.filter(assigned_user=user)
            result['field_tasks_count'] = tasks.count()

        if role in ('field_team', 'gov_employee', 'admin'):
            hazards = SecurityHazard.objects.filter(is_cleared=False)
            if role == 'field_team':
                hazards = hazards.filter(reported_by=user)
            result['hazards_active'] = hazards.count()
        return Response(result)
