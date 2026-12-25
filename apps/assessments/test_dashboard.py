from django.contrib.gis.geos import Point, Polygon
from rest_framework.test import APITestCase

from apps.accounts.models import Role, User
from apps.costs.models import ReconstructionProject
from apps.geoassets.models import AdminBoundary, SpatialAsset
from .models import AuditLog, FieldTask, SecurityHazard, SmartNotification


class DashboardTests(APITestCase):
    base = '/api/assessments/'

    @classmethod
    def setUpTestData(cls):
        for role in ('engineer', 'gov_employee', 'field_team', 'donor', 'admin'):
            setattr(cls, role, User.objects.create(
                username=role, email=role+'@example.org', role=Role.objects.create(role_name=role)))

    def dashboard(self, user):
        self.client.force_authenticate(user)
        response = self.client.get(self.base+'dashboard/')
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_empty(self):
        for role in ('engineer', 'gov_employee', 'field_team', 'donor', 'admin'):
            data = self.dashboard(getattr(self, role))
            self.assertFalse(any(data.pop('damage_distribution', {}).values()))
            self.assertFalse(any(data.values()))
        for url in ('/api/geo/assets/', self.base+'hazards/'):
            self.assertEqual(self.client.get(url).json()['features'], [])
        for name in ('notifications/', 'field-tasks/'):
            self.assertEqual(self.client.get(self.base+name).json(), [])

    def test_scopes_and_filters(self):
        a = AdminBoundary.objects.create(p_code='SY01', governorate_district='First')
        b = AdminBoundary.objects.create(p_code='SY02', governorate_district='Second')
        for level in ('minor', 'major', 'destroyed', 'intact', None):
            asset = SpatialAsset.objects.create(
                p_code=b if level in ('intact', None) else a,
                area_sqm=10, geometry=Polygon.from_bbox((36, 34, 37, 35)),
                verified=level == 'major', damage_level=level)
        ReconstructionProject.objects.create(project_name='Unclassified', allocated_budget=500)
        other = User.objects.create(username='second', email='second@example.org', role=self.field_team.role)
        task = FieldTask.objects.create(asset=asset, assigned_user=self.field_team)
        FieldTask.objects.create(asset=asset, assigned_user=other)
        for reporter in (other, self.field_team):
            for cleared in (False, True):
                SecurityHazard.objects.create(reported_by=reporter, is_cleared=cleared,
                                              geometry=Point(36, 34), hazard_type='mine')
        data = self.dashboard(self.admin)
        self.assertEqual(data['damage_distribution'], dict(minor=1, major=1, intact=1, destroyed=1))
        self.assertEqual((data['total_damage'], data['affected_regions']), (3, 1))
        self.assertEqual((data['active_projects'], data['estimated_budget']), (0, 0))
        self.assertEqual(data['hazards_active'], 2)
        for params, expected in [
            ({'search': 'first'}, 3), ({'search': str(asset.pk)}, 1),
            ({'verified': 'false'}, 4), ({'verified': 'true', 'p_code': a.pk}, 1),
            ({'damage_level': 'minor'}, 1), ({'p_code': b.pk}, 2),
        ]:
            features = self.client.get('/api/geo/assets/', params).json()['features']
            self.assertEqual(len(features), expected)
        created = self.client.post(self.base+'field-tasks/', {
            'asset': asset.pk, 'assigned_user': self.engineer.pk})
        self.assertEqual(created.status_code, 201)
        self.assertEqual(self.dashboard(self.engineer)['field_tasks_count'], 1)
        params = dict(assigned_user=self.engineer.pk, asset=asset.pk, status='pending')
        self.assertEqual(len(self.client.get(self.base+'field-tasks/', params).json()), 1)
        self.assertEqual(self.dashboard(self.gov_employee)['hazards_active'], 2)
        self.assertEqual(self.dashboard(self.admin)['field_tasks_count'], 3)
        data = self.dashboard(self.donor)
        self.assertNotIn('damage_distribution', data)
        self.assertFalse(data['field_tasks_count'] or data['hazards_active'] or data['total_damage'])
        self.assertEqual(self.client.get(self.base+'hazards/').status_code, 403)
        self.assertEqual(self.client.get(self.base+'field-tasks/').status_code, 403)
        self.assertEqual(self.dashboard(self.field_team)['hazards_active'], 1)
        hazards = self.client.get(self.base+'hazards/?is_cleared=false&hazard_type=mine')
        self.assertEqual(len(hazards.json()['features']), 1)
        self.assertEqual(self.client.get(self.base+'field-tasks/?assigned_user='+str(other.pk)).json(), [])
        self.client.patch(self.base+f'field-tasks/{task.pk}/complete/')
        self.assertTrue(AuditLog.objects.filter(action_type='field_task_completed').exists())
        self.assertEqual(len(self.client.get(self.base+'field-tasks/my/?status=completed').json()), 1)
        self.assertEqual(self.client.get(self.base+'field-tasks/?status=pending').json(), [])
        SmartNotification.objects.create(recipient=self.field_team, is_read=True,
                                         notification_type='read', message_content='test')
        unread = self.client.get(self.base+'notifications/?is_read=false').json()
        self.assertEqual(len(unread), 2)
        self.assertEqual(self.dashboard(self.field_team)['notifications_unread'], len(unread))
