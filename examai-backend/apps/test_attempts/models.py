from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import TimeStampedModel


class TestAttempt(TimeStampedModel):
    __test__ = False

    class Status(models.TextChoices):
        IN_PROGRESS = "in_progress", "In progress"
        SUBMITTED = "submitted", "Submitted"
        AUTO_SUBMITTED = "auto_submitted", "Auto-submitted (time over)"

    test = models.ForeignKey("test_series.TestSeries", on_delete=models.PROTECT, related_name="attempts")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="attempts")
    attempt_number = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=14, choices=Status.choices, default=Status.IN_PROGRESS, db_index=True)
    started_at = models.DateTimeField()
    deadline_at = models.DateTimeField(db_index=True)          # decided by the SERVER at start; the client only displays it
    submitted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-started_at"]
        constraints = [
            models.UniqueConstraint(fields=["test", "user"], condition=Q(status="in_progress"), name="one_active_attempt_per_user_test"),
            models.UniqueConstraint(fields=["test", "user", "attempt_number"], name="uniq_attempt_number"),
        ]
        indexes = [models.Index(fields=["user", "-started_at"]), models.Index(fields=["status", "deadline_at"])]

    @property
    def is_finished(self):
        return self.status != self.Status.IN_PROGRESS


class StudentResponse(TimeStampedModel):
    attempt = models.ForeignKey(TestAttempt, on_delete=models.CASCADE, related_name="responses")
    test_question = models.ForeignKey("test_series.TestQuestion", on_delete=models.PROTECT, related_name="responses")
    selected_option = models.CharField(max_length=1, blank=True, default="")
    marked_for_review = models.BooleanField(default=False)
    visited = models.BooleanField(default=True)
    time_spent_seconds = models.PositiveIntegerField(default=0)
    answered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["attempt", "test_question"], name="uniq_response_per_question")]
