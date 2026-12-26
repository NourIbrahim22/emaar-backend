import logging
from smtplib import SMTPException
from urllib.parse import urlencode
from uuid import UUID

from rest_framework import generics, permissions
from rest_framework.response import Response
from rest_framework.views import APIView
from django.contrib.auth import get_user_model

from .serializers import LoginSerializer, UserSerializer, RegisterSerializer, RoleSerializer
from .models import Role
from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as PasswordError
from django.db import transaction
from rest_framework import serializers
from rest_framework_simplejwt.tokens import RefreshToken, TokenError
from rest_framework_simplejwt.views import TokenObtainPairView
from rest_framework_simplejwt.token_blacklist.models import OutstandingToken, BlacklistedToken
from .permissions import IsAdminOrGov
from apps.assessments.utils import log_action

User = get_user_model()


class CustomTokenObtainPairView(TokenObtainPairView):
    serializer_class = LoginSerializer
    permission_classes = [permissions.AllowAny]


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
        try:
            email = serializers.EmailField(max_length=254).run_validation(request.data.get('email'))
        except serializers.ValidationError:
            return Response({'detail': 'أدخل عنوان بريد إلكتروني صالحاً.'}, status=400)
        result = {'detail': 'إذا كان البريد مسجلاً، ستصلك رسالة لإعادة التعيين'}
        users = list(User.objects.filter(email__iexact=email, is_active=True)[:2])
        if len(users) == 1 and users[0].has_usable_password():
            user = users[0]
            log_action(user, 'password_reset_requested')
            token = f'{user.pk}:{default_token_generator.make_token(user)}'
            if settings.DEBUG:
                result['reset_token'] = token
            elif settings.PASSWORD_RESET_EMAIL_ENABLED:
                body = f'رمز استعادة كلمة المرور في إعمار\n{token}'
                if settings.PASSWORD_RESET_FRONTEND_URL:
                    link = settings.PASSWORD_RESET_FRONTEND_URL + '#' + urlencode({'token': token})
                    body += f'\n\nلتعيين كلمة مرور جديدة، افتح الرابط التالي\n{link}'
                try:
                    user.email_user('استعادة كلمة المرور في إعمار', body)
                except (SMTPException, OSError):
                    logging.getLogger(__name__).error('Password reset email delivery failed')
        return Response(result, headers={'Cache-Control': 'no-store'})


class ConfirmReset(PasswordReset):
    @transaction.atomic
    def post(self, request):
        invalid = {'detail': 'رمز الاستعادة غير صالح أو انتهت صلاحيته.'}
        token = request.data.get('token')
        if not isinstance(token, str) or len(token) > 256:
            return Response(invalid, status=400)
        uid, _, code = token.strip().partition(':')
        try:
            pk = UUID(uid)
        except ValueError:
            return Response(invalid, status=400)
        user = User.objects.select_for_update().filter(pk=pk, is_active=True).first()
        if not user or not user.has_usable_password() or not default_token_generator.check_token(user, code):
            return Response(invalid, status=400)
        password = request.data.get('new_password')
        if not isinstance(password, str) or len(password) < 8:
            return Response({'detail': 'يجب أن تتكون كلمة المرور من 8 أحرف على الأقل.'}, status=400)
        try:
            validate_password(password, user)
        except PasswordError:
            return Response({'detail': 'اختر كلمة مرور أقوى، غير شائعة ولا تشبه بيانات حسابك، وتحتوي على غير الأرقام.'}, status=400)
        user.set_password(password)
        user.save(update_fields=['password'])
        for outstanding in OutstandingToken.objects.filter(user=user):
            BlacklistedToken.objects.get_or_create(token=outstanding)
        log_action(user, 'password_reset_completed')
        return Response({'detail': 'تم تغيير كلمة المرور بنجاح'})
