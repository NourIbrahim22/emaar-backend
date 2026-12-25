from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from django.contrib.auth import get_user_model
from .models import Role, UserSession

User = get_user_model()


class LoginSerializer(TokenObtainPairSerializer):
    def validate(self, attrs):
        identifier = attrs['username'].strip()
        if '@' in identifier and not User.objects.filter(username=identifier).exists():
            matches = list(User.objects.filter(email__iexact=identifier).values_list('username', flat=True)[:2])
            if len(matches) == 1:
                identifier = matches[0]
        return super().validate({**attrs, 'username': identifier})


class RoleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Role
        fields = ('id', 'role_name', 'permissions')


class UserSerializer(serializers.ModelSerializer):
    role_name = serializers.CharField(source='role.role_name', read_only=True)

    class Meta:
        model = User
        fields = (
            'id', 'username', 'email', 'first_name', 'last_name',
            'role', 'role_name', 'is_2fa_enabled', 'sso_provider',
            'is_active', 'date_joined',
        )
        read_only_fields = ('id', 'date_joined')


class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, min_length=8)
    role_name = serializers.ChoiceField(choices=['engineer', 'field_team', 'donor'], write_only=True, default='engineer')

    class Meta:
        model = User
        fields = ('username', 'email', 'password', 'first_name', 'last_name', 'role_name')

    def create(self, validated_data):
        role_name = validated_data.pop('role_name', 'engineer')
        password = validated_data.pop('password')
        role, _ = Role.objects.get_or_create(
            role_name=role_name,
            defaults={'permissions': {}},
        )
        user = User(**validated_data)
        user.set_password(password)
        user.role = role
        user.save()
        return user
    
class UserSessionSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserSession
        fields = ('id', 'login_timestamp', 'ip_address', 'is_active')