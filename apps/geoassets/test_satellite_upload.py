from base64 import b64decode
from tempfile import TemporaryDirectory

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.accounts.models import Role, User
from .models import SatelliteImageUpload


class SatelliteUploadTests(APITestCase):
    url = '/api/geo/satellite-uploads/'
    png = b64decode(
        'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='
    )

    def setUp(self):
        media = TemporaryDirectory()
        self.addCleanup(media.cleanup)
        self.enterContext(override_settings(MEDIA_ROOT=media.name))
        self.engineer = User.objects.create(
            username='uploader', email='uploader@example.org',
            role=Role.objects.create(role_name='engineer'),
        )
        self.client.force_authenticate(self.engineer)

    def upload(self, content):
        return self.client.post(self.url, {
            'image': SimpleUploadedFile('same.png', content, content_type='image/png'),
            'capture_date': timezone.now().isoformat(),
            'resolution_type': 'unknown',
            'minio_raw_path': 'client-supplied.png',
        }, format='multipart')

    def test_storage_assigns_distinct_relative_paths(self):
        paths = set()
        for _ in range(2):
            response = self.upload(self.png)
            self.assertEqual(response.status_code, 201)
            data = response.json()
            self.assertEqual(set(data), {'id', 'image', 'minio_raw_path', 'capture_date', 'resolution_type'})
            upload = SatelliteImageUpload.objects.get(pk=data['id'])
            self.assertEqual(upload.analyst_user, self.engineer)
            self.assertEqual(data['minio_raw_path'], upload.image.name)
            self.assertEqual(upload.minio_raw_path, upload.image.name)
            self.assertRegex(upload.image.name, r'^satellite/\d{4}/\d{2}/')
            self.assertTrue(data['image'].endswith(upload.image.url))
            with upload.image.open() as image:
                self.assertEqual(image.read(), self.png)
            paths.add(upload.image.name)
        self.assertEqual(len(paths), 2)

    def test_invalid_uploads_and_non_engineer(self):
        self.assertEqual(self.upload(b'not an image').status_code, 400)
        self.assertEqual(self.client.post(self.url, {}, format='json').status_code, 415)
        self.engineer.role = Role.objects.create(role_name='donor')
        self.engineer.save(update_fields=['role'])
        self.assertEqual(self.upload(self.png).status_code, 403)
        self.assertFalse(SatelliteImageUpload.objects.exists())
