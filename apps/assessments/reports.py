"""Read-only projections for the two report tabs."""
from urllib.parse import urlsplit

from django.conf import settings
from django.core.files.storage import default_storage
from django.db.models import Case, CharField, Count, Exists, F, Max, OuterRef, Q, Subquery, Value, When
from django.db.models.fields.json import KT
from django.db.models.functions import Coalesce
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.costs.models import ReconstructionProject
from apps.geoassets.models import AdminBoundary
from .models import FieldTask, SecurityHazard
from .permissions import IsEngineer, IsFieldTeam, IsGovEmployee, field_task_scope


PROJECT_STATES = ('pending_analysis', 'final_approved', 'revision_approved', 'revision_rejected')


def image_url(request, path):
    path = path.strip().replace('\\', '/')
    if not path or path.startswith('//'):
        return None
    try:
        parts = urlsplit(path)
    except ValueError:
        return None
    if parts.scheme:
        return path if parts.scheme in ('http', 'https') and parts.hostname else None
    name = path.removeprefix(settings.MEDIA_URL).lstrip('/').removeprefix('media/')
    if not name or '..' in name.split('/'):
        return None
    return request.build_absolute_uri(default_storage.url(name))


def text_value(value):
    return value if isinstance(value, str) else None


class ProjectFilters(serializers.Serializer):
    p_code = serializers.UUIDField(required=False)
    sector = serializers.CharField(required=False)
    status = serializers.CharField(required=False)
    search = serializers.CharField(required=False, allow_blank=True)


class EmployeeReports(viewsets.ViewSet):
    permission_classes = [IsGovEmployee]

    # TODO: CRUD المشاريع (ReconstructionProject) لزميلتي؛ هذه القراءة فقط.
    def reports(self, request, summary=False):
        filters = ProjectFilters(data=request.query_params)
        filters.is_valid(raise_exception=True)
        params = filters.validated_data
        # Assigned plans have their own private engineer feed. Keep legacy metadata intact.
        projects = ReconstructionProject.objects.filter(assigned_engineer__isnull=True).annotate(
            region_id=KT('ai_priority_rationale__p_code'),
            sector=KT('ai_priority_rationale__sector'),
            stored_status=KT('ai_priority_rationale__status'),
            report_date=KT('ai_priority_rationale__created_at'),
            last_report_at=Max('report__created_at'),
        ).annotate(report_status=Case(
            When(stored_status__in=PROJECT_STATES, then=F('stored_status')),
            When(stored_status='approved', then=Value('final_approved')),
            default=Value('pending_analysis'), output_field=CharField(),
        ))
        region_id = params.get('p_code')
        if region_id:
            projects = projects.filter(region_id=str(region_id))
        if 'sector' in params:
            projects = projects.filter(sector=params['sector'])
        if 'status' in params:
            # Retain exact filters on legacy metadata such as draft.
            key = 'report_status' if params['status'] in PROJECT_STATES else 'stored_status'
            projects = projects.filter(**{key: params['status']})
        if params.get('search'):
            term = params['search']
            projects = projects.filter(Q(project_name__icontains=term) | Q(sector__icontains=term)
                                       | Q(pk__icontains=term) | Q(ai_priority_rationale__region__icontains=term))
        projects = list(projects.order_by(F('report_date').desc(nulls_last=True),
                                          F('last_report_at').desc(nulls_last=True), 'pk'))
        ids = {str(region_id)} if region_id else set()
        for project in projects:
            if project.region_id:
                try:
                    project.region_id = str(serializers.UUIDField().run_validation(project.region_id))
                    ids.add(project.region_id)
                except serializers.ValidationError:
                    project.region_id = None
        names = {str(pk): name for pk, name in AdminBoundary.objects.filter(pk__in=ids)
                 .values_list('pk', 'governorate_district')}
        rows = []
        for project in projects:
            info = project.ai_priority_rationale
            meta = info if isinstance(info, dict) else {}
            rows.append({
                'id': project.pk, 'project_name': project.project_name,
                'allocated_budget': str(project.allocated_budget) if project.allocated_budget is not None else None,
                'roi_score': project.roi_score,
                'p_code': project.region_id, 'p_code_name': names.get(project.region_id) or text_value(meta.get('region')),
                'sector': project.sector, 'status': project.report_status, 'created_at': project.report_date,
                'last_report_at': project.last_report_at, 'model_version': text_value(meta.get('model_version')),
                'damage_level': text_value(meta.get('damage_level')),
                'confidence': meta.get('confidence') if isinstance(meta.get('confidence'), (int, float, str)) else None,
                'project_details': text_value(info) or text_value(meta.get('project_details')) or text_value(meta.get('rationale')),
            })
        if summary:
            return Response({'region': names.get(str(region_id)), 'projects_count': len(rows),
                             'total_budget': sum(p.allocated_budget for p in projects if p.allocated_budget is not None),
                             'projects': rows})
        return Response(rows)

    def list(self, request):
        return self.reports(request)

    @action(detail=False)
    def summary(self, request):
        return self.reports(request, summary=True)


class FieldFilters(serializers.Serializer):
    search = serializers.CharField(required=False, allow_blank=True)
    assigned_user = serializers.UUIDField(required=False)
    p_code = serializers.UUIDField(required=False)
    status = serializers.ChoiceField(choices=FieldTask._meta.get_field('status').choices, required=False)


class FieldTeamReports(viewsets.ViewSet):
    permission_classes = [IsEngineer | IsFieldTeam | IsGovEmployee]

    def scoped_data(self, request):
        filters = FieldFilters(data=request.query_params)
        filters.is_valid(raise_exception=True)
        params = filters.validated_data
        tasks = FieldTask.objects.all()
        hazards = SecurityHazard.objects.all()
        if IsEngineer().has_permission(request, self):
            tasks = tasks.filter(field_task_scope(request.user))

        if IsFieldTeam().has_permission(request, self):
            tasks = tasks.filter(assigned_user=request.user)
            hazards = hazards.filter(reported_by=request.user)
        if 'assigned_user' in params:
            tasks = tasks.filter(assigned_user_id=params['assigned_user'])
        if 'p_code' in params:
            tasks = tasks.filter(asset__p_code_id=params['p_code'])
        tasks = tasks.filter(status=params.get('status', 'completed'))
        if params.get('search'):
            term = params['search']
            tasks = tasks.filter(
                Q(pk__icontains=term) | Q(asset__pk__icontains=term)
                | Q(assigned_user__username__icontains=term)
                | Q(asset__p_code__governorate_district__icontains=term)
                | Q(field_notes__icontains=term) | Q(security_warning__icontains=term)
            )
        if IsEngineer().has_permission(request, self):
            hazards = hazards.filter(Exists(tasks.filter(asset__geometry__intersects=OuterRef('geometry'))))
        return tasks, hazards

    def list(self, request):
        tasks, hazards = self.scoped_data(request)
        # No hazard FK. Count visible points inside the asset footprint.
        inside = hazards.filter(geometry__intersects=OuterRef('asset__geometry')).order_by()
        counts = inside.annotate(group_key=Value(1)).values('group_key').annotate(n=Count('pk')).values('n')
        rows = tasks.order_by(F('completed_at').desc(nulls_last=True), '-created_at', 'pk').values(
            'approved_report__id',
            'id', 'assigned_user', 'security_warning', 'drone_image_path', 'status',
            'field_notes', 'observed_damage', 'created_at', 'completed_at', 'asset_id',
            assigned_user_name=F('assigned_user__username'), p_code=F('asset__p_code_id'),
            p_code_name=F('asset__p_code__governorate_district'), area_sqm=F('asset__area_sqm'),
            damage_level=F('asset__damage_level'), confidence=F('asset__confidence'),
            hazards_count=Coalesce(Subquery(counts), 0),
        )
        for row in rows:
            row['asset'] = row['asset_id']
            row['drone_image_url'] = image_url(request, row['drone_image_path'])
        return Response(rows)

    @action(detail=False)
    def summary(self, request):
        tasks, hazards = self.scoped_data(request)
        totals = tasks.aggregate(tasks_completed=Count('pk', filter=Q(status='completed')),
                                 regions_covered=Count('asset__p_code', distinct=True))
        totals.update(hazards.aggregate(hazards_reported=Count('pk'),
                                        hazards_cleared=Count('pk', filter=Q(is_cleared=True))))
        return Response(totals)
