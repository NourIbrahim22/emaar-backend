from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .smart_assistant import SmartAssistant
from .reviews import AssessmentViewSet, Dashboard
from .reports import EmployeeReports, FieldTeamReports
from .region_reports import RegionReports
from .material_prices import MaterialPrices
from .views import (
    AuditLogListView,
    FieldTaskViewSet,
    ProcessingJobViewSet,
    SecurityHazardViewSet,
    SmartNotificationListView,
    SmartNotificationMarkReadView,
)

router = DefaultRouter()
router.register('region-damage-reports', RegionReports, basename='region-damage-reports')
router.register('material-prices', MaterialPrices, basename='material-prices')
router.register('employee-reports', EmployeeReports, basename='employee-reports')
router.register('field-team-reports', FieldTeamReports, basename='field-team-reports')
router.register('damage-assessments', AssessmentViewSet, basename='assessment')
router.register('field-tasks', FieldTaskViewSet, basename='field-tasks')
router.register('processing-jobs', ProcessingJobViewSet, basename='processing-jobs')
router.register('hazards', SecurityHazardViewSet, basename='hazards')

urlpatterns = [
    path('smart-assistant/', SmartAssistant.as_view(), name='smart-assistant'),
    path('dashboard/', Dashboard.as_view()),
    path('audit-logs/', AuditLogListView.as_view(), name='audit-logs'),
    path('notifications/', SmartNotificationListView.as_view(), name='notifications'),
    path('notifications/<uuid:pk>/read/', SmartNotificationMarkReadView.as_view(), name='notification-read'),
    path('', include(router.urls)),
]
