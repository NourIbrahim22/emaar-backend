from django.contrib.gis.geos import Point, Polygon
from rest_framework.test import APITestCase

from apps.accounts.models import Role, User
from apps.costs.models import ReconstructionProject
from apps.geoassets.models import AdminBoundary, SpatialAsset
from .models import FieldTask, SecurityHazard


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
        for user, codes in [(self.admin, (200, 200)), (self.engineer, (403, 403)), (self.field_team, (403, 200))]:
            self.client.force_authenticate(user)
            for url, code in zip((self.projects, self.tasks), codes):
                for suffix in ('', 'summary/'):
                    self.assertEqual(self.client.get(url+suffix).status_code, code)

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
        self.assertEqual(len(self.client.get(self.tasks).json()), 3)
        data = self.client.get(self.tasks, dict(assigned_user=self.field_team.pk,
                               p_code=self.region.pk, status='completed')).json()
        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]['hazards_count'], 2)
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
