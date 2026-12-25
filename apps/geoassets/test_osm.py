from unittest.mock import patch
from uuid import uuid4

import requests
from rest_framework.test import APITestCase

from apps.accounts.models import Role, User
from apps.assessments.models import AuditLog
from .models import AdminBoundary, OSMImportLog, RoadSegment, SpatialAsset
from .osm_service import OVERPASS, osm_way_to_polygon


def way(way_id, points):
    return {'id': way_id, 'type': 'way', 'geometry': [{'lon': x, 'lat': y} for x, y in points]}


BUILDING = way(10, [(37.15, 36.2), (37.151, 36.2), (37.151, 36.201), (37.15, 36.201)])
ROAD = way(20, [(37.15, 36.2), (37.151, 36.201)])


class OSMTests(APITestCase):
    url = '/api/geo/osm-imports/'
    fetch = url + 'fetch/'

    @classmethod
    def setUpTestData(cls):
        for role in ('engineer', 'donor', 'admin', 'gov_employee', 'field_team'):
            setattr(cls, role, User.objects.create(
                username=role, email=role+'@example.org', role=Role.objects.create(role_name=role)))
        cls.boundary = AdminBoundary.objects.create(p_code='SY02', governorate_district='Aleppo')
        cls.data = dict(p_code=str(cls.boundary.pk), layer='buildings', bbox=[36.2, 37.15, 36.203, 37.153])

    def setUp(self):
        self.client.force_authenticate(self.engineer)
        mock = patch('apps.geoassets.osm_service.requests.post')
        self.http = mock.start()
        self.addCleanup(mock.stop)
        self.http.return_value.json.return_value = {'elements': [BUILDING, ROAD]}

    def test_buildings(self):
        self.assertIsNone(osm_way_to_polygon(ROAD))
        self.assertEqual(osm_way_to_polygon(BUILDING).num_points, 5)
        for expected in [1, 0]:
            response = self.client.post(self.fetch, self.data, format='json')
            self.assertEqual(response.status_code, 201, response.data)
            self.assertEqual(response.data['features_added_count'], expected)
            self.assertEqual(response.data['total_elements'], 2)
            self.assertEqual(response.data['status'], 'completed')
        self.http.assert_called_with(OVERPASS, data={
            'data': '[out:json][timeout:60];way["building"](36.2,37.15,36.203,37.153);out geom;'
        }, headers={'User-Agent': 'emaar-backend/1.0'}, timeout=90)
        self.http.return_value.raise_for_status.assert_called()
        asset = SpatialAsset.objects.get()
        self.assertEqual(asset.p_code, self.boundary)
        self.assertEqual(asset.geometry.srid, 4326)
        self.assertIsNone(asset.damage_level)
        self.assertGreater(asset.area_sqm, 0)
        self.assertEqual(self.client.get('/api/geo/assets/').json()['features'][0]['geometry']['type'], 'Polygon')
        self.assertEqual(AuditLog.objects.filter(user=self.engineer, action_type='osm_import_completed').count(), 2)
        logs = self.client.get(self.url).json()
        self.assertEqual(logs[0]['features_added_count'], 0)
        self.assertEqual(logs[1]['p_code_name'], 'Aleppo')

    def test_roads_and_empty(self):
        self.http.return_value.json.return_value = {'elements': [ROAD]}
        data = dict(self.data, layer='roads')
        response = self.client.post(self.fetch, data, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertIn('way["highway"]', self.http.call_args.kwargs['data']['data'])
        self.assertEqual(RoadSegment.objects.count(), 1)
        self.assertEqual(self.client.get('/api/geo/roads/').json()['features'][0]['geometry']['type'], 'LineString')
        self.http.return_value.json.return_value = {'elements': []}
        self.assertEqual(self.client.post(self.fetch, data, format='json').data['features_added_count'], 0)
        self.assertFalse(SpatialAsset.objects.exists())

    def test_scope_and_queue(self):
        data = dict(p_code=self.data['p_code'], imported_layer='buildings', features_added_count=41)
        result = self.client.post(self.url, data, format='json')
        self.assertEqual(result.status_code, 201)
        self.assertEqual(result.data['status'], 'queued')
        self.assertEqual(result.data['features_added_count'], 0)
        self.assertTrue(AuditLog.objects.filter(action_type='osm_import_requested').exists())
        detail = self.url+str(result.data['id'])+'/'
        self.assertEqual(self.client.get(detail).status_code, 200)
        for role in ('donor', 'field_team', 'gov_employee', 'admin'):
            self.client.force_authenticate(getattr(self, role))
            self.assertEqual(self.client.post(self.fetch, self.data, format='json').status_code, 403)
            self.assertEqual(self.client.post(self.url, data, format='json').status_code, 403)
            visible = role in ('admin', 'gov_employee')
            self.assertEqual(len(self.client.get(self.url).json()), int(visible))
            self.assertEqual(self.client.get(detail).status_code, 200 if visible else 404)
        self.http.assert_not_called()

    def test_bad_input(self):
        for bad in [dict(p_code='bad'), dict(p_code=str(uuid4())), dict(layer='other'),
                    dict(bbox=[1, 2]), dict(bbox=[-91, 0, 0, 1]), dict(bbox=[0, 1, 0, 2]),
                    dict(bbox=[True, 1, 2, 3]), dict(bbox=[0, 1, '2', 3])]:
            self.assertEqual(self.client.post(self.fetch, {**self.data, **bad}, format='json').status_code, 400)
        self.http.assert_not_called()
        self.assertFalse(OSMImportLog.objects.exists())

    def test_upstream_errors(self):
        for exc in (requests.Timeout(), requests.ConnectionError(), requests.HTTPError()):
            self.http.side_effect = exc
            self.assertEqual(self.client.post(self.fetch, self.data, format='json').status_code, 502)
        self.http.side_effect = None
        self.http.return_value.json.return_value = {'remark': 'timeout', 'elements': [BUILDING]}
        self.assertEqual(self.client.post(self.fetch, self.data, format='json').status_code, 502)
        self.assertEqual(OSMImportLog.objects.filter(status='failed').count(), 4)
        self.assertFalse(SpatialAsset.objects.exists())
