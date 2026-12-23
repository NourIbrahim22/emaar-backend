from django.contrib.gis.db import models

class AdminUnit(models.Model):
    pcode = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=200)
    parent = models.ForeignKey('self', null=True, blank=True, on_delete=models.SET_NULL)
    geom = models.MultiPolygonField(null=True, blank=True)

    def __str__(self):
        return f"{self.name} ({self.pcode})"


class Building(models.Model):
    DAMAGE_LEVELS = [
        ('intact', 'سليم'),
        ('minor', 'ضرر طفيف'),
        ('major', 'ضرر كبير'),
        ('destroyed', 'مدمر'),
    ]
    osm_id = models.CharField(max_length=50, null=True, blank=True)
    admin_unit = models.ForeignKey(AdminUnit, on_delete=models.PROTECT)
    geom = models.PolygonField()
    area_sqm = models.FloatField()
    damage_level = models.CharField(max_length=20, choices=DAMAGE_LEVELS, null=True, blank=True)
    confidence = models.FloatField(null=True, blank=True)
    verified = models.BooleanField(default=False)

    def __str__(self):
        return f"Building {self.id} ({self.damage_level or 'unassessed'})"