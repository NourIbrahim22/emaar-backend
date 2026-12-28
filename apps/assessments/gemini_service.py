from django.conf import settings
from google import genai
from google.genai import types


class AssistantUnavailable(Exception):
    pass


DEFAULT_INSTRUCTION = (
    "أنت مساعد ذكي لمنصة إعمار لتخطيط إعادة الإعمار. أجب بالعربية بشكل مفيد ومختصر. "
    "لا تملك وصولاً إلى بيانات المنصة. لا تخترع أرقاماً أو تفاصيل مشاريع، واطلب البيانات اللازمة."
)


def ask_gemini(prompt: str, history: list = None, system_instruction: str = None) -> str:
    if not settings.GEMINI_API_KEY:
        raise AssistantUnavailable()
    turns = [*(history or []), {"role": "user", "content": prompt}]
    contents = [
        types.Content(role=turn["role"], parts=[types.Part(text=turn["content"])])
        for turn in turns
    ]
    try:
        with genai.Client(
            api_key=settings.GEMINI_API_KEY,
            http_options=types.HttpOptions(
                timeout=120000,
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        ) as client:
            response = client.models.generate_content(
                model=settings.GEMINI_MODEL,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction or DEFAULT_INSTRUCTION,
                    max_output_tokens=4096,
                ),
            )
            reply = (response.text or "").strip()
    except Exception:
        # Keep SDK errors and request details out of API responses.
        raise AssistantUnavailable() from None
    if not reply:
        raise AssistantUnavailable()
    return reply
