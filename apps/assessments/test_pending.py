from django.contrib.gis.geos import Polygon
from rest_framework.test import APITestCase

from apps.accounts.models import Role, User
from apps.geoassets.models import AdminBoundary, SpatialAsset
from .models import ProcessingJob


class PendingAssessmentTests(APITestCase):
    root = '/api/assessments/damage-assessments/'

    def setUp(self):
        self.engineer = User.objects.create(
            username='reviewer', role=Role.objects.create(role_name='engineer'))
        self.client.force_authenticate(self.engineer)
        self.region = AdminBoundary.objects.create(p_code='SY02', governorate_district='Aleppo')
        self.url = self.root + 'pending/'

    def asset(self, status='pending', level=None):
        return SpatialAsset.objects.create(status=status, damage_level=level, p_code=self.region,
                                           area_sqm=50, geometry=Polygon.from_bbox((36, 34, 37, 35)))

    def test_list_filters_and_count(self):
        asset = self.asset()
        self.asset('revision_requested', 'major')
        self.asset('field_verification')
        self.asset('approved', 'major')
        self.asset('', 'minor')
        self.asset('')
        ProcessingJob.objects.create(asset=asset, initiated_by=self.engineer,
                                     job_type='damage_detection', minio_source_path='test.png')
        rows = self.client.get(self.url).json()
        self.assertEqual(rows[0]['id'], str(asset.pk))
        self.assertIsNone(rows[0]['damage_level'])
        self.assertIsNotNone(rows[0]['last_activity'])
        for params, expected in [
            ({}, 4), ({'include_approved': 'true'}, 5), ({'status': 'approved'}, 0),
            ({'status': 'pending'}, 2), ({'damage_level': 'null'}, 2),
            ({'damage_level': 'major', 'status': 'revision_requested'}, 1),
            ({'p_code': self.region.pk, 'search': 'aleppo'}, 4),
            ({'search': str(asset.pk)}, 1), ({'search': 'unknown'}, 0),
        ]:
            with self.subTest(params=params):
                self.assertEqual(len(self.client.get(self.url, params).json()), expected)
                self.assertEqual(self.client.get(self.url+'count/', params).json(), {'count': expected})
        self.assertEqual(self.client.get(self.url, {'p_code': 'invalid'}).status_code, 400)

    def test_detail_approval_and_reopening(self):
        asset = self.asset(level='minor')
        url = self.root + str(asset.pk) + '/'
        detail = self.client.get(url).json()
        self.assertEqual(detail['p_code_name'], 'Aleppo')
        self.assertEqual(detail['p_code'], str(self.region.pk))
        self.assertEqual(detail['area_sqm'], '50.00')
        self.assertEqual(self.client.post(url+'approve/').status_code, 200)
        self.assertEqual(self.client.get(self.url).json(), [])
        self.assertEqual(self.client.post(url+'reopen/', {'reason': 'recheck'}).status_code, 200)
        self.assertEqual(self.client.get(self.url+'count/').json(), {'count': 1})

    def test_permissions(self):
        self.engineer.role = Role.objects.create(role_name='field_team')
        self.engineer.save()
        for url in (self.url, self.url+'count/'):
            self.assertEqual(self.client.get(url).status_code, 403)
