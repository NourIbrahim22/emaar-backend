from unittest.mock import patch
from uuid import UUID

from rest_framework.test import APITestCase

from apps.accounts.models import Role, User
from apps.costs.models import MaterialPrice
from .models import AuditLog


class MaterialPriceTests(APITestCase):
    url = '/api/assessments/material-prices/'
    data = {'material_name': 'أسمنت', 'unit_price': '85.00'}

    def login(self, role):
        user = User.objects.create(username=role, email=role+'@example.org', role=Role.objects.get(role_name=role))
        self.client.force_authenticate(user)
        return user

    def test_snapshots_search_and_history(self):
        engineer = self.login('engineer')
        for suffix in ('', 'latest/', 'history/'):
            self.assertEqual(self.client.get(self.url+suffix).json(), [])
        first = self.client.post(self.url, self.data, format='json')
        self.assertEqual(first.status_code, 201)
        self.assertEqual(first.json()['engineering_coefficient'], '1.000')
        self.assertEqual(UUID(first.json()['id']).version, 4)
        self.client.post(self.url, dict(self.data, material_name='حديد'), format='json')
        new = dict(self.data, unit_price='90.25', engineering_coefficient='1.250', unit='طن',
                   stock='12.500', source='local', effective_date='2026-09-02', previous_price='85.00')
        latest = self.client.post(self.url, new, format='json')
        self.assertEqual(latest.status_code, 201)
        for k, v in new.items():
            self.assertEqual(latest.json()[k], v)
        self.assertEqual(AuditLog.objects.filter(user=engineer, action_type='material_price_updated').count(), 3)
        self.assertEqual(MaterialPrice.objects.count(), 3)
        selected = {'material_name': 'أسمنت'}
        self.assertEqual(self.client.get(self.url, selected).json(), [latest.json(), first.json()])
        self.assertEqual(self.client.get(self.url+'history/', selected).json(), [first.json(), latest.json()])
        self.assertEqual(len(self.client.get(self.url+'history/', {'limit': 1}).json()), 2)
        self.assertEqual(len(self.client.get(self.url+'latest/').json()), 2)
        self.assertEqual(self.client.get(self.url+'latest/', {'search': 'LOCAL'}).json(), [latest.json()])
        self.assertEqual(self.client.get(self.url+'latest/', {'search': 'سمن'}).json(), [latest.json()])
        self.assertEqual(self.client.get(self.url+'latest/', {'search': 'missing'}).json(), [])

    def test_access(self):
        self.assertIn(self.client.get(self.url).status_code, (401, 403))
        for role in ('gov_employee', 'admin', 'donor', 'field_team'):
            self.login(role)
            for suffix in ('', 'latest/', 'history/'):
                expected = 200 if role in ('gov_employee', 'admin') else 403
                self.assertEqual(self.client.get(self.url+suffix).status_code, expected)
            self.assertEqual(self.client.post(self.url, self.data).status_code, 403)
        self.assertFalse(MaterialPrice.objects.exists())

    def test_validation_and_atomic_audit(self):
        self.login('engineer')
        for change in ({'material_name': ' '}, {'unit_price': -1}, {'stock': -1}, {'engineering_coefficient': 0}):
            self.assertEqual(self.client.post(self.url, self.data | change).status_code, 400)
        with patch('apps.assessments.material_prices.log_action', side_effect=RuntimeError), self.assertRaises(RuntimeError):
            self.client.post(self.url, self.data)
        self.assertFalse(MaterialPrice.objects.exists())
        self.assertFalse(AuditLog.objects.exists())
