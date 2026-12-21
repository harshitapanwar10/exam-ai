from rest_framework import serializers

from .models import QuestionResult, TestResult


class ResultSerializer(serializers.ModelSerializer):
    test_title = serializers.CharField(source="test.title", read_only=True)
    attempt_number = serializers.IntegerField(source="attempt.attempt_number", read_only=True)
    submitted_at = serializers.DateTimeField(source="attempt.submitted_at", read_only=True)
    auto_submitted = serializers.SerializerMethodField()

    class Meta:
        model = TestResult
        fields = ["id", "attempt", "test", "test_title", "attempt_number", "score", "max_score", "total_marks", "percentage",
                  "correct_count", "incorrect_count", "unanswered_count", "void_count", "unverified_count", "accuracy",
                  "time_taken_seconds", "submitted_at", "auto_submitted", "version", "rescored_at"]
        read_only_fields = fields

    def get_auto_submitted(self, o) -> bool:
        return o.attempt.status == "auto_submitted"


class QuestionBreakdownSerializer(serializers.ModelSerializer):
    """Per-question outcome. Only served once the test's answer-release policy allows it."""
    class Meta:
        model = QuestionResult
        fields = ["position", "selected_option", "correct_option", "outcome", "marks", "negative_marks", "marks_awarded",
                  "answer_basis", "marked_for_review", "time_spent_seconds", "subject", "topic"]
        read_only_fields = fields
