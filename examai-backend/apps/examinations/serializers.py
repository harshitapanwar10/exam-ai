from rest_framework import serializers

from .models import Examination


class ExaminationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Examination
        fields = ["id", "name", "slug", "authority", "description", "status", "created_at"]
        read_only_fields = ["id", "slug", "created_at"]

    def validate_name(self, value):
        value = value.strip()
        qs = Examination.objects.filter(name__iexact=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("An examination with this name already exists.")
        return value
