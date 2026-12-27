from rest_framework import serializers

from apps.examinations.models import Examination
from apps.questions.models import Question
from apps.subjects.models import Subject, Topic

from .models import AIJob, AIProcessingLog

from apps.test_series.models import TestSeries

LANG = serializers.ChoiceField(choices=TestSeries.Language.choices, default="both")


def describe_search(job) -> tuple[str, str]:
    """(status, plain-language message) for the answer-key page. status: off | ok | partial | failed | none."""
    st = job.search_stats or {}
    if not st:
        return "off", ""
    by = st.get("by_source") or {}
    req = sum(v.get("requests", 0) for v in by.values())
    failed = sum(v.get("failed", 0) for v in by.values())
    errors = {}
    for v in by.values():
        for k, n in (v.get("errors") or {}).items():
            errors[k] = errors.get(k, 0) + n
    why = ", ".join(f"{k} x{n}" for k, n in sorted(errors.items(), key=lambda kv: -kv[1])[:3])
    names = " + ".join(n.capitalize() for n in st.get("sources", [])) or "online search"
    if req + sum(v.get("cached", 0) for v in by.values()) == 0 and failed == 0:
        return "none", f"Online search ({names}) was not used in this run."
    if failed and not (req - failed > 0 or any(v.get("cached", 0) for v in by.values())):
        return "failed", f"Online search FAILED: {names} could not be reached ({why or 'unknown error'}). Answers are unverified AI suggestions."
    base = (f"Online search ({names}) worked: pages were found for {st.get('with_evidence', 0)} of {st.get('questions', 0)} questions, "
            f"and {st.get('supported', 0)} answers have a verified source.")
    if failed:
        return "partial", base + f" {failed} search request(s) failed ({why})."
    if st.get("paused"):
        return "partial", base + f" Searching was paused: {st['paused']}."
    return "ok", base


class AIJobSerializer(serializers.ModelSerializer):
    progress_percent = serializers.SerializerMethodField()
    search_status = serializers.SerializerMethodField()
    search_message = serializers.SerializerMethodField()

    def get_search_status(self, job) -> str:
        return describe_search(job)[0]

    def get_search_message(self, job) -> str:
        return describe_search(job)[1]

    class Meta:
        model = AIJob
        fields = ["id", "paper", "status", "force", "total", "processed", "source_supported", "ai_suggested", "needs_manual",
                  "skipped", "failed_batches", "only_missing", "only_uncertain", "question_ids", "provider", "model", "error", "progress_percent", "search_stats", "mode", "decision_stats", "search_status", "search_message", "started_at", "finished_at",
                  "created_at"]
        read_only_fields = fields

    def get_progress_percent(self, o) -> int:
        return 100 if o.status in ("completed", "failed") else (int(o.processed * 100 / o.total) if o.total else 0)


class EngineConfigSerializer(serializers.Serializer):
    """Admin choices for the decision engine. Providers must be one of gemini | openai | anthropic. No keys here."""
    PROVIDERS = ["gemini", "freeai", "openai", "anthropic"]
    free_only = serializers.BooleanField(required=False, help_text="True = paid providers never receive requests")
    primary_provider = serializers.CharField(allow_blank=True, required=False, max_length=20, help_text="gemini | openai | anthropic | empty")
    backup_provider = serializers.CharField(allow_blank=True, required=False, max_length=20, help_text="gemini | openai | anthropic | empty")
    enabled_providers = serializers.ListField(child=serializers.CharField(max_length=20), required=False, max_length=3)
    default_mode = serializers.CharField(required=False, max_length=10, help_text="fast | research | multi")

    def _one(self, v):
        if v and v not in self.PROVIDERS:
            raise serializers.ValidationError(f"Choose one of: {', '.join(self.PROVIDERS)}")
        return v

    validate_primary_provider = validate_backup_provider = _one

    def validate_enabled_providers(self, v):
        for x in v:
            self._one(x)
        return list(dict.fromkeys(v))

    def validate_default_mode(self, v):
        if v not in ("fast", "research", "multi"):
            raise serializers.ValidationError("Choose fast, research or multi.")
        return v
    max_research_attempts = serializers.IntegerField(min_value=1, max_value=3, required=False)
    daily_request_limits = serializers.DictField(child=serializers.IntegerField(min_value=1, max_value=1000000), required=False)
    price_per_million_tokens = serializers.DictField(child=serializers.FloatField(min_value=0, max_value=1000), required=False)

    def validate_daily_request_limits(self, v):
        bad = set(v) - set(self.PROVIDERS)
        if bad:
            raise serializers.ValidationError(f"Unknown provider(s): {', '.join(sorted(bad))}")
        return v

    validate_price_per_million_tokens = validate_daily_request_limits


class GenerateAnswersSerializer(serializers.Serializer):
    force = serializers.BooleanField(default=False)
    question_ids = serializers.ListField(child=serializers.UUIDField(), required=False, max_length=300,
                                         help_text="Only these questions (regenerate / selected). Empty = the whole paper.")
    only_missing = serializers.BooleanField(default=False, help_text="Retry: only questions that still have no usable answer")
    mode = serializers.ChoiceField(choices=["fast", "research", "multi"], required=False, help_text="Decision mode; empty = the administrator's default")
    only_uncertain = serializers.BooleanField(default=False, help_text="Regenerate only unverified / needs-manual / conflicting / unreadable answers")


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
