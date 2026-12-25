"""Synchronous OpenStreetMap imports. All coordinates in the API are south, west, north, east."""
from decimal import Decimal
from math import isfinite

import requests
from django.contrib.gis.geos import LineString, Polygon
from django.contrib.gis.geos.error import GEOSException
from django.db import transaction

from apps.assessments.utils import log_action
from .models import OSMImportLog, RoadSegment, SpatialAsset


OVERPASS = 'https://overpass-api.de/api/interpreter'


def _fetch(bbox, tag):
    bounds = ','.join(str(float(n)) for n in bbox)
    query = f'[out:json][timeout:60];way["{tag}"]({bounds});out geom;'
    response = requests.post(OVERPASS, data={'data': query},
                             headers={'User-Agent': 'emaar-backend/1.0'}, timeout=90)
    response.raise_for_status()
    try:
        payload = response.json()
    except ValueError as exc:
        raise requests.RequestException('Invalid Overpass JSON') from exc
    # Overpass can return a partial result with HTTP 200 on timeout.
    if (not isinstance(payload, dict) or payload.get('remark')
            or not isinstance(payload.get('elements'), list)):
        raise requests.RequestException('Incomplete Overpass response')
    return payload['elements']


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
    if log is None:
        log = OSMImportLog.objects.create(analyst_user=user, p_code=admin_boundary, bbox=list(bbox),
                                          imported_layer=layer, status='running')
    try:
        elements = fetch(tuple(bbox))
        model = SpatialAsset if layer == 'buildings' else RoadSegment
        created = 0
        with transaction.atomic():
            for offset in range(0, len(elements), 500):
                batch = [obj for way in elements[offset:offset+500]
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
        OSMImportLog.objects.filter(pk=log.pk).update(status='failed')
        raise
    return {'created': created, 'total_elements': len(elements)}


def import_osm_buildings(bbox, admin_boundary, user, *, log=None) -> dict:
    return _import(bbox, admin_boundary, user, 'buildings', fetch_osm_buildings, log)


def import_osm_roads(bbox, admin_boundary, user, *, log=None) -> dict:
    return _import(bbox, admin_boundary, user, 'roads', fetch_osm_roads, log)
