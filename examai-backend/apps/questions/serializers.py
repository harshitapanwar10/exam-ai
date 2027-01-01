from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.core.permissions import is_staff_role

from .models import (AnswerHistory, AnswerReference, CorrectAnswer, Question, QuestionOption, SavedQuestion,
                     WrongAnswerEntry)
from .services import can_edit_question


class OptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = QuestionOption
        fields = ["label", "text_en", "text_hi", "image_path"]


class OptionInputSerializer(serializers.Serializer):
    label = serializers.ChoiceField(choices=QuestionOption.Label.choices)
    text_en = serializers.CharField(allow_blank=True, required=False, default="")
    text_hi = serializers.CharField(allow_blank=True, required=False, default="")

    def validate(self, attrs):
        if not (attrs.get("text_en") or attrs.get("text_hi")):
            raise serializers.ValidationError("Option text is required in English or Hindi.")
        return attrs


class ReferenceSerializer(serializers.ModelSerializer):
    class Meta:
        model = AnswerReference
        fields = ["id", "source_title", "source_url", "source_domain", "source_type", "is_official",
                  "supporting_text", "verification_date", "document_title", "chapter", "page_number", "priority"]
        read_only_fields = fields


class ReferenceInputSerializer(serializers.Serializer):
    source_title = serializers.CharField(max_length=300)
    source_url = serializers.URLField(max_length=1000, required=False, allow_blank=True, default="")
    source_type = serializers.ChoiceField(choices=AnswerReference.SourceType.choices, required=False)


class AnswerSerializer(serializers.ModelSerializer):
    class Meta:
        model = CorrectAnswer
        fields = ["correct_option", "explanation", "short_explanation", "answer_source", "ai_confidence_score",
                  "verification_status", "generated_by", "verified_at", "decision"]
        read_only_fields = fields


class QuestionSerializer(serializers.ModelSerializer):
    """Answers are included only for people allowed to manage the question, never for ordinary readers."""
    options = OptionSerializer(many=True, read_only=True)
    answer = serializers.SerializerMethodField()
    references = ReferenceSerializer(many=True, read_only=True)

    class Meta:
        model = Question
        fields = ["id", "paper", "question_number", "text_en", "text_hi", "examination", "subject", "topic",
                  "difficulty", "question_type", "has_figure", "source_page", "flags", "is_duplicate",
                  "is_incomplete", "verification_status", "extraction_confidence", "origin", "options",
                  "answer", "references", "created_at"]
        read_only_fields = ["id", "paper", "question_number", "has_figure", "source_page", "flags", "is_duplicate",
                            "is_incomplete", "extraction_confidence", "origin", "created_at"]

    @extend_schema_field(AnswerSerializer(allow_null=True))
    def get_answer(self, obj):
        request = self.context.get("request")
        if not request or not can_edit_question(request.user, obj):
            return None
        ans = getattr(obj, "answer", None)
        return AnswerSerializer(ans).data if ans else None

    def validate(self, attrs):
        if "verification_status" in attrs and attrs["verification_status"] == Question.Verification.VERIFIED:
            request = self.context.get("request")
            if request and not is_staff_role(request.user):
                raise serializers.ValidationError({"verification_status": "Only staff can mark text as verified."})
        return attrs


class OptionsReplaceSerializer(serializers.Serializer):
    options = OptionInputSerializer(many=True)


class CorrectAnswerInputSerializer(serializers.Serializer):
    correct_option = serializers.ChoiceField(choices=QuestionOption.Label.choices)
    reason = serializers.CharField()
    explanation = serializers.CharField(required=False, allow_blank=True)


class VerifyInputSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=[CorrectAnswer.Status.SOURCE_SUPPORTED,
                                              CorrectAnswer.Status.OFFICIALLY_VERIFIED])
    references = ReferenceInputSerializer(many=True, required=False, default=list)
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class DisputeInputSerializer(serializers.Serializer):
    reason = serializers.CharField()


class AnswerHistorySerializer(serializers.ModelSerializer):
    changed_by = serializers.StringRelatedField()

    class Meta:
        model = AnswerHistory
        fields = ["id", "old_option", "new_option", "old_status", "new_status", "change_type", "reason",
                  "changed_by", "created_at"]


def notebook_detail(question, user):
    """Question content for the student's own notebook lists. The correct answer / explanation appear only when
    the student has a scored result for it AND that test's answers have been released to them."""
    from apps.results.models import QuestionResult
    from apps.test_series.services import answers_released
    data = {"text_en": question.text_en, "text_hi": question.text_hi, "has_figure": question.has_figure,
            "subject": question.subject.name if question.subject_id else None,
            "topic": question.topic.name if question.topic_id else None,
            "options": [{"label": o.label, "text_en": o.text_en, "text_hi": o.text_hi} for o in question.options.all()],
            "correct_option": None, "explanation": "", "answer_released": False}
    qr = (QuestionResult.objects.filter(question=question, result__user=user).select_related("result__test")
          .order_by("-created_at").first())
    if qr and answers_released(qr.result.test, user):
        ans = getattr(question, "answer", None)
        data.update(correct_option=qr.correct_option or None, answer_released=True,
                    explanation=(ans.explanation or ans.short_explanation) if ans else "")
    return data


class SavedQuestionSerializer(serializers.ModelSerializer):
    question = serializers.PrimaryKeyRelatedField(queryset=Question.objects.all())
    detail = serializers.SerializerMethodField()

    class Meta:
        model = SavedQuestion
        fields = ["id", "question", "note", "detail", "created_at"]
        read_only_fields = ["id", "created_at"]

    def get_detail(self, obj) -> dict:
        return notebook_detail(obj.question, self.context["request"].user)

    def validate_question(self, q):
        from apps.results.models import QuestionResult
        from apps.questions.services import questions_visible_to
        user = self.context["request"].user
        if not (questions_visible_to(user).filter(pk=q.pk).exists()
                or QuestionResult.objects.filter(question=q, result__user=user).exists()):
            raise serializers.ValidationError("You can only save questions you have access to.")
        return q


class WrongAnswerSerializer(serializers.ModelSerializer):
    detail = serializers.SerializerMethodField()

    class Meta:
        model = WrongAnswerEntry
        fields = ["id", "question", "detail", "times_wrong", "last_selected_option", "last_wrong_at", "resolved"]
        read_only_fields = ["id", "question", "detail", "times_wrong", "last_selected_option", "last_wrong_at"]

    def get_detail(self, obj) -> dict:
        return notebook_detail(obj.question, self.context["request"].user)
