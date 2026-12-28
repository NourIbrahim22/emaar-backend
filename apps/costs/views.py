from decimal import Decimal
from types import SimpleNamespace

from django.db import transaction
from django.db.models import F
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import User
from apps.assessments.models import SmartNotification
from apps.assessments.permissions import CanSubmitPlan, IsEngineer
from apps.assessments.utils import log_action
from apps.geoassets.models import AdminBoundary
from .models import PlanningScenario, ReconstructionProject
from .services import estimate_cost


class ApprovalInput(serializers.Serializer):
    region_pcode = serializers.PrimaryKeyRelatedField(queryset=AdminBoundary.objects.all())
    scenario_name = serializers.CharField(max_length=200, required=False)
    engineer = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.filter(is_active=True, role__role_name='engineer'), required=False)
    weights = serializers.DictField(child=serializers.DecimalField(
        max_digits=7, decimal_places=4, min_value=0, max_value=100))

    def validate_weights(self, weights):
        if (set(weights) != {'damage', 'population', 'strategic', 'cost', 'accessibility'}
                or abs(sum(weights.values()) - 100) > Decimal('0.01')):
            raise serializers.ValidationError('يجب أن يكون مجموع الأوزان الخمسة 100٪.')
        return {key: float(value) for key, value in weights.items()}


class ApproveScenario(APIView):
    permission_classes = [CanSubmitPlan]

    @transaction.atomic
    def post(self, request, pk):
        form = ApprovalInput(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        region = AdminBoundary.objects.select_for_update().get(pk=data['region_pcode'].pk)
        # A local draft UUID is also the retry key. Never overwrite another user's plan.
        scenario, created = PlanningScenario.objects.select_for_update().get_or_create(
            pk=pk, defaults=dict(created_by=request.user, tested_weights=data['weights'],
                                 scenario_name=data.get('scenario_name', region.governorate_district)))
        if scenario.created_by_id != request.user.pk:
            return Response({'detail': 'لا تملك هذه الخطة.'}, status=403)
        engineer = data.get('engineer') or User.objects.filter(
            role__role_name='engineer', is_active=True).order_by('username').first()
        if not engineer:
            raise serializers.ValidationError({'detail': 'لا يوجد مهندس نشط.'})
        if not created and scenario.status == 'final_approved':
            project = ReconstructionProject.objects.filter(
                scenario=scenario, assigned_engineer=engineer, p_code=region).first()
            if project and scenario.tested_weights == data['weights']:
                return Response(dict(scenario_id=pk, project_id=project.pk, status=scenario.status))
            return Response({'detail': 'هذه الخطة معتمدة مسبقاً.'}, status=409)
        if scenario.status not in ('draft', 'revision_requested', 'pending_analysis'):
            raise serializers.ValidationError({'detail': 'حالة الخطة لا تسمح بالاعتماد.'})

        # Lock only the selected region's assets, without loading their geometries.
        assets = region.assets.select_for_update().values_list('damage_level', 'area_sqm')
        areas = {}
        for level, area in assets:
            if not (level or '').strip():
                raise serializers.ValidationError({'detail': 'بانتظار تحليل الأضرار.'})
            areas[level] = areas.get(level, 0) + area
        if not areas:
            raise serializers.ValidationError({'detail': 'لا توجد أصول في المنطقة.'})
        # Estimate by damage class to avoid one price query per building.
        budget = sum(estimate_cost(SimpleNamespace(damage_level=level, area_sqm=area))['total_cost']
                     for level, area in areas.items())
        if budget >= 10 ** 12:
            raise serializers.ValidationError({'detail': 'التقدير يتجاوز حد ميزانية المشروع.'})
        scenario.tested_weights = data['weights']
        scenario.scenario_name = data.get('scenario_name', scenario.scenario_name)
        scenario.status = 'final_approved'
        scenario.save()
        project = ReconstructionProject.objects.create(
            scenario=scenario, project_name=scenario.scenario_name, allocated_budget=budget,
            p_code=region, assigned_engineer=engineer, status=scenario.status)
        log_action(request.user, 'plan_approved', scenario.pk)
        log_action(request.user, 'project_created', project.pk)
        SmartNotification.objects.create(
            recipient=engineer, notification_type='project_created', related_region=region,
            message_content=f'تم اعتماد الخطة وإنشاء المشروع «{project.project_name}» في {region.governorate_district}')
        return Response(dict(scenario_id=pk, project_id=project.pk, status=scenario.status), status=201)


class EngineerPlans(APIView):
    permission_classes = [IsEngineer]

    def get(self, request):
        projects = ReconstructionProject.objects.filter(
            assigned_engineer=request.user, status__in=('final_approved', 'pending_analysis'))
        return Response(projects.order_by('-created_at').values(
            'id', 'project_name', 'scenario_id', 'status', 'p_code', 'allocated_budget', 'created_at',
            region_name=F('p_code__governorate_district'), scenario_name=F('scenario__scenario_name')))
