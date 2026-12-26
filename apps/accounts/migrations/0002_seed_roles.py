from django.db import migrations


def seed_roles(apps, schema_editor):
    roles = apps.get_model('accounts', 'Role').objects.using(schema_editor.connection.alias)
    for name in ('admin', 'gov_employee', 'engineer', 'donor', 'field_team'):
        roles.get_or_create(role_name=name)


class Migration(migrations.Migration):
    dependencies = [('accounts', '0001_initial')]
    operations = [migrations.RunPython(seed_roles, migrations.RunPython.noop)]
