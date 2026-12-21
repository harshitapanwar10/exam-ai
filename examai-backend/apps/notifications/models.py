from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class Notification(TimeStampedModel):
    class Type(models.TextChoices):
        PAPER_PROCESSED = "paper_processed"
        PAPER_FAILED = "paper_failed"
        ANSWERS_READY = "answers_ready"
        TEST_PUBLISHED = "test_published"
        TEST_MODERATED = "test_moderated"
        RESULT_READY = "result_ready"
        REPORT_UPDATE = "report_update"
        ACCOUNT = "account"
        SYSTEM = "system"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    type = models.CharField(max_length=20, choices=Type.choices, default=Type.SYSTEM)
    title = models.CharField(max_length=160)
    message = models.TextField(blank=True)
    data = models.JSONField(default=dict, blank=True)      # ids the client can deep-link to
    is_read = models.BooleanField(default=False, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "is_read", "-created_at"])]
