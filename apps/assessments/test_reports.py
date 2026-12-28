from django.contrib.gis.geos import Point, Polygon
from rest_framework.test import APITestCase

from apps.accounts.models import Role, User
from apps.costs.models import ReconstructionProject
from apps.geoassets.models import AdminBoundary, SpatialAsset
from .models import AuditLog, FieldTask, SecurityHazard, SmartNotification


class ReportTests(APITestCase):
    projects = '/api/assessments/employee-reports/'
    tasks = '/api/assessments/field-team-reports/'

    def setUp(self):
        for name in ('gov_employee', 'admin', 'engineer', 'field_team', 'other'):
            role, _ = Role.objects.get_or_create(role_name='field_team' if name == 'other' else name)
            setattr(self, name, User.objects.create(username=name, email=name+'@example.org', role=role))
        self.region = AdminBoundary.objects.create(p_code='SY01', governorate_district='test')
        self.client.force_authenticate(self.gov_employee)

    def test_empty_and_permissions(self):
        for url in (self.projects, self.tasks):
            self.assertEqual(self.client.get(url).json(), [])
            self.assertEqual(self.client.post(url, {}).status_code, 405)
        self.assertEqual(self.client.get(self.projects+'summary/').json(),
                         dict(projects_count=0, total_budget=0, projects=[], region=None))
        self.assertEqual(self.client.get(self.tasks+'summary/').json(),
                         dict(tasks_completed=0, regions_covered=0, hazards_reported=0, hazards_cleared=0))
        for user, codes in [(self.admin, (200, 200)), (self.engineer, (403, 200)), (self.field_team, (403, 200))]:
            self.client.force_authenticate(user)
            for url, code in zip((self.projects, self.tasks), codes):
                for suffix in ('', 'summary/'):
                    self.assertEqual(self.client.get(url+suffix).status_code, code)

    def test_verification_round_trip(self):
        asset = SpatialAsset.objects.create(p_code=self.region, area_sqm=50, damage_level='major',
                                            geometry=Polygon.from_bbox((36, 34, 37, 35)))
        url = '/api/assessments/field-tasks/'
        self.client.force_authenticate(self.engineer)
        response = self.client.post(url, {'asset': asset.pk, 'assigned_user': self.field_team.pk,
                                          'security_warning': 'inspect'})
        self.assertEqual(response.status_code, 201)
        pk = response.json()['id']
        complete = url + pk + '/complete/'
        self.assertTrue(SmartNotification.objects.filter(recipient=self.field_team,
                                                        notification_type='field_task_assigned').exists())
        self.assertTrue(AuditLog.objects.filter(user=self.engineer, action_type='field_task_created').exists())
        self.assertEqual(self.client.get(self.tasks).json(), [])
        self.assertEqual(self.client.patch(complete).status_code, 403)
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(url+'my/').json(), [])
        self.assertEqual(self.client.patch(complete).status_code, 404)
        self.client.force_authenticate(self.field_team)
        self.assertEqual(self.client.get(url+'my/').json()[0]['security_warning'], 'inspect')
        self.assertEqual(self.client.patch(complete, {'notes': 'checked', 'drone_image_path': 'test.png'}).status_code, 200)
        self.assertEqual(self.client.patch(complete).status_code, 409)
        self.assertTrue(AuditLog.objects.filter(user=self.field_team, action_type='field_task_completed').exists())
        self.assertEqual(SmartNotification.objects.filter(recipient=self.engineer,
                         notification_type='field_task_completed').count(), 1)
        self.client.force_authenticate(self.engineer)
        report, = self.client.get(self.tasks).json()
        self.assertEqual(report['field_notes'], 'checked')
        self.assertEqual(report['asset'], str(asset.pk))
        self.assertTrue(report['drone_image_url'].endswith('/media/test.png'))
        self.assertTrue(report['completed_at'])
        other = User.objects.create(username='second', email='second@example.org', role=self.engineer.role)
        self.client.force_authenticate(other)
        self.assertEqual(self.client.get(self.tasks).json(), [])
        self.assertEqual(self.client.get(url + pk + '/').status_code, 404)

    def test_recheck(self):
        asset = SpatialAsset.objects.create(p_code=self.region, area_sqm=50,
                                            geometry=Polygon.from_bbox((36, 34, 37, 35)))
        task = FieldTask.objects.create(asset=asset, assigned_user=self.field_team, created_by=self.engineer,
                                        status='completed', field_notes='old', drone_image_path='first.jpg',
                                        security_warning='warning')
        base = '/api/assessments/field-tasks/'
        url = base + str(task.pk) + '/reject-reverify/'
        data = {'reason': 'new photo'}
        self.client.force_authenticate(self.field_team)
        self.assertEqual(self.client.post(url, data).status_code, 403)
        other = User.objects.create(username='second', email='second@example.org', role=self.engineer.role)
        self.client.force_authenticate(other)
        self.assertEqual(self.client.post(url, data).status_code, 404)
        self.client.force_authenticate(self.engineer)
        self.assertEqual(self.client.post(url, {'reason': ' '}).status_code, 400)
        self.assertEqual(self.client.post(url, data).status_code, 200)
        self.assertEqual(self.client.post(url, data).status_code, 409)
        task.refresh_from_db()
        self.assertEqual(task.rejected_reports[0]['drone_image_path'], 'first.jpg')
        self.assertIsNone(task.completed_at)
        self.assertEqual(self.client.get(self.tasks).json(), [])
        notice = SmartNotification.objects.get(notification_type='field_recheck_requested')
        self.assertEqual(notice.recipient, self.field_team)
        self.assertIn(data['reason'], notice.message_content)
        self.client.force_authenticate(self.field_team)
        row, = self.client.get(base+'my/').json()
        self.assertEqual(row['status'], 'pending')
        self.assertEqual(row['recheck_reason'], data['reason'])
        self.assertEqual(row['security_warning'], 'warning')
        self.assertEqual(self.client.patch(base+str(task.pk)+'/complete/', {'notes': 'new'}).status_code, 200)
        self.client.force_authenticate(self.engineer)
        report, = self.client.get(self.tasks).json()
        self.assertEqual(report['field_notes'], 'new')
        self.assertEqual(report['drone_image_path'], '')
        self.assertEqual(self.client.post('/api/assessments/region-damage-reports/',
                                          {'recipient': self.gov_employee.pk, 'field_task': task.pk}).status_code, 201)
        self.assertEqual(self.client.post(url, data).status_code, 409)

    def test_projects(self):
        ReconstructionProject.objects.create(project_name='Plain', allocated_budget=5)
        for year in (2024, 2025):
            ReconstructionProject.objects.create(project_name='Road '+str(year), allocated_budget='10.25',
                ai_priority_rationale=dict(p_code=str(self.region.pk), sector='road', status='draft',
                                           created_at=str(year)+'-01-01'))
        self.assertEqual(len(self.client.get(self.projects).json()), 3)
        data = self.client.get(self.projects+'summary/', dict(p_code=self.region.pk, sector='road',
                                                             status='draft', search='Road')).json()
        self.assertEqual(data['total_budget'], 20.5)
        self.assertEqual(data['projects_count'], 2)
        self.assertEqual(data['region'], 'test')
        self.assertEqual(data['projects'][0]['project_name'], 'Road 2025')
        self.assertEqual(self.client.get(self.projects, {'sector': 'unknown'}).json(), [])

    def test_field_visibility_and_spatial_counts(self):
        asset = SpatialAsset.objects.create(p_code=self.region, area_sqm=50,
                                            geometry=Polygon.from_bbox((36, 34, 37, 35)))
        FieldTask.objects.create(asset=asset, assigned_user=self.field_team, status='completed')
        FieldTask.objects.create(asset=asset, assigned_user=self.other, drone_image_path='test.png')
        FieldTask.objects.create(asset=asset, assigned_user=self.field_team)
        for user in (self.field_team, self.other):
            SecurityHazard.objects.create(reported_by=user, geometry=Point(36.5, 34.5),
                                          hazard_type='test', is_cleared=user == self.other)
        self.assertEqual(len(self.client.get(self.tasks).json()), 1)
        data = self.client.get(self.tasks, dict(assigned_user=self.field_team.pk,
                               p_code=self.region.pk, status='completed')).json()
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]['hazards_count'], 2)
        self.assertEqual(len(self.client.get(self.tasks, {'status': 'pending'}).json()), 2)
        self.assertEqual(data[0]['asset_id'], str(asset.pk))
        self.assertEqual(self.client.get(self.tasks+'summary/').json(),
                         dict(tasks_completed=1, regions_covered=1, hazards_reported=2, hazards_cleared=1))
        self.client.force_authenticate(self.field_team)
        self.assertEqual(self.client.get(self.tasks, {'assigned_user': self.other.pk}).json(), [])
        self.assertEqual(self.client.get(self.tasks).json()[0]['hazards_count'], 1)
        self.assertEqual(self.client.get(self.tasks+'summary/').json()['hazards_reported'], 1)

    def test_project_states(self):
        ReconstructionProject.objects.create(project_name='New', allocated_budget=1)
        for state in ('pending_analysis', 'final_approved', 'revision_approved', 'revision_rejected'):
            ReconstructionProject.objects.create(project_name=state, allocated_budget=1,
                                                  ai_priority_rationale={'status': state})
            rows = self.client.get(self.projects, {'status': state}).json()
            self.assertEqual(len(rows), 2 if state == 'pending_analysis' else 1)
            self.assertTrue(all(row['status'] == state for row in rows))

    def test_notes_image_and_completion(self):
        asset = SpatialAsset.objects.create(p_code=self.region, area_sqm=50,
                                            geometry=Polygon.from_bbox((36, 34, 37, 35)))
        task = FieldTask.objects.create(asset=asset, assigned_user=self.other,
                                       status='in_progress', field_notes='inspection',
                                       drone_image_path='media/photos/a b.jpg')
        row, = self.client.get(self.tasks, {'status': 'in_progress', 'search': 'inspect'}).json()
        self.assertIsNone(row['completed_at'])
        self.assertEqual(row['drone_image_url'], 'http://testserver/media/photos/a%20b.jpg')
        self.assertEqual(self.client.get(self.tasks, {'search': 'missing'}).json(), [])
        task.status = 'completed'
        task.save(update_fields=['status'])
        self.assertIsNotNone(self.client.get(self.tasks).json()[0]['completed_at'])
        self.client.force_authenticate(self.field_team)
        self.assertEqual(self.client.get(self.tasks, {'search': 'inspect'}).json(), [])
