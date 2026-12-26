from rest_framework.test import APITestCase

from .models import User


class RegistrationTests(APITestCase):
    url = '/api/accounts/register/'
    payload = dict(username='new@example.org', email='new@example.org',
                   password='Example-859!', role_name='engineer')

    def register(self, **changes):
        return self.client.post(self.url, self.payload | changes, format='json')

    def test_allowed_roles_and_password(self):
        for role in ('admin', 'gov_employee', 'engineer', 'donor', 'field_team'):
            email = role + '@example.org'
            response = self.register(username=email, email=email, role_name=role)
            self.assertEqual(response.status_code, 201)
            user = User.objects.get(email=email)
            self.assertEqual(user.role.role_name, role)
            self.assertTrue(user.check_password(self.payload['password']))
            self.assertFalse(user.is_staff)
            self.assertFalse(user.is_superuser)
            self.assertNotIn('password', response.data)

    def test_duplicates(self):
        self.assertEqual(self.register().status_code, 201)
        name = self.register(email='other@example.org')
        self.assertEqual(name.status_code, 400)
        self.assertIn('اسم المستخدم', str(name.data['username'][0]))
        email = self.register(username='other', email='NEW@example.org')
        self.assertEqual(email.status_code, 400)
        self.assertIn('البريد الإلكتروني', str(email.data['email'][0]))
        self.assertEqual(User.objects.count(), 1)

    def test_unknown_role_and_short_passwords(self):
        response = self.register(role_name='unknown')
        self.assertEqual(response.status_code, 400)
        self.assertIn('role_name', response.data)
        for password in ('short', '        '):
            self.assertEqual(self.register(password=password).status_code, 400)
        self.assertFalse(User.objects.exists())

    def test_login_after_registration(self):
        for role in ('admin', 'gov_employee', 'engineer', 'donor', 'field_team'):
            with self.subTest(role=role):
                email = role + '@example.org'
                self.assertEqual(self.register(username=role, email=email, role_name=role).status_code, 201)
                for identifier in (role, email.upper()):
                    response = self.client.post('/api/accounts/login/', {
                        'username': identifier, 'password': self.payload['password'], 'role': 'admin',
                    }, format='json')
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.data['user']['role_name'], role)
                    self.assertTrue(response.data['refresh'])
                    profile = self.client.get('/api/accounts/me/', HTTP_AUTHORIZATION='Bearer ' + response.data['access'])
                    self.assertEqual(profile.status_code, 200)
                    self.assertEqual(profile.data['role_name'], role)

    def test_registration_cors(self):
        response = self.client.options(self.url, HTTP_ORIGIN='http://localhost:5173',
                                       HTTP_ACCESS_CONTROL_REQUEST_HEADERS='content-type,x-csrftoken')
        self.assertIn('X-CSRFToken', response['Access-Control-Allow-Headers'])
        self.assertEqual(response['Access-Control-Allow-Credentials'], 'true')
