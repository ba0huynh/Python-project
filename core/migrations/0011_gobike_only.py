"""Disable GoCar 4 / 7 FareRules so GoXe serves only GoBike for now (re-enableable in /admin)."""
from django.db import migrations


def gobike_only(apps, schema_editor):
    FareRule = apps.get_model('core', 'FareRule')
    FareRule.objects.filter(vehicle_type='bike').update(is_active=True)
    FareRule.objects.filter(vehicle_type__in=['car4', 'car7']).update(is_active=False)


def restore_all(apps, schema_editor):
    FareRule = apps.get_model('core', 'FareRule')
    FareRule.objects.filter(vehicle_type__in=['bike', 'car4', 'car7']).update(is_active=True)


class Migration(migrations.Migration):
    dependencies = [('core', '0010_alter_driverprofile_current_heading_and_more')]
    operations = [migrations.RunPython(gobike_only, restore_all)]
