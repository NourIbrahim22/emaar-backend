from urllib.parse import parse_qs, urlsplit

from django.core import mail
from django.test import override_settings
from rest_framework.test import APITestCase

from apps.assessments.models import AuditLog
from .models import Role, User


class PasswordResetTests(APITestCase):
    url = '/api/accounts/password-reset/'

    def setUp(self):
        self.user = User.objects.create_user(
            username='reset-test', email='reset@example.org', password='Initial_8245!',
            role=Role.objects.get(role_name='engineer'),
        )

    def request_reset(self, email):
        return self.client.post(self.url, {'email': email}, format='json')

    def confirm(self, token, password='Replacement_384!'):
        return self.client.post(self.url+'confirm/', {'token': token, 'new_password': password}, format='json')

    @override_settings(DEBUG=True)
    def test_debug_flow(self):
        response = self.request_reset(self.user.email.upper())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Cache-Control'], 'no-store')
        token = response.data['reset_token']
        missing = self.request_reset('unknown@example.org')
        self.assertEqual(missing.status_code, 200)
        self.assertEqual(missing.data, {'detail': response.data['detail']})
        self.assertEqual(self.request_reset('invalid').status_code, 400)
        for invalid in ('invalid', str(self.user.pk)+':invalid', None):
            result = self.confirm(invalid)
            self.assertEqual(result.status_code, 400)
            self.assertIn('detail', result.data)
        self.assertEqual(self.confirm(token, 'Abc!23').status_code, 400)
        self.assertEqual(self.confirm(token, '1234567890').status_code, 400)
        self.assertEqual(self.confirm(token).status_code, 200)
        self.assertEqual(self.confirm(token).status_code, 400)
        login = self.client.post('/api/accounts/login/', {
            'username': self.user.email, 'password': 'Replacement_384!',
        })
        self.assertEqual(login.status_code, 200)
        self.assertEqual(list(AuditLog.objects.filter(user=self.user, action_type__startswith='password_reset')
                              .order_by('timestamp').values_list('action_type', flat=True)),
                         ['password_reset_requested', 'password_reset_completed'])

    @override_settings(DEBUG=False, PASSWORD_RESET_EMAIL_ENABLED=True,
                       EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
                       PASSWORD_RESET_FRONTEND_URL='https://example.org/forgot-password')
    def test_production_email(self):
        known = self.request_reset(self.user.email)
        unknown = self.request_reset('unknown@example.org')
        self.assertEqual(known.status_code, 200)
        self.assertEqual(unknown.status_code, known.status_code)
        self.assertEqual(known.content, unknown.content)
        self.assertEqual(set(known.data), {'detail'})
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.user.email])
        link = urlsplit(mail.outbox[0].body.splitlines()[-1])
        self.assertEqual(link.path, '/forgot-password')
        self.assertEqual(self.confirm(parse_qs(link.fragment)['token'][0]).status_code, 200)
