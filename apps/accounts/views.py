from rest_framework import generics, permissions
from rest_framework.response import Response
from rest_framework.views import APIView
from django.contrib.auth import get_user_model

from .serializers import UserSerializer, RegisterSerializer, RoleSerializer
from .models import Role
from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as PasswordError
from django.db import transaction
from rest_framework import serializers
from rest_framework_simplejwt.tokens import RefreshToken, TokenError
from rest_framework_simplejwt.token_blacklist.models import OutstandingToken, BlacklistedToken
from .permissions import IsAdminOrGov

User = get_user_model()


class RegisterView(generics.CreateAPIView):
    queryset = User.objects.all()
    serializer_class = RegisterSerializer
    permission_classes = [permissions.AllowAny]


class MeView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        return Response(UserSerializer(request.user).data)


class RoleListView(generics.ListAPIView):
    queryset = Role.objects.all()
    serializer_class = RoleSerializer
    permission_classes = [permissions.IsAuthenticated]


class UserListView(generics.ListAPIView):
    queryset = User.objects.select_related('role').all()
    serializer_class = UserSerializer
    permission_classes = [IsAdminOrGov]


class TwoFactor(APIView):
    def patch(self, request):
        value = request.data.get('is_2fa_enabled')
        if not isinstance(value, bool):
            raise serializers.ValidationError('Expected a boolean.')
        request.user.is_2fa_enabled = value
        request.user.save(update_fields=['is_2fa_enabled'])
        return Response({'is_2fa_enabled': value})


class Logout(APIView):
    def post(self, request):
        if request.data.get('refresh'):
            try:
                token = RefreshToken(serializers.CharField().run_validation(request.data['refresh']))
                if str(token['user_id']) != str(request.user.pk):
                    raise serializers.ValidationError('Invalid refresh token.')
                token.blacklist()
            except TokenError:
                pass
        return Response({'ok': True})


class PasswordReset(APIView):
    authentication_classes = []
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        email = serializers.EmailField().run_validation(request.data.get('email'))
        result = {'ok': True}
        users = list(User.objects.filter(email__iexact=email, is_active=True)[:2])
        if len(users) == 1:
            user = users[0]
            token = f'{user.pk}:{default_token_generator.make_token(user)}'
            if settings.DEBUG:
                result['token'] = token
            elif getattr(settings, 'PASSWORD_RESET_EMAIL_ENABLED', False):
                user.email_user('Password reset', token)
        return Response(result)


class ConfirmReset(PasswordReset):
    @transaction.atomic
    def post(self, request):
        token = serializers.CharField().run_validation(request.data.get('token'))
        uid, _, code = token.partition(':')
        pk = serializers.UUIDField().run_validation(uid)
        user = User.objects.select_for_update().filter(pk=pk, is_active=True).first()
        if not user or not default_token_generator.check_token(user, code):
            raise serializers.ValidationError('Invalid reset token.')
        password = serializers.CharField(trim_whitespace=False).run_validation(request.data.get('new_password'))
        try:
            validate_password(password, user)
        except PasswordError as exc:
            raise serializers.ValidationError({'new_password': exc.messages})
        user.set_password(password)
        user.save(update_fields=['password'])
        for outstanding in OutstandingToken.objects.filter(user=user):
            BlacklistedToken.objects.get_or_create(token=outstanding)
        return Response({'ok': True})