"""Append-only material price snapshots. Project CRUD remains in the costs workstream."""
from decimal import Decimal

from django.db import transaction
from django.db.models import F, Q, Window
from django.db.models.functions import RowNumber
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import BasePermission, SAFE_METHODS
from rest_framework.response import Response

from apps.costs.models import MaterialPrice
from .utils import log_action


class MaterialPriceAccess(BasePermission):
    def has_permission(self, request, view):
        role = getattr(getattr(request.user, 'role', None), 'role_name', None)
        return role == 'engineer' or (request.method in SAFE_METHODS and role in ('gov_employee', 'admin'))


class MaterialPriceSerializer(serializers.ModelSerializer):
    class Meta:
        model = MaterialPrice
        fields = ('id', 'material_name', 'unit_price', 'engineering_coefficient', 'snapshot_timestamp',
                  'unit', 'stock', 'source', 'effective_date', 'previous_price')
        read_only_fields = ('id', 'snapshot_timestamp')
        extra_kwargs = {
            'unit_price': {'min_value': Decimal('0')},
            'previous_price': {'min_value': Decimal('0')},
            'stock': {'min_value': Decimal('0')},
            'engineering_coefficient': {'min_value': Decimal('0.001'), 'default': Decimal('1.000')},
        }


class MaterialPrices(mixins.ListModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    serializer_class = MaterialPriceSerializer
    permission_classes = [MaterialPriceAccess]
    queryset = MaterialPrice.objects.order_by('-snapshot_timestamp', '-pk')

    def get_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params
        name = params.get('material_name', '').strip()
        if name:
            qs = qs.filter(material_name=name)
        if self.action == 'latest':
            # Select the current row before searching so an old source cannot revive a stale price.
            ids = qs.order_by('material_name', '-snapshot_timestamp', '-pk').distinct('material_name').values('pk')
            qs = qs.filter(pk__in=ids)
        search = params.get('search', '').strip()
        if search:
            qs = qs.filter(Q(material_name__icontains=search) | Q(source__icontains=search))
        return qs

    @transaction.atomic
    def perform_create(self, serializer):
        snapshot = serializer.save()
        log_action(self.request.user, 'material_price_updated', snapshot.pk)

    @action(detail=False)
    def latest(self, request):
        return self.list(request)

    @action(detail=False)
    def history(self, request):
        qs = self.get_queryset()
        # The card grid requests a small series per material in one round trip.
        if 'limit' in request.query_params:
            limit = serializers.IntegerField(min_value=1, max_value=100).run_validation(request.query_params['limit'])
            qs = qs.annotate(position=Window(
                RowNumber(), partition_by=[F('material_name')],
                order_by=[F('snapshot_timestamp').desc(), F('pk').desc()],
            )).filter(position__lte=limit)
        return Response(self.get_serializer(qs.order_by('snapshot_timestamp', 'pk'), many=True).data)


# TODO: Coordinate deletion/retention and exchange rates with the costs CRUD owner.
# Celery, AI, MCDA, Redis, MinIO and HDX/OSM integrations remain separate.
