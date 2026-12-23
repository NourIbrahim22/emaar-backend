from django.urls import path
from .views import AdminUnitListView, BuildingListView, BuildingDetailView

urlpatterns = [
    path('admin-units/', AdminUnitListView.as_view(), name='admin-units'),
    path('buildings/', BuildingListView.as_view(), name='buildings'),
    path('buildings/<int:pk>/', BuildingDetailView.as_view(), name='building-detail'),
]