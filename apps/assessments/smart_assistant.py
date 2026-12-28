from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .assistant_data import general_history, platform_answer
from .gemini_service import AssistantUnavailable, ask_gemini
from .permissions import IsEngineer


class TurnSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=("user", "model"))
    content = serializers.CharField(max_length=20000)


class QuerySerializer(serializers.Serializer):
    message = serializers.CharField(max_length=4000)
    context = serializers.CharField(max_length=4000, required=False, allow_blank=True)
    history = TurnSerializer(many=True, required=False, max_length=20)


class SmartAssistant(APIView):
    permission_classes = [IsEngineer]

    def post(self, request):
        query = QuerySerializer(data=request.data)
        query.is_valid(raise_exception=True)
        data = query.validated_data
        result = platform_answer(request.user, data["message"], data.get("context", ""))
        if result is not None:
            return Response(result)
        try:
            reply = ask_gemini(data["message"], general_history(data.get("history", [])))
        except AssistantUnavailable:
            return Response(
                {"error": "المساعد الذكي غير متاح حالياً. حاول مرة أخرى."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        return Response({"reply": reply})
