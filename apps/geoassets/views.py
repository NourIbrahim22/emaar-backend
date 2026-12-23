from django.shortcuts import render
from rest_framework import generics, filters
from rest_framework.permissions import IsAuthenticated
from django_filters.rest_framework import DjangoFilterBackend

from .models import AdminUnit, Building
from .serializers import AdminUnitSerializer, BuildingGeoSerializer


class AdminUnitListView(generics.ListAPIView):
    queryset = AdminUnit.objects.all()
    serializer_class = AdminUnitSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [filters.SearchFilter]
    search_fields = ['name', 'pcode']


class BuildingListView(generics.ListAPIView):
    queryset = Building.objects.select_related('admin_unit').all()
    serializer_class = BuildingGeoSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_fields = ['damage_level', 'verified', 'admin_unit']
    search_fields = ['osm_id']


class BuildingDetailView(generics.RetrieveAPIView):
    queryset = Building.objects.select_related('admin_unit').all()
    serializer_class = BuildingGeoSerializer
    permission_classes = [IsAuthenticated]
    