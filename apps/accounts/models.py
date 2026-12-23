from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    ROLE_CHOICES = [
        ('admin', 'مدير النظام (مراقب)'),
        ('gov_employee', 'موظف إدارة النظام'),
        ('engineer', 'مهندس مدني'),
        ('donor', 'جهة مانحة'),
        ('field_team', 'فريق ميداني'),
    ]
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default='engineer')
    phone = models.CharField(max_length=20, blank=True)

    def __str__(self):
        return f"{self.username} ({self.role})"