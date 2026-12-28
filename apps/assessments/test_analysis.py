from decimal import Decimal

from django.contrib.gis.geos import Polygon
from rest_framework.test import APITestCase

from apps.accounts.models import User, Role
from apps.geoassets.models import SpatialAsset, AdminBoundary
from .models import AuditLog, FieldTask, ProcessingJob


class AnalysisTests(APITestCase):
    root = '/api/assessments/damage-assessments/'

    @classmethod
    def setUpTestData(cls):
        for role in ('engineer', 'gov_employee', 'field_team', 'donor', 'admin'):
            setattr(cls, role, User.objects.create(
                username=role, email=role+'@example.org', role=Role.objects.get(role_name=role)))

    def setUp(self):
        self.client.force_authenticate(self.engineer)

    def asset(self):
        self.item = SpatialAsset.objects.create(
            area_sqm=Decimal('100.00'), geometry=Polygon.from_bbox((36, 34, 37, 35)),
            p_code=AdminBoundary.objects.create(p_code='SY01', governorate_district='test'),
            damage_level='major')
        self.url = self.root + str(self.item.pk) + '/'

    def test_empty(self):
        self.assertEqual(self.client.get(self.root).json(), [])
        self.assertEqual(self.client.get(self.root+'export/?format=geojson').json()['features'], [])
        self.assertEqual(len(self.client.get(self.root+'export/?format=csv').content.splitlines()), 1)

    def test_no_separate_estimate_route(self):
        self.asset()
        self.assertEqual(self.client.get(self.url + 'cost/').status_code, 404)

    def test_flow(self):
        self.asset()
        response = self.client.post(self.root+'run/', dict(
            asset_id=self.item.pk, before_image_path='old.png', after_image_path='new.png'))
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['status'], 'pending')
        job = ProcessingJob.objects.get()
        self.assertEqual(job.asset_id, self.item.id)
        self.assertIsNone(self.client.get(self.url).json()['spatial_confidence'])
        self.item.refresh_from_db()
        self.item.spatial_confidence = Decimal('75.00')
        self.item.probabilities = {'major': 0.9, 'minor': 0.1}
        self.item.save()
        job.status = 'completed'
        job.save()
        data = self.client.post(self.url+'approve/').json()
        self.assertNotIn('estimated_cost', data)
        self.assertEqual(data['reviewed_by'], str(self.engineer.pk))
        self.assertTrue(data['reviewed_at'])
        self.assertEqual(data['probabilities']['major'], 0.9)
        self.assertEqual(data['spatial_confidence'], '75.00')
        self.assertEqual(self.client.post(self.url+'request-revision/', {'notes': 'check'}).json()['engineer_notes'], 'check')
        self.assertTrue(self.gov_employee.notifications.filter(notification_type='assessment_revision_requested').exists())
        self.client.post(self.url+'send-to-field/', {'reason': 'inspect', 'assigned_user': self.field_team.pk})
        self.assertTrue(FieldTask.objects.filter(asset=self.item, security_warning='inspect', assigned_user=self.field_team).exists())
        self.assertEqual(self.field_team.notifications.count(), 1)
        self.assertEqual(AuditLog.objects.filter(action_type__startswith='assessment_').count(), 3)
        self.assertEqual(self.client.post(self.url+'reopen/', {}).status_code, 400)
        for role in (self.donor, self.admin, self.field_team):
            self.client.force_authenticate(role)
            self.assertEqual(self.client.post(self.url+'approve/').status_code, 403)
            self.assertEqual(self.client.get(self.root+'export/?format=csv').status_code, 403)
        self.client.force_authenticate(self.gov_employee)
        self.assertEqual(self.client.get(self.url).status_code, 200)
