from rest_framework import serializers

from apps.examinations.models import Examination
from apps.subjects.models import Subject

from .models import PaperFile, UploadedPaper


class PaperFileSerializer(serializers.ModelSerializer):
    class Meta:
        model = PaperFile
        fields = ["order", "original_filename", "file_format", "size"]


class PaperUploadSerializer(serializers.Serializer):
    files = serializers.ListField(child=serializers.FileField(allow_empty_file=False), allow_empty=False)
    title = serializers.CharField(max_length=200)
    examination = serializers.PrimaryKeyRelatedField(queryset=Examination.objects.filter(status="active"), required=False, allow_null=True)
    subject = serializers.PrimaryKeyRelatedField(queryset=Subject.objects.all(), required=False, allow_null=True)
    exam_year = serializers.IntegerField(min_value=1950, max_value=2100, required=False, allow_null=True)
    is_previous_year = serializers.BooleanField(required=False, default=False)
    allow_duplicate = serializers.BooleanField(required=False, default=False)
    auto_answer_key = serializers.BooleanField(required=False, default=True, help_text="Generate the answer key with AI right after extraction")
    text_encoding = serializers.ChoiceField(choices=["auto", "unicode", "krutidev"], required=False, default="auto",
                                            help_text="auto = detect; unicode = normal Hindi/English; krutidev = legacy Kruti Dev 010 text")

    def validate(self, attrs):
        subject, exam = attrs.get("subject"), attrs.get("examination")
        if subject and exam and subject.examination_id != exam.pk:
            raise serializers.ValidationError({"subject": "Subject does not belong to the selected examination."})
        if subject and not exam:
            attrs["examination"] = subject.examination
        return attrs


class PaperSerializer(serializers.ModelSerializer):
    files = PaperFileSerializer(many=True, read_only=True)
    uploaded_by_name = serializers.CharField(source="uploaded_by.full_name", read_only=True)

    class Meta:
        model = UploadedPaper
        fields = ["id", "title", "original_filename", "file_format", "file_size", "examination", "subject", "exam_year", "auto_answer_key", "text_encoding",
                  "is_previous_year", "status", "publication_status", "rejection_reason", "progress_percent",
                  "current_step", "error_message", "warnings", "page_count", "extraction_method", "questions_found",
                  "questions_flagged", "files", "uploaded_by", "uploaded_by_name", "created_at", "processed_at"]
        read_only_fields = fields


class PaperStatusSerializer(serializers.ModelSerializer):
    class Meta:
        model = UploadedPaper
        fields = ["id", "status", "progress_percent", "current_step", "error_message", "warnings", "page_count",
                  "questions_found", "questions_flagged"]


class PaperUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = UploadedPaper
        fields = ["title", "examination", "subject", "exam_year", "is_previous_year"]

    def validate(self, attrs):
        subject = attrs.get("subject", getattr(self.instance, "subject", None))
        exam = attrs.get("examination", getattr(self.instance, "examination", None))
        if subject and exam and subject.examination_id != exam.pk:
            raise serializers.ValidationError({"subject": "Subject does not belong to the selected examination."})
        return attrs


class ReprocessSerializer(serializers.Serializer):
    force = serializers.BooleanField(required=False, default=False)


class ConfirmSerializer(serializers.Serializer):
    acknowledge_issues = serializers.BooleanField(required=False, default=False)


class PaperReferenceSerializer(serializers.Serializer):
    source_title = serializers.CharField(max_length=300, required=False, allow_blank=True)
    source_url = serializers.URLField(max_length=1000, required=False, allow_blank=True)
    source_type = serializers.ChoiceField(choices=[], required=False)

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        from apps.questions.models import AnswerReference
        self.fields["source_type"].choices = AnswerReference.SourceType.choices


class AnswerKeySerializer(serializers.Serializer):
    answers = serializers.DictField(child=serializers.RegexField(r"^[A-Ea-e]$"), required=False)
    text = serializers.CharField(required=False, allow_blank=True, help_text='e.g. "1-A 2-C 3-B"')
    reference = PaperReferenceSerializer(required=False)

    def validate(self, attrs):
        if not attrs.get("answers") and not attrs.get("text", "").strip():
            raise serializers.ValidationError("Provide 'answers' or 'text'.")
        return attrs


class ManualAnswersSerializer(serializers.Serializer):
    answers = serializers.DictField(child=serializers.CharField(allow_null=True, max_length=1, allow_blank=False), allow_empty=False,
                                    help_text="{question id: option letter, or null to clear a manual entry}")

    def validate_answers(self, value):
        if len(value) > 500:
            raise serializers.ValidationError("Too many answers in one request (max 500).")
        return value
