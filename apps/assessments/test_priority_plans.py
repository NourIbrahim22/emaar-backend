from uuid import uuid4

from django.test import SimpleTestCase
from django.urls import Resolver404, resolve
from rest_framework.test import APITestCase

from apps.accounts.models import Role, User
from apps.costs.models import ReconstructionProject
from .models import SmartNotification


class RetiredPriorityActionsTests(SimpleTestCase):
    def test_approval_route_removed(self):
        with self.assertRaises(Resolver404):
            resolve(f'/api/costs/planning-scenarios/{uuid4()}/approve/')

    def test_notifications_are_read_only(self):
        view = resolve('/api/assessments/notifications/').func.cls()
        self.assertIn('GET', view.allowed_methods)
        self.assertNotIn('POST', view.allowed_methods)


class EngineerPlansTests(APITestCase):
    def test_existing_plans_and_notifications_are_private(self):
        role, _ = Role.objects.get_or_create(role_name='engineer')
        engineer = User.objects.create(username='engineer', email='eng@example.org', role=role)
        other = User.objects.create(username='other', email='other@example.org', role=role)
        project = ReconstructionProject.objects.create(
            project_name='A', assigned_engineer=engineer, status='final_approved')
        SmartNotification.objects.create(
            recipient=engineer, notification_type='project_created', message_content='A')
        feed = '/api/costs/engineer-plans/'
        notices = '/api/assessments/notifications/'
        self.client.force_authenticate(other)
        self.assertEqual(self.client.get(feed).json(), [])
        self.assertEqual(self.client.get(notices).json(), [])
        self.client.force_authenticate(engineer)
        self.assertEqual(self.client.get(feed).json()[0]['id'], str(project.pk))
        self.assertEqual(self.client.get(notices).json()[0]['notification_type'], 'project_created')
        self.assertEqual(self.client.post(notices, {}, format='json').status_code, 405)
        for name in ('gov_employee', 'admin', 'donor', 'field_team'):
            role, _ = Role.objects.get_or_create(role_name=name)
            user = User.objects.create(username=name, email=name+'@example.org', role=role)
            self.client.force_authenticate(user)
            self.assertEqual(self.client.get(feed).status_code, 403)
