from rest_framework import serializers
from rest_framework.validators import UniqueValidator
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from django.contrib.auth import get_user_model
from .models import Role, UserSession

User = get_user_model()


class LoginSerializer(TokenObtainPairSerializer):
    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token['role'] = user.role.role_name if user.role_id else None
        token['username'] = user.username
        return token

    def validate(self, attrs):
        identifier = attrs['username'].strip()
        if '@' in identifier and not User.objects.filter(username=identifier).exists():
            matches = list(User.objects.filter(email__iexact=identifier).values_list('username', flat=True)[:2])
            if len(matches) == 1:
                identifier = matches[0]
        data = super().validate({**attrs, 'username': identifier})
        data['user'] = {
            'id': str(self.user.pk),
            'username': self.user.username,
            'email': self.user.email,
            'role_name': self.user.role.role_name if self.user.role_id else None,
        }
        return data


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
    password = serializers.CharField(
        write_only=True, min_length=8, trim_whitespace=False,
        error_messages={'min_length': 'كلمة المرور يجب أن تكون 8 أحرف على الأقل'},
    )
    role_name = serializers.ChoiceField(
        choices=['admin', 'gov_employee', 'engineer', 'field_team', 'donor'],
        write_only=True, default='engineer',
    )

    class Meta:
        model = User
        fields = ('username', 'email', 'password', 'first_name', 'last_name', 'role_name')

    def get_fields(self):
        fields = super().get_fields()
        for field, message in (
            ('username', 'اسم المستخدم مستخدم بالفعل.'),
            ('email', 'البريد الإلكتروني مسجّل بالفعل.'),
        ):
            for validator in fields[field].validators:
                if isinstance(validator, UniqueValidator):
                    validator.message = message
                    if field == 'email':
                        # Login and password reset both look up email case-insensitively.
                        validator.lookup = 'iexact'
        return fields

    def validate_password(self, value):
        if len(value.strip()) < 8:
            raise serializers.ValidationError('كلمة المرور يجب أن تكون 8 أحرف على الأقل')
        return value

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
