from uuid import uuid4

from django.contrib.gis.geos import Polygon
from rest_framework.test import APITestCase

from apps.accounts.models import Role, User
from apps.costs.models import PlanningScenario, ReconstructionProject
from apps.geoassets.models import AdminBoundary, SpatialAsset
from .models import AuditLog, SmartNotification


class PriorityPlanTests(APITestCase):
    notices = '/api/assessments/notifications/'
    feed = '/api/costs/engineer-plans/'

    def setUp(self):
        for name in ('gov_employee', 'admin', 'engineer', 'other', 'field_team', 'donor'):
            role, _ = Role.objects.get_or_create(role_name='engineer' if name == 'other' else name)
            setattr(self, name, User.objects.create(username=name, email=name+'@example.org', role=role))
        self.region = AdminBoundary.objects.create(p_code='SY01', governorate_district='test')
        self.asset = SpatialAsset.objects.create(p_code=self.region, area_sqm=50,
                                                geometry=Polygon.from_bbox((36, 34, 37, 35)))
        self.approve = f'/api/costs/planning-scenarios/{uuid4()}/approve/'
        self.plan = dict(region_pcode=str(self.region.pk), engineer=str(self.engineer.pk),
                         weights=dict(damage=30, population=25, strategic=20, cost=15, accessibility=10))
        self.notice = dict(recipient=str(self.engineer.pk), notification_type='analysis_needed',
                           message_content='analysis', related_region=str(self.region.pk))
        self.client.force_authenticate(self.gov_employee)

    def test_delivery_and_access(self):
        self.assertEqual(self.client.post(self.notices, self.notice, format='json').status_code, 201)
        self.asset.damage_level = 'major'
        self.asset.save()
        res = self.client.post(self.approve, self.plan, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(self.client.post(self.approve, self.plan, format='json').status_code, 200)
        project = ReconstructionProject.objects.get()
        self.assertIsNone(project.allocated_budget)
        self.assertEqual(str(project.pk), res.json()['project_id'])
        self.assertEqual(project.scenario.created_by, self.gov_employee)
        self.assertEqual(project.scenario.tested_weights, self.plan['weights'])
        self.assertEqual(project.scenario.status, 'final_approved')
        self.assertEqual(SmartNotification.objects.count(), 2)
        self.assertTrue({'plan_approved', 'project_created', 'notification_sent'}.issubset(
            AuditLog.objects.values_list('action_type', flat=True)))
        for user in (self.gov_employee, self.admin, self.donor, self.field_team):
            self.client.force_authenticate(user)
            self.assertEqual(self.client.get(self.feed).status_code, 403)
            self.assertEqual(self.client.get(self.notices).json(), [])
            if user in (self.gov_employee, self.admin):
                self.assertEqual(self.client.get('/api/assessments/employee-reports/').json(), [])
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(self.feed).json(), [])
        self.assertEqual(self.client.get(self.notices).json(), [])
        self.client.force_authenticate(self.engineer)
        self.assertEqual(self.client.get(self.feed).json()[0]['id'], str(project.pk))
        rows = self.client.get(self.notices).json()
        self.assertEqual({row['notification_type'] for row in rows}, {'analysis_needed', 'project_created'})
        self.assertTrue(all(not row['is_read'] and row['related_region_name'] == 'test' for row in rows))

    def test_rejections(self):
        self.assertEqual(self.client.post(self.approve, self.plan, format='json').status_code, 400)
        self.assertFalse(PlanningScenario.objects.exists())
        self.plan['weights']['damage'] = 35
        self.assertEqual(self.client.post(self.approve, self.plan, format='json').status_code, 400)
        self.notice['recipient'] = str(self.admin.pk)
        self.assertEqual(self.client.post(self.notices, self.notice, format='json').status_code, 400)
        for user in (self.admin, self.engineer, self.donor, self.field_team):
            self.client.force_authenticate(user)
            for url in (self.approve, self.notices):
                self.assertEqual(self.client.post(url, {}, format='json').status_code, 403)
