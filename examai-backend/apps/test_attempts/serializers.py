from rest_framework import serializers

from . import services
from .models import TestAttempt


class AttemptSerializer(serializers.ModelSerializer):
    test_title = serializers.CharField(source="test.title", read_only=True)
    duration_minutes = serializers.IntegerField(source="test.duration_minutes", read_only=True)
    question_count = serializers.IntegerField(source="test.question_count", read_only=True)
    remaining_seconds = serializers.SerializerMethodField()
    server_time = serializers.SerializerMethodField()
    result_available = serializers.SerializerMethodField()

    class Meta:
        model = TestAttempt
        fields = ["id", "test", "test_title", "attempt_number", "status", "started_at", "deadline_at", "submitted_at",
                  "duration_minutes", "question_count", "remaining_seconds", "server_time", "result_available"]
        read_only_fields = fields

    def get_remaining_seconds(self, o) -> int:
        return services.remaining_seconds(o)

    def get_server_time(self, o) -> str:
        from django.utils import timezone
        return timezone.now()

    def get_result_available(self, o) -> bool:
        return o.is_finished and hasattr(o, "result")


class StartSerializer(serializers.Serializer):
    test = serializers.UUIDField()


class ResponseItemSerializer(serializers.Serializer):
    test_question = serializers.UUIDField()
    selected_option = serializers.ChoiceField(choices=list("ABCDE"), allow_null=True, allow_blank=True, required=False)
    marked_for_review = serializers.BooleanField(required=False)
    time_spent_seconds = serializers.IntegerField(min_value=0, max_value=36000, required=False)


class SaveSerializer(serializers.Serializer):
    responses = ResponseItemSerializer(many=True, allow_empty=False, max_length=300)


class SubmitSerializer(serializers.Serializer):
    responses = ResponseItemSerializer(many=True, required=False, max_length=300)
