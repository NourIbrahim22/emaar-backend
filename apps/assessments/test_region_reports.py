from django.contrib.gis.geos import Polygon
from rest_framework.test import APITestCase

from apps.accounts.models import Role, User
from apps.geoassets.models import AdminBoundary, SpatialAsset
from .models import RegionDamageReport, SmartNotification


class RegionReportsTest(APITestCase):
    url = '/api/assessments/region-damage-reports/'

    def setUp(self):
        for name in ('engineer', 'gov_employee', 'other', 'field_team', 'donor', 'admin'):
            role, _ = Role.objects.get_or_create(role_name='gov_employee' if name == 'other' else name)
            setattr(self, name, User.objects.create(username=name, email=name+'@example.org', role=role))
        region = AdminBoundary.objects.create(p_code='SY01', governorate_district='test')
        self.asset = SpatialAsset.objects.create(p_code=region, area_sqm=50,
                                                geometry=Polygon.from_bbox((36, 34, 37, 35)))
        self.data = {'region': region.pk, 'recipient': self.gov_employee.pk, 'notes': 'check',
                     'results': {'major': 999}, 'sender': self.admin.pk}

    def test_delivery(self):
        self.client.force_authenticate(self.engineer)
        self.assertEqual(self.client.post(self.url, self.data, format='json').status_code, 400)
        self.asset.damage_level = 'major'
        self.asset.save()
        self.assertEqual(self.client.get(self.url+'options/').json()['regions'][0]['major'], 1)
        self.assertEqual(self.client.post(self.url, self.data, format='json').status_code, 201)
        self.assertEqual(SmartNotification.objects.get().recipient, self.gov_employee)
        self.asset.damage_level = 'minor'
        self.asset.save()
        self.client.force_authenticate(self.gov_employee)
        row, = self.client.get(self.url).json()
        self.assertEqual(row['results']['major'], 1)
        self.assertEqual(row['engineer'], 'engineer')
        self.assertEqual(row['notes'], 'check')
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(self.url).json(), [])

    def test_permissions(self):
        for user in (self.gov_employee, self.admin, self.field_team, self.donor):
            self.client.force_authenticate(user)
            self.assertEqual(self.client.post(self.url, self.data, format='json').status_code, 403)
            self.assertEqual(self.client.get(self.url+'options/').status_code, 403)
            if user != self.gov_employee:
                self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.force_authenticate(self.engineer)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.data['recipient'] = self.admin.pk
        self.assertEqual(self.client.post(self.url, self.data, format='json').status_code, 400)
        self.assertFalse(RegionDamageReport.objects.exists())
