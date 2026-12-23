import uuid
from django.contrib.auth.models import AbstractUser
from django.db import models
from apps.common.models import UUIDModel


class Role(UUIDModel):
    role_name = models.CharField(max_length=50, unique=True)
    permissions = models.JSONField(default=dict)


class User(AbstractUser):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True)
    is_2fa_enabled = models.BooleanField(default=False)
    sso_provider = models.CharField(max_length=50, blank=True)
    role = models.ForeignKey(Role, null=True, on_delete=models.SET_NULL)


class UserSession(UUIDModel):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='sessions')
    login_timestamp = models.DateTimeField(auto_now_add=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    is_active = models.BooleanField(default=True)