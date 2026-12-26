from unittest.mock import patch
from uuid import uuid4

import requests
from django.contrib.gis.geos import MultiPolygon, Polygon
from rest_framework.test import APITestCase

from apps.accounts.models import Role, User
from apps.assessments.models import AuditLog
from .models import AdminBoundary, OSMImportLog, RoadSegment, SpatialAsset
from .osm_service import (OVERPASS, OVERPASS_URLS, get_bbox_from_admin_boundary, import_osm_buildings,
                          import_osm_roads, osm_way_to_polygon, split_bbox)
from .serializers import OSMImportLogSerializer


def http_error(status):
    response = requests.Response()
    response.status_code = status
    return requests.HTTPError(response=response)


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
                username=role, email=role+'@example.org', role=Role.objects.get(role_name=role)))
        cls.boundary = AdminBoundary.objects.create(p_code='SY02', governorate_district='Aleppo')
        cls.data = dict(p_code=str(cls.boundary.pk), layer='buildings', bbox=[36.2, 37.15, 36.203, 37.153])

    def setUp(self):
        self.sleep = self.enterContext(patch('apps.geoassets.osm_service.time.sleep'))
        self.client.force_authenticate(self.engineer)
        mock = patch('apps.geoassets.osm_service.requests.post')
        self.http = mock.start()
        self.addCleanup(mock.stop)
        self.http.return_value.json.return_value = {'elements': [BUILDING, ROAD]}

    def test_boundary_bounds(self):
        self.boundary.geom = MultiPolygon(
            Polygon.from_bbox((37.1, 36.2, 37.2, 36.3)),
            Polygon.from_bbox((37.4, 36.5, 37.6, 36.7)), srid=4326)
        self.boundary.save()
        expected = [36.2, 37.1, 36.7, 37.6]
        self.assertEqual(get_bbox_from_admin_boundary(self.boundary), tuple(expected))
        for extra in ({}, {'bbox': None}, {'bbox': []}, {'bbox': ''}):
            with self.subTest(extra=extra):
                self.http.reset_mock()
                response = self.client.post(self.fetch, dict(
                    p_code=self.data['p_code'], layer='buildings', **extra), format='json')
                self.assertEqual(response.status_code, 201, response.data)
                self.assertEqual(response.data['bbox'], expected)
                self.assertEqual(OSMImportLog.objects.get(pk=response.data['id']).bbox, expected)
                self.assertEqual(self.http.call_count, 4)
                for call, tile in zip(self.http.call_args_list, split_bbox(expected)):
                    self.assertIn('way["building"](' + ','.join(map(str, tile)) + ')', call.kwargs['data']['data'])
        response = self.client.post(self.fetch, self.data, format='json')
        self.assertEqual(response.data['bbox'], self.data['bbox'])
        self.assertIn('(36.2,37.15,36.203,37.153)', self.http.call_args.kwargs['data']['data'])

    def test_automatic_roads_and_direct_imports(self):
        self.boundary.geom = MultiPolygon(Polygon.from_bbox((37, 36, 38, 37)), srid=4326)
        self.boundary.save()
        response = self.client.post(self.fetch, {'p_code': self.data['p_code'], 'layer': 'roads'}, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertIn('way["highway"](36.5,37.5,37.0,38.0)', self.http.call_args.kwargs['data']['data'])
        self.assertEqual(response.data['total_elements'], 2)
        import_osm_buildings(admin_boundary=self.boundary, user=self.engineer)
        import_osm_roads(None, self.boundary, self.engineer)
        self.assertEqual(OSMImportLog.objects.filter(bbox=[36.0, 37.0, 37.0, 38.0]).count(), 3)

    def test_missing_geometry(self):
        for geom in (None, MultiPolygon(srid=4326)):
            self.boundary.geom = geom
            self.boundary.save()
            response = self.client.post(self.fetch, {'p_code': self.data['p_code'], 'layer': 'roads'}, format='json')
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json()['detail'], 'المنطقة المختارة لا تحتوي على حدود جغرافية. اختر منطقة أخرى.')
        self.http.assert_not_called()
        self.assertFalse(OSMImportLog.objects.exists())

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

    def test_log_list(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])
        failed = OSMImportLog.objects.create(analyst_user=self.engineer, status='failed', imported_layer='roads')
        self.client.post(self.fetch, self.data, format='json')
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        rows = {row['status']: row for row in response.json()}
        self.assertEqual(rows['completed']['p_code'], str(self.boundary.pk))
        self.assertIsInstance(rows['completed']['import_timestamp'], str)
        self.assertIsNone(rows['failed']['p_code'])
        self.assertEqual(rows['failed']['features_added_count'], 0)
        failed.features_added_count = None
        self.assertEqual(OSMImportLogSerializer(failed).data['features_added_count'], 0)

    def test_failover(self):
        self.http.side_effect = [http_error(429), requests.Timeout(), http_error(503),
                                 http_error(504), http_error(502), self.http.return_value]
        response = self.client.post(self.fetch, self.data, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertEqual([call.args[0] for call in self.http.call_args_list], OVERPASS_URLS * 2)
        self.sleep.assert_called_once_with(15)

    def test_split_after_gateway_errors(self):
        self.assertEqual(split_bbox((1, 2, 3, 6)), [(1, 2, 2, 4), (1, 4, 2, 6), (2, 2, 3, 4), (2, 4, 3, 6)])
        self.http.side_effect = [http_error(502) for _ in range(6)] + [self.http.return_value] * 4
        response = self.client.post(self.fetch, self.data, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.http.call_count, 10)
        self.assertEqual(response.data['total_elements'], 2)
        self.assertEqual(response.data['created'], 1)

    def test_governorate(self):
        bounds = [35.38, 36.55, 36.91, 38.72]
        response = self.client.post(self.fetch, dict(self.data, bbox=bounds), format='json')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.http.call_count, 16)
        self.assertEqual(len({call.kwargs['data']['data'] for call in self.http.call_args_list}), 16)
        self.assertEqual(response.json()['total_elements'], 2)
        self.assertEqual(OSMImportLog.objects.get().features_added_count, 1)
        self.sleep.assert_not_called()

    def test_interrupted_tile_and_unreachable_mirrors(self):
        self.http.side_effect = [
            requests.exceptions.ChunkedEncodingError(), requests.ConnectionError(),
            requests.ConnectionError(),
        ] * 2 + [self.http.return_value] * 4
        response = self.client.post(self.fetch, self.data, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.http.call_count, 10)
        self.assertEqual(response.json()['created'], 1)
        self.sleep.assert_called_once_with(15)

    def test_dense_governorate_tile(self):
        self.http.side_effect = [requests.exceptions.ChunkedEncodingError() for _ in range(12)] + [
            self.http.return_value] * (4 + 3 + 15)
        response = self.client.post(self.fetch, dict(self.data, bbox=[35, 36, 37, 38]), format='json')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.http.call_count, 34)
        self.assertEqual(response.json()['created'], 1)
        self.assertEqual(self.sleep.call_count, 2)

    def test_failed_tile(self):
        self.http.side_effect = [self.http.return_value] + [requests.Timeout() for _ in range(6)]
        response = self.client.post(self.fetch, dict(self.data, bbox=[35, 36, 37, 38]), format='json')
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()['detail'], 'خدمة Overpass مزدحمة حالياً. حاول مرة أخرى أو اختر منطقة أصغر.')
        self.assertEqual(OSMImportLog.objects.get(status='failed').features_added_count, 0)
        self.assertFalse(SpatialAsset.objects.exists())

    def test_upstream_errors(self):
        for exc in (requests.Timeout(), requests.ConnectionError(), requests.HTTPError()):
            self.http.side_effect = exc
            self.assertEqual(self.client.post(self.fetch, self.data, format='json').status_code, 502)
        self.http.side_effect = None
        self.http.return_value.json.return_value = {'remark': 'timeout', 'elements': [BUILDING]}
        self.assertEqual(self.client.post(self.fetch, self.data, format='json').status_code, 502)
        self.assertEqual(OSMImportLog.objects.filter(status='failed').count(), 4)
        self.assertFalse(SpatialAsset.objects.exists())
