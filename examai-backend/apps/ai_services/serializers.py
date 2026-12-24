from rest_framework import serializers

from apps.examinations.models import Examination
from apps.questions.models import Question
from apps.subjects.models import Subject, Topic

from .models import AIJob, AIProcessingLog

from apps.test_series.models import TestSeries

LANG = serializers.ChoiceField(choices=TestSeries.Language.choices, default="both")


class AIJobSerializer(serializers.ModelSerializer):
    progress_percent = serializers.SerializerMethodField()

    class Meta:
        model = AIJob
        fields = ["id", "paper", "status", "force", "total", "processed", "source_supported", "ai_suggested", "needs_manual",
                  "skipped", "failed_batches", "only_missing", "question_ids", "provider", "model", "error", "progress_percent", "started_at", "finished_at",
                  "created_at"]
        read_only_fields = fields

    def get_progress_percent(self, o) -> int:
        return 100 if o.status in ("completed", "failed") else (int(o.processed * 100 / o.total) if o.total else 0)


class GenerateAnswersSerializer(serializers.Serializer):
    force = serializers.BooleanField(default=False)
    question_ids = serializers.ListField(child=serializers.UUIDField(), required=False, max_length=300,
                                         help_text="Only these questions (regenerate / selected). Empty = the whole paper.")
    only_missing = serializers.BooleanField(default=False, help_text="Retry: only questions that still have no usable answer")


class AskSerializer(serializers.Serializer):
    question = serializers.CharField(max_length=2000)
    language = LANG


class ConceptSerializer(serializers.Serializer):
    topic = serializers.CharField(max_length=300)
    language = LANG


class ExplainMCQSerializer(serializers.Serializer):
    question_id = serializers.UUIDField(required=False)
    question_text = serializers.CharField(max_length=3000, required=False)
    options = serializers.DictField(child=serializers.CharField(max_length=1000), required=False)
    language = LANG

    def validate(self, a):
        if a.get("question_id"):
            return a
        opts = a.get("options") or {}
        if not a.get("question_text") or len(opts) < 2 or any(k not in "ABCDE" or len(k) != 1 for k in opts):
            raise serializers.ValidationError("Provide question_id, or question_text with at least two options labelled A-E.")
        return a


class SimilarMCQSerializer(serializers.Serializer):
    question_id = serializers.UUIDField()
    count = serializers.IntegerField(min_value=1, max_value=10, default=3)
    language = LANG
    save = serializers.BooleanField(default=False)


class TopicQuestionsSerializer(serializers.Serializer):
    examination = serializers.PrimaryKeyRelatedField(queryset=Examination.objects.all(), required=False)
    subject = serializers.PrimaryKeyRelatedField(queryset=Subject.objects.all(), required=False)
    topic = serializers.PrimaryKeyRelatedField(queryset=Topic.objects.all(), required=False)
    topic_text = serializers.CharField(max_length=300, required=False)
    count = serializers.IntegerField(min_value=1, max_value=15, default=5)
    difficulty = serializers.ChoiceField(choices=["easy", "medium", "hard", "mixed"], default="mixed")
    language = LANG
    save = serializers.BooleanField(default=True)
    create_test = serializers.BooleanField(default=False)
    duration_minutes = serializers.IntegerField(min_value=1, max_value=600, required=False)

    def validate(self, a):
        if a.get("create_test") and not a.get("save", True):
            raise serializers.ValidationError("create_test needs save=true.")
        if not (a.get("topic") or a.get("topic_text") or a.get("subject")):
            raise serializers.ValidationError("Provide a topic, a subject or topic_text.")
        if a.get("topic") and a.get("subject") and a["topic"].subject_id != a["subject"].pk:
            raise serializers.ValidationError("Topic does not belong to the chosen subject.")
        return a


class AILogSerializer(serializers.ModelSerializer):
    user = serializers.StringRelatedField()

    class Meta:
        model = AIProcessingLog
        fields = ["id", "user", "feature", "provider", "model", "status", "paper", "job", "prompt_chars", "response_chars",
                  "source_count", "latency_ms", "error", "created_at"]
        read_only_fields = fields


class RecommendSerializer(serializers.Serializer):
    examination = serializers.PrimaryKeyRelatedField(queryset=Examination.objects.all(), required=False)
    language = LANG


class AnalyzeMistakesSerializer(serializers.Serializer):
    attempt = serializers.UUIDField()
    language = LANG
