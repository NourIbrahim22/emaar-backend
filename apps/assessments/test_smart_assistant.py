from types import SimpleNamespace
from unittest.mock import patch

from django.test import override_settings
from rest_framework.test import APISimpleTestCase


@override_settings(GEMINI_API_KEY="test-key")
class SmartAssistantTests(APISimpleTestCase):
    url = "/api/assessments/smart-assistant/"

    def setUp(self):
        self.role = SimpleNamespace(role_name="engineer")
        self.client.force_authenticate(SimpleNamespace(is_authenticated=True, role=self.role))
        client = patch("apps.assessments.gemini_service.genai.Client")
        self.generate = client.start().return_value.__enter__.return_value.models.generate_content
        self.addCleanup(client.stop)

    def test_history(self):
        self.generate.return_value.text = "answer"
        history = [{"role": "user", "content": "first"}, {"role": "model", "content": "second"}]
        response = self.client.post(self.url, {"message": "third", "history": history}, format="json")
        self.assertEqual(response.data, {"reply": "answer"})
        turns = self.generate.call_args.kwargs["contents"]
        self.assertEqual([(t.role, t.parts[0].text) for t in turns],
                         [("user", "first"), ("model", "second"), ("user", "third")])

    def test_errors(self):
        self.generate.side_effect = TimeoutError("test-key")
        response = self.client.post(self.url, {"message": "hello"}, format="json")
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("test-key", response.data["error"])

    def test_invalid_or_forbidden(self):
        for body in [{"message": " "}, {"message": "ok", "history": [{"role": "system", "content": "x"}]}]:
            self.assertEqual(self.client.post(self.url, body, format="json").status_code, 400)
        self.role.role_name = "donor"
        self.assertEqual(self.client.post(self.url, {"message": "hello"}, format="json").status_code, 403)
        self.generate.assert_not_called()
