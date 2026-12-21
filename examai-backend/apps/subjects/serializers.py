from rest_framework import serializers

from .models import Subject, Topic


class SubjectSerializer(serializers.ModelSerializer):
    examination_name = serializers.CharField(source="examination.name", read_only=True)

    class Meta:
        model = Subject
        fields = ["id", "name", "name_hi", "examination", "examination_name", "created_at"]
        read_only_fields = ["id", "created_at"]

    def validate(self, attrs):
        name = attrs.get("name", getattr(self.instance, "name", None))
        exam = attrs.get("examination", getattr(self.instance, "examination", None))
        qs = Subject.objects.filter(name__iexact=(name or "").strip(), examination=exam)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError({"name": "This subject already exists for the examination."})
        return attrs


class TopicSerializer(serializers.ModelSerializer):
    subject_name = serializers.CharField(source="subject.name", read_only=True)

    class Meta:
        model = Topic
        fields = ["id", "name", "name_hi", "subject", "subject_name", "created_at"]
        read_only_fields = ["id", "created_at"]

    def validate(self, attrs):
        name = attrs.get("name", getattr(self.instance, "name", None))
        subject = attrs.get("subject", getattr(self.instance, "subject", None))
        qs = Topic.objects.filter(name__iexact=(name or "").strip(), subject=subject)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError({"name": "This topic already exists for the subject."})
        return attrs
