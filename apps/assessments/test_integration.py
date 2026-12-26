from django.contrib.gis.geos import Point, Polygon
from django.test import override_settings
from rest_framework.test import APITestCase

from apps.accounts.models import Role, User
from apps.costs.models import (PlanningScenario, ReconstructionProject, MaterialPrice,
                               ProjectBOQ, FundingAllocation)
from apps.geoassets.models import AdminBoundary, SpatialAsset, VitalFacility
from .models import AuditLog, ProcessingJob


class IntegrationTests(APITestCase):
    def setUp(self):
        for role in ('engineer', 'field_team', 'gov_employee', 'donor'):
            setattr(self, role, User.objects.create_user(
                username=role, email=f'{role}@example.org', password='Test-Only_1982',
                role=Role.objects.get(role_name=role)))
        region = AdminBoundary.objects.create(p_code='SY01', governorate_district='Test')
        self.asset = SpatialAsset.objects.create(p_code=region, area_sqm=5, damage_level='major',
                                                 geometry=Polygon.from_bbox((36, 34, 37, 35)))
        VitalFacility.objects.create(p_code=region, geometry=Point(36, 34), facility_type='school')

    @override_settings(DEBUG=True)
    def test_auth(self):
        base = '/api/accounts/'
        for name in (self.engineer.email, self.engineer.username):
            tokens = self.client.post(base+'login/', {'username': name, 'password': 'Test-Only_1982'})
            self.assertEqual(tokens.status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION='Bearer '+tokens.data['access'])
        self.assertEqual(self.client.get(base+'me/').data['role_name'], 'engineer')
        self.assertTrue(self.client.patch(base+'me/2fa/', {'is_2fa_enabled': True}, format='json').data['is_2fa_enabled'])
        body = {'refresh': tokens.data['refresh']}
        self.assertEqual(self.client.post(base+'refresh/', body).status_code, 200)
        self.assertEqual(self.client.post(base+'logout/', body).status_code, 200)
        self.assertEqual(self.client.post(base+'refresh/', body).status_code, 401)
        token = self.client.post(base+'password-reset/', {'email': self.engineer.email}).data['reset_token']
        body = {'token': token, 'new_password': 'RenewedTest_783!'}
        for expected in (200, 400):
            self.assertEqual(self.client.post(base+'password-reset/confirm/', body).status_code, expected)

    def test_review(self):
        base = '/api/assessments/'
        root = base+'damage-assessments/'
        url = root+str(self.asset.pk)+'/'
        self.client.force_authenticate(self.engineer)
        for endpoint in ('assets', 'facilities'):
            data = self.client.get('/api/geo/'+endpoint+'/').json()
            self.assertEqual(data['type'], 'FeatureCollection')
            self.assertTrue(data['features'][0]['geometry'])
        self.assertEqual(self.client.get(base+'dashboard/').data['total_damage'], 1)
        result = self.client.post(root+'run/', dict(asset_id=self.asset.pk, before_image_path='old', after_image_path='new'))
        self.assertEqual(result.status_code, 201)
        job = ProcessingJob.objects.get()
        job.status = 'completed'
        job.save()
        job.save()
        self.assertEqual(self.engineer.notifications.count(), 1)
        self.assertEqual(self.client.get(url).data['after_image_path'], 'new')
        self.assertEqual(self.client.post(url+'approve/').status_code, 200)
        self.client.force_authenticate(self.gov_employee)
        for path, event, body in [
            ('approve', 'approved', {}), ('reopen', 'reopened', {'reason': 'check'}),
            ('request-revision', 'revision_requested', {}),
            ('send-to-field', 'sent_to_field', {'assigned_user': self.field_team.pk})]:
            self.assertEqual(self.client.post(url+path+'/', body).status_code, 200)
            self.assertTrue(AuditLog.objects.filter(action_type='assessment_'+event).exists())
        self.assertTrue(self.client.get(base+'audit-logs/').data[0]['user_name'])
        self.assertEqual(self.client.get(root+'export/?format=geojson').data['type'], 'FeatureCollection')
        self.assertIn(b'confidence', self.client.get(root+'export/?format=csv').content)
        self.client.force_authenticate(self.donor)
        self.assertEqual(self.client.patch(url+'verify/', {'verified': True}, format='json').status_code, 403)
        self.client.force_authenticate(self.field_team)
        self.assertEqual(self.client.patch(url+'verify/', {'verified': True}, format='json').status_code, 200)
        task = self.client.get(base+'field-tasks/my/').json()[0]
        task_url = base+'field-tasks/'+task['id']+'/'
        self.assertEqual(self.client.patch(task_url, {'assigned_user': None}, format='json').status_code, 400)
        completed = self.client.patch(task_url+'complete/', {'field_notes': 'done', 'observed_damage': 'major'})
        self.assertEqual(completed.data['status'], 'completed')
        self.assertEqual(completed.data['field_notes'], 'done')
        self.assertEqual(self.field_team.notifications.count(), 2)
        first = self.client.get(base+'notifications/').data[0]
        self.assertTrue(self.client.patch(base+'notifications/'+first['id']+'/read/').data['is_read'])

    def test_budget(self):
        plan = PlanningScenario.objects.create(created_by=self.engineer, scenario_name='A', tested_weights={})
        plan.status = 'approved'
        plan.save()
        project = ReconstructionProject.objects.create(project_name='A', allocated_budget=10)
        FundingAllocation.objects.create(project=project, donor_user=self.donor, allocated_amount=10)
        material = MaterialPrice.objects.create(material_name='A', unit_price=6)
        item = ProjectBOQ.objects.create(project=project, material=material, calculated_quantity=2,
                                         frozen_unit_price=6, total_item_cost=12)
        item.save()
        self.assertEqual(self.gov_employee.notifications.count(), 2)
        self.assertEqual(self.donor.notifications.count(), 1)
