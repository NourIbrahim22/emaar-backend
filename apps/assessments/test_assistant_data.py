from unittest.mock import patch

from django.test import SimpleTestCase
from apps.accounts.models import User
from .assistant_data import general_history, platform_answer, topics, normalize


class LocalAssistantTests(SimpleTestCase):
    def test_chart_does_not_match_plans(self):
        self.assertEqual(topics(normalize("مخطط دائري للأضرار")), ["damage"])
        self.assertEqual(topics(normalize("مخطط أعمدة للإشعارات")), ["notifications"])

    @patch("apps.assessments.assistant_data.read_metric")
    def test_change_type_keeps_query_and_scope(self, read):
        user = User()
        read.return_value = dict(title="المهام", summary="2", rows=[dict(label="معلقة", value=2)])
        first = platform_answer(user, "ارسم المهام في حلب")
        self.assertEqual(first["charts"][0]["type"], "bar")
        second = platform_answer(user, "حوّله إلى دائري", first["context"])
        self.assertEqual(second["charts"][0]["type"], "pie")
        self.assertEqual(second["charts"][0]["rows"], first["charts"][0]["rows"])
        read.assert_called_with(user, "tasks", first["context"])
        self.assertEqual(read.call_count, 2)

    def test_platform_history_stays_local(self):
        turns = [{"role": "user", "content": "كم عدد مشاريعي؟"},
                 {"role": "model", "content": "**من بيانات المنصة**\nprivate"}]
        self.assertEqual(general_history(turns), [])

    @patch("apps.assessments.assistant_data.read_metric")
    def test_empty_chart(self, read):
        read.return_value = dict(title="المشاريع", summary="0", rows=[dict(label="معتمد", value=0)])
        self.assertEqual(platform_answer(User(), "ارسم مشاريعي")["charts"], [])

    def test_explicit_values(self):
        result = platform_answer(User(), "ارسم مخططاً: حلب: ١٢، دمشق: ٨")
        chart = result["charts"][0]
        self.assertEqual(chart["rows"], [{"label": "حلب", "value": 12}, {"label": "دمشق", "value": 8}])
        changed = platform_answer(User(), "حوله إلى حلقي", result["context"])
        self.assertEqual(changed["charts"][0]["type"], "donut")

    def test_general_question(self):
        self.assertIsNone(platform_answer(User(), "ما هي أولويات تخطيط إعادة الإعمار؟"))
