"""Synchronous OpenStreetMap imports. All coordinates in the API are south, west, north, east."""
import gzip
import json
import time
from contextlib import contextmanager
from decimal import Decimal
from itertools import batched
from math import isfinite
from tempfile import TemporaryFile

import requests
from django.contrib.gis.geos import LineString, Polygon
from django.contrib.gis.geos.error import GEOSException
from django.db import transaction
from rest_framework.exceptions import ValidationError

from apps.assessments.utils import log_action
from .models import OSMImportLog, RoadSegment, SpatialAsset


OVERPASS_URLS = [
    'https://overpass-api.de/api/interpreter',
    'https://overpass.private.coffee/api/interpreter',
    'https://maps.mail.ru/osm/tools/overpass/api/interpreter',
]
OVERPASS = OVERPASS_URLS[0]
RETRYABLE_STATUS = {429, 502, 503, 504}


class IncompleteResponse(requests.RequestException):
    """Overpass returned only part of the requested data."""


def split_bbox(bbox, grid=2):
    """Partition a south/west/north/east extent with shared edges and exact outer bounds."""
    if not isinstance(grid, int) or grid < 1:
        raise ValueError('grid must be a positive integer')
    south, west, north, east = bbox
    lat = [south + (north - south) * i / grid for i in range(grid)] + [north]
    lon = [west + (east - west) * i / grid for i in range(grid)] + [east]
    return [(lat[i], lon[j], lat[i+1], lon[j+1]) for i in range(grid) for j in range(grid)]


def get_bbox_from_admin_boundary(admin_boundary):
    """Return a WGS84 geometry's extent in Overpass order (south, west, north, east)."""
    geom = admin_boundary.geom
    if geom is None or geom.empty:
        raise ValidationError({'detail': 'المنطقة المختارة لا تحتوي على حدود جغرافية. اختر منطقة أخرى.'})
    west, south, east, north = geom.extent
    return south, west, north, east


def _request_elements(url, query):
    response = requests.post(url, data={'data': query},
                             headers={'User-Agent': 'emaar-backend/1.0'}, timeout=90)
    response.raise_for_status()
    try:
        payload = response.json()
    except ValueError as exc:
        raise IncompleteResponse('Invalid Overpass JSON') from exc
    # Overpass can return a partial result with HTTP 200 on timeout.
    if (not isinstance(payload, dict) or payload.get('remark')
            or not isinstance(payload.get('elements'), list)):
        raise IncompleteResponse('Incomplete Overpass response')
    return payload['elements']


def _fetch(bbox, tag):
    bounds = ','.join(str(float(n)) for n in bbox)
    query = f'[out:json][timeout:60];way["{tag}"]({bounds});out geom;'
    split_error = None
    for cycle in range(2):
        if cycle:
            time.sleep(15)
        for url in OVERPASS_URLS:
            try:
                return _request_elements(url, query)
            except requests.RequestException as exc:
                if isinstance(exc, requests.HTTPError) and exc.response is not None:
                    if exc.response.status_code not in RETRYABLE_STATUS:
                        raise
                if (isinstance(exc, (requests.exceptions.ChunkedEncodingError, requests.ReadTimeout,
                                     IncompleteResponse))
                        or (exc.response is not None and exc.response.status_code in (502, 504))):
                    split_error = exc
                last_error = exc
    if split_error is not None:
        raise IncompleteResponse('Retry with smaller bounds') from split_error
    raise last_error


def _fetch_tile(tile, fetch, remaining):
    try:
        yield fetch(tile)
    except IncompleteResponse:
        if not remaining:
            raise
    else:
        return
    # Leave the exception handler before fetching children to release failed responses.
    for part in split_bbox(tile):
        yield from _fetch_tile(part, fetch, remaining - 1)


def _tiles(bbox, fetch):
    south, west, north, east = bbox
    area = (north - south) * (east - west)
    # Keep governorate-sized responses out of a single Python object.
    tiles = split_bbox(bbox, grid=4 if area > 1 else 2) if area > 0.05 else [bbox]
    for tile in tiles:
        yield from _fetch_tile(tile, fetch, remaining=2 if area > 0.05 else 1)


@contextmanager
def _unique_elements(bbox, fetch):
    # Finish network I/O before opening a database transaction. A temporary compressed
    # stream avoids holding all of a governorate's geometries in RAM at once.
    seen = set()
    with TemporaryFile() as staging:
        with gzip.open(staging, 'wt', encoding='utf-8', compresslevel=1) as output:
            for elements in _tiles(bbox, fetch):
                for way in elements:
                    way_id = way.get('id') if isinstance(way, dict) else None
                    if type(way_id) is not int or way_id <= 0 or way_id in seen:
                        continue
                    seen.add(way_id)
                    output.write(json.dumps(way, separators=(',', ':')) + '\n')
                del elements
        staging.seek(0)
        total = len(seen)
        del seen
        with gzip.open(staging, 'rt', encoding='utf-8') as stream:
            yield map(json.loads, stream), total


def fetch_osm_buildings(bbox: tuple) -> list:
    return _fetch(bbox, 'building')


def fetch_osm_roads(bbox: tuple) -> list:
    return _fetch(bbox, 'highway')


def _coordinates(way):
    try:
        points = [(float(pt['lon']), float(pt['lat'])) for pt in way.get('geometry', [])]
    except (TypeError, KeyError, ValueError, OverflowError):
        return []
    if any(not (-180 <= x <= 180 and -90 <= y <= 90) for x, y in points):
        return []
    return points


def osm_way_to_polygon(way) -> Polygon | None:
    coords = _coordinates(way)
    if len(coords) < 4:
        return None
    if coords[0] != coords[-1]:
        coords.append(coords[0])
    try:
        poly = Polygon(coords, srid=4326)
        return poly if poly.valid and poly.area > 0 else None
    except (GEOSException, ValueError):
        return None


def _feature(way, boundary, layer):
    if not isinstance(way, dict) or type(way.get('id')) is not int or way['id'] <= 0:
        return None
    if layer == 'roads':
        coords = _coordinates(way)
        if len(set(coords)) < 2:
            return None
        return RoadSegment(osm_way_id=way['id'], geometry=LineString(coords, srid=4326), p_code=boundary)
    poly = osm_way_to_polygon(way)
    if poly is None:
        return None
    area = poly.area * 111319.49 ** 2
    if not isfinite(area) or area >= 10 ** 10:
        return None
    return SpatialAsset(osm_way_id=way['id'], geometry=poly, damage_level=None,
                        area_sqm=Decimal(str(area)).quantize(Decimal('0.01')), p_code=boundary)


def _import(bbox, admin_boundary, user, layer, fetch, log):
    if not bbox:
        bbox = get_bbox_from_admin_boundary(admin_boundary)
    if log is None:
        log = OSMImportLog.objects.create(analyst_user=user, p_code=admin_boundary, bbox=list(bbox),
                                          imported_layer=layer, status='running')
    try:
        model = SpatialAsset if layer == 'buildings' else RoadSegment
        created = 0
        with _unique_elements(tuple(bbox), fetch) as (elements, total), transaction.atomic():
            for ways in batched(elements, 500):
                batch = [obj for way in ways
                         if (obj := _feature(way, admin_boundary, layer)) is not None]
                # UUIDs are generated before INSERT. Count only those actually inserted,
                # including when two overlapping requests arrive concurrently.
                model.objects.bulk_create(batch, ignore_conflicts=True)
                created += model.objects.filter(pk__in=[obj.pk for obj in batch]).count()
            log.features_added_count = created
            log.status = 'completed'
            log.save(update_fields=['features_added_count', 'status'])
            log_action(user, 'osm_import_completed')
    except Exception:
        OSMImportLog.objects.filter(pk=log.pk).update(status='failed', features_added_count=0)
        raise
    return {'created': created, 'total_elements': total}


def import_osm_buildings(bbox=None, admin_boundary=None, user=None, *, log=None) -> dict:
    return _import(bbox, admin_boundary, user, 'buildings', fetch_osm_buildings, log)


def import_osm_roads(bbox=None, admin_boundary=None, user=None, *, log=None) -> dict:
    return _import(bbox, admin_boundary, user, 'roads', fetch_osm_roads, log)
