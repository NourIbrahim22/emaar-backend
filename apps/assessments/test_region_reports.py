from base64 import b64decode
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.files.uploadedfile import SimpleUploadedFile
from django.contrib.gis.geos import Polygon
from rest_framework.test import APITestCase

from apps.accounts.models import Role, User
from apps.geoassets.models import AdminBoundary, SpatialAsset
from .models import FieldTask, RegionDamageReport, SmartNotification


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

    def test_approved_field_report(self):
        task = FieldTask.objects.create(asset=self.asset, assigned_user=self.field_team, created_by=self.engineer)
        payload = {'field_task': task.pk, 'recipient': self.gov_employee.pk, 'notes': 'approved'}
        self.client.force_authenticate(self.engineer)
        self.assertEqual(self.client.post(self.url, payload).status_code, 400)
        self.client.force_authenticate(self.field_team)
        url = f'/api/assessments/field-tasks/{task.pk}/complete/'
        with TemporaryDirectory() as media, self.settings(MEDIA_ROOT=media):
            bad = SimpleUploadedFile('bad.png', b'not a photo')
            self.assertEqual(self.client.patch(url, {'image': bad}, format='multipart').status_code, 400)
            png = b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFgAI/ScL+WQAAAABJRU5ErkJggg==')
            photo = SimpleUploadedFile('test.png', png, content_type='image/png')
            res = self.client.patch(url, {'image': photo, 'notes': 'verified', 'observed_damage': 'minor'},
                                    format='multipart')
            self.assertEqual(res.status_code, 200)
            path = res.json()['drone_image_path']
            self.assertEqual((Path(media)/path).read_bytes(), png)
            other = User.objects.create(username='second', email='second@example.org', role=self.engineer.role)
            self.client.force_authenticate(other)
            self.assertEqual(self.client.post(self.url, payload).status_code, 404)
            self.client.force_authenticate(self.engineer)
            self.assertEqual(self.client.post(self.url, payload).status_code, 201)
            self.assertEqual(self.client.post(self.url, payload).status_code, 409)
            self.client.force_authenticate(self.gov_employee)
            row, = self.client.get(self.url).json()
            self.assertTrue(row['field_image_url'].endswith(path))
            self.assertEqual(row['results']['analyzed'], 0)
            field = row['results']['verification']
            self.assertIsNone(field['damage_level'])
            self.assertEqual(field['field_notes'], 'verified')
            self.assertEqual(field['observed_damage'], 'minor')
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
