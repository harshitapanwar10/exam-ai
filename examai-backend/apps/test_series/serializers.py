from decimal import Decimal

from rest_framework import serializers

from apps.examinations.models import Examination
from apps.question_papers.models import UploadedPaper
from apps.questions.models import Question
from apps.questions.serializers import QuestionSerializer
from apps.subjects.models import Subject, Topic

from .models import TestQuestion, TestSeries

EDITABLE = ["title", "description", "kind", "language", "examination", "subject", "topic", "duration_minutes",
            "marks_per_question", "negative_marks_per_question", "allow_unverified_answers", "visibility",
            "answer_release_policy", "retake_policy", "max_attempts", "available_from", "available_until"]


class TestSeriesSerializer(serializers.ModelSerializer):
    is_bookmarked = serializers.SerializerMethodField()
    is_owner = serializers.SerializerMethodField()

    class Meta:
        model = TestSeries
        fields = ["id", "created_by", "is_owner", *EDITABLE, "source_paper", "publication_status", "moderation_note",
                  "published_at", "answers_released_at", "question_count", "total_marks", "attempt_count", "is_bookmarked",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_by", "source_paper", "publication_status", "moderation_note", "published_at",
                            "answers_released_at", "question_count", "total_marks", "attempt_count", "created_at", "updated_at"]

    def get_is_bookmarked(self, obj) -> bool:
        marked = self.context.get("bookmarked_ids")
        if marked is not None:
            return obj.pk in marked
        u = self.context["request"].user
        return obj.bookmarks.filter(user=u).exists()

    def get_is_owner(self, obj) -> bool:
        return obj.created_by_id == self.context["request"].user.pk

    def validate(self, a):
        inst = self.instance
        g = lambda k: a.get(k, getattr(inst, k, None))
        if g("negative_marks_per_question") is not None and g("marks_per_question") is not None and \
                g("negative_marks_per_question") > g("marks_per_question"):
            raise serializers.ValidationError({"negative_marks_per_question": "Negative marks cannot exceed the marks for a correct answer."})
        if g("marks_per_question") is not None and g("marks_per_question") <= 0:
            raise serializers.ValidationError({"marks_per_question": "Must be greater than zero."})
        if (g("negative_marks_per_question") or 0) < 0:
            raise serializers.ValidationError({"negative_marks_per_question": "Cannot be negative."})
        if g("duration_minutes") is not None and not (1 <= g("duration_minutes") <= 600):
            raise serializers.ValidationError({"duration_minutes": "Must be between 1 and 600."})
        if g("available_from") and g("available_until") and g("available_until") <= g("available_from"):
            raise serializers.ValidationError({"available_until": "Must be after available_from."})
        if g("retake_policy") == "limited" and not g("max_attempts"):
            raise serializers.ValidationError({"max_attempts": "Required for limited retakes."})
        if g("subject") and g("examination") and g("subject").examination_id != g("examination").pk:
            raise serializers.ValidationError({"subject": "Subject does not belong to this examination."})
        if g("topic") and g("subject") and g("topic").subject_id != g("subject").pk:
            raise serializers.ValidationError({"topic": "Topic does not belong to this subject."})
        return a


class TestQuestionSerializer(serializers.ModelSerializer):
    question = QuestionSerializer(read_only=True)

    class Meta:
        model = TestQuestion
        fields = ["id", "position", "marks", "negative_marks", "question"]


class TestDetailSerializer(TestSeriesSerializer):
    """Questions (with answers) are shown only to people who manage the test."""
    questions = serializers.SerializerMethodField()

    class Meta(TestSeriesSerializer.Meta):
        fields = TestSeriesSerializer.Meta.fields + ["questions"]

    def get_questions(self, obj) -> list:
        from .services import can_manage
        req = self.context["request"]
        if not can_manage(req.user, obj):
            return None
        tqs = obj.test_questions.select_related("question__answer").prefetch_related("question__options", "question__references")
        return TestQuestionSerializer(tqs, many=True, context=self.context).data


class FromPaperSerializer(serializers.Serializer):
    paper = serializers.PrimaryKeyRelatedField(queryset=UploadedPaper.objects.all())
    title = serializers.CharField(max_length=200, required=False)
    duration_minutes = serializers.IntegerField(min_value=1, max_value=600, required=False)
    marks_per_question = serializers.DecimalField(max_digits=6, decimal_places=2, min_value=Decimal("0.01"), required=False)
    negative_marks_per_question = serializers.DecimalField(max_digits=6, decimal_places=2, min_value=Decimal("0"), required=False)
    language = serializers.ChoiceField(choices=TestSeries.Language.choices, required=False)
    allow_unverified_answers = serializers.BooleanField(required=False)


class GenerateSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=200, required=False)
    examination = serializers.PrimaryKeyRelatedField(queryset=Examination.objects.all(), required=False)
    subject = serializers.PrimaryKeyRelatedField(queryset=Subject.objects.all(), required=False)
    topic = serializers.PrimaryKeyRelatedField(queryset=Topic.objects.all(), required=False)
    count = serializers.IntegerField(min_value=1, max_value=100, default=20)
    difficulty = serializers.ChoiceField(choices=["any", "easy", "medium", "hard"], default="any")
    duration_minutes = serializers.IntegerField(min_value=1, max_value=600, required=False)
    marks_per_question = serializers.DecimalField(max_digits=6, decimal_places=2, min_value=Decimal("0.01"), required=False)
    negative_marks_per_question = serializers.DecimalField(max_digits=6, decimal_places=2, min_value=Decimal("0"), required=False)
    language = serializers.ChoiceField(choices=TestSeries.Language.choices, required=False)
    allow_unverified_answers = serializers.BooleanField(required=False)


class QuestionItemSerializer(serializers.Serializer):
    question = serializers.UUIDField()
    marks = serializers.DecimalField(max_digits=6, decimal_places=2, min_value=Decimal("0.01"), required=False)
    negative_marks = serializers.DecimalField(max_digits=6, decimal_places=2, min_value=Decimal("0"), required=False)

    def validate(self, a):
        if a.get("negative_marks") is not None and a["negative_marks"] > a.get("marks", Decimal("1000")):
            raise serializers.ValidationError("Negative marks cannot exceed marks.")
        return a


class SetQuestionsSerializer(serializers.Serializer):
    questions = QuestionItemSerializer(many=True)
