import json
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.management import call_command
from django.core.management.base import CommandError
from rest_framework.test import APITestCase

from apps.accounts.models import Role, User
from .models import AdminBoundary


class PCodeTests(APITestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.write(1, 'SY02', 'حلب')
        self.write(2, 'SY0204', 'اعزاز', 'SY02')
        self.write(3, 'SY020400', 'مركز اعزاز', 'SY0204')

    def write(self, level, code, name, parent=None):
        props = {f'adm{level}_pcode': code, f'adm{level}_name1': name,
                 f'adm{level}_name': 'English', f'adm{level-1}_pcode': parent}
        coords = [[[37, 36], [38, 36], [38, 37], [37, 36]]]
        geom = {'type': 'Polygon', 'coordinates': coords}
        if level == 2:
            geom = {'type': 'MultiPolygon', 'coordinates': [coords]}
        feature = {'type': 'Feature', 'geometry': geom, 'properties': props}
        (self.root / f'syr_admin{level}.geojson').write_text(
            json.dumps({'type': 'FeatureCollection', 'features': [feature]}), encoding='utf-8')

    def load(self):
        call_command('import_pcodes', assets_dir=self.root, stdout=StringIO())

    def test_upsert_and_api(self):
        self.load()
        ids = dict(AdminBoundary.objects.values_list('p_code', 'pk'))
        self.write(3, 'SY020400', 'مركز أعزاز', 'SY0204')
        self.load()
        self.assertEqual(ids, dict(AdminBoundary.objects.values_list('p_code', 'pk')))
        local = AdminBoundary.objects.get(level=3)
        self.assertEqual(local.parent.parent.p_code, 'SY02')
        self.assertEqual(local.governorate_district, 'مركز أعزاز')
        self.assertTrue(all(b.geom.geom_type == 'MultiPolygon' and b.geom.srid == 4326
                            for b in AdminBoundary.objects.all()))
        self.client.force_authenticate(User(role=Role(role_name='engineer')))
        data = self.client.get('/api/geo/admin-boundaries/').json()
        self.assertEqual([r['parent_pcode'] for r in data], [None, 'SY02', 'SY0204'])
        self.assertEqual(self.client.get('/api/geo/admin-boundaries/?level=1').json()[0]['governorate_district'], 'حلب')

    def test_missing_parent_rolls_back(self):
        self.write(3, 'SY020400', 'مركز اعزاز', 'missing')
        with self.assertRaises(CommandError):
            self.load()
        self.assertFalse(AdminBoundary.objects.exists())
