from django.db.models import F
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.assessments.permissions import IsEngineer
from .models import ReconstructionProject


class EngineerPlans(APIView):
    permission_classes = [IsEngineer]

    def get(self, request):
        projects = ReconstructionProject.objects.filter(
            assigned_engineer=request.user, status__in=('final_approved', 'pending_analysis'))
        return Response(projects.order_by('-created_at').values(
            'id', 'project_name', 'scenario_id', 'status', 'p_code', 'allocated_budget', 'created_at',
            region_name=F('p_code__governorate_district'), scenario_name=F('scenario__scenario_name')))
