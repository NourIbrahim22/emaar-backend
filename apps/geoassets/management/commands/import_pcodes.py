import json
from pathlib import Path

from django.conf import settings
from django.contrib.gis.geos import GEOSGeometry, MultiPolygon, Polygon
from django.contrib.gis.geos.error import GEOSException
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.geoassets.models import AdminBoundary


def multipolygon(geometry):
    shape = GEOSGeometry(json.dumps(geometry), srid=4326)
    if not shape.valid:
        shape = shape.make_valid()
    if isinstance(shape, Polygon):
        shape = MultiPolygon(shape, srid=4326)
    if not isinstance(shape, MultiPolygon) or shape.empty or not shape.valid:
        raise ValueError('Expected a valid Polygon or MultiPolygon')
    return shape


class Command(BaseCommand):
    help = 'Import Syrian P-codes, Arabic names and boundaries from the frontend GeoJSON files.'

    def add_arguments(self, parser):
        parser.add_argument('--assets-dir', type=Path,
                            default=settings.BASE_DIR.parent / 'emaar-frontend' / 'src' / 'assets')

    @transaction.atomic
    def handle(self, *args, **options):
        parents = {}
        seen = set()
        counts = []
        for level in (1, 2, 3):
            path = Path(options['assets_dir']) / f'syr_admin{level}.geojson'
            try:
                features = json.loads(path.read_text(encoding='utf-8-sig'))['features']
            except (OSError, KeyError, TypeError, ValueError) as exc:
                raise CommandError(f'{path}: {exc}') from exc
            if not isinstance(features, list) or not features:
                raise CommandError(f'{path}: missing features')

            prefix = f'adm{level}'
            rows = []
            for index, feature in enumerate(features, 1):
                try:
                    props = {key.lower(): value for key, value in feature['properties'].items()}
                    code = props[f'{prefix}_pcode'].strip()
                    name = (props.get(f'{prefix}_name1') or props.get(f'{prefix}_ar')
                            or props.get(f'{prefix}_name') or props.get(f'{prefix}_en') or '').strip()
                    if not code or not name or code in seen:
                        raise ValueError(f'Empty name/code or duplicate P-code {code}')
                    parent_id = None
                    if level > 1:
                        parent_code = props.get(f'adm{level-1}_pcode') or props.get('parent_pcode')
                        if parent_code not in parents:
                            raise ValueError(f'Unknown parent {parent_code} for {code}')
                        parent_id = parents[parent_code]
                    rows.append(AdminBoundary(
                        p_code=code, governorate_district=name, h3_index='', level=level,
                        parent_id=parent_id, geom=multipolygon(feature['geometry']),
                    ))
                    seen.add(code)
                except (KeyError, AttributeError, TypeError, ValueError, GEOSException) as exc:
                    raise CommandError(f'{path.name}, feature {index}: {exc}') from exc

            # Upsert by P-code without replacing UUIDs referenced by assets and import logs.
            AdminBoundary.objects.bulk_create(
                rows, batch_size=25, update_conflicts=True, unique_fields=['p_code'],
                update_fields=['governorate_district', 'h3_index', 'geom', 'level', 'parent'],
            )
            parents = dict(AdminBoundary.objects.filter(
                p_code__in=[r.p_code for r in rows]).values_list('p_code', 'pk'))
            counts.append(len(rows))

        self.stdout.write(self.style.SUCCESS(
            f'Governorates: {counts[0]} | Districts: {counts[1]} | Subdistricts: {counts[2]} | Total: {sum(counts)}'
        ))
