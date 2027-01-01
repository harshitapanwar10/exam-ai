from rest_framework import serializers

from .models import ReferenceSource


class ReferenceSourceSerializer(serializers.ModelSerializer):
    priority = serializers.IntegerField(read_only=True)
    kind = serializers.CharField(read_only=True)
    status = serializers.CharField(read_only=True)
    kind_label = serializers.SerializerMethodField()
    has_file = serializers.SerializerMethodField()

    class Meta:
        model = ReferenceSource
        fields = ["id", "title", "kind", "kind_label", "priority", "subject", "exam", "url", "original_filename", "has_file", "status", "error", "warnings",
                  "page_count", "pages_done", "chunk_count", "question_count", "is_active", "indexed_at", "created_at"]
        read_only_fields = fields

    def get_kind_label(self, o) -> str:
        return o.get_kind_display()

    def get_has_file(self, o) -> bool:
        return bool(o.storage_path)


class ReferenceCreateSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=300)
    kind = serializers.CharField(max_length=24)               # validated against ReferenceSource.Kind in the view (keeps the OpenAPI enum names unique)
    subject = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    exam = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    url = serializers.URLField(max_length=1000, required=False, allow_blank=True, default="")
    file = serializers.FileField(required=False)

    def validate_kind(self, v):
        if v not in ReferenceSource.PRIORITY:
            raise serializers.ValidationError("Choose one of: " + ", ".join(ReferenceSource.PRIORITY))
        return v

    def validate(self, d):
        if not d.get("file") and not d.get("url"):
            raise serializers.ValidationError("Upload a PDF file or paste a public link.")
        return d


class ReferenceUpdateSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=300, required=False)
    kind = serializers.CharField(max_length=24, required=False)
    subject = serializers.CharField(max_length=120, required=False, allow_blank=True)
    exam = serializers.CharField(max_length=120, required=False, allow_blank=True)
    is_active = serializers.BooleanField(required=False)

    def validate_kind(self, v):
        if v not in ReferenceSource.PRIORITY:
            raise serializers.ValidationError("Unknown source type.")
        return v


class ReferenceSearchQuerySerializer(serializers.Serializer):
    q = serializers.CharField(max_length=300)
