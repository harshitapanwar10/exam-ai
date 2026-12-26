from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import TimeStampedModel


class AIProcessingLog(TimeStampedModel):
    """One row per call to an AI provider (audit, cost control, quota)."""

    class Status(models.TextChoices):
        SUCCESS = "success"
        FAILED = "failed"
        INVALID = "invalid_response"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="ai_logs")
    feature = models.CharField(max_length=40, db_index=True)
    provider = models.CharField(max_length=20)
    model = models.CharField(max_length=80, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices)
    paper = models.ForeignKey("question_papers.UploadedPaper", null=True, blank=True, on_delete=models.SET_NULL, related_name="ai_logs")
    job = models.ForeignKey("ai_services.AIJob", null=True, blank=True, on_delete=models.SET_NULL, related_name="logs")
    prompt_chars = models.PositiveIntegerField(default=0)
    response_chars = models.PositiveIntegerField(default=0)
    source_count = models.PositiveSmallIntegerField(default=0)
    latency_ms = models.PositiveIntegerField(default=0)
    error = models.TextField(blank=True)
    counts_toward_quota = models.BooleanField(default=False)     # user-initiated assistant requests only

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "counts_toward_quota", "created_at"])]


class AIJob(TimeStampedModel):
    """A whole-paper answer-generation run (Celery)."""

    class Status(models.TextChoices):
        QUEUED = "queued"
        RUNNING = "running"
        COMPLETED = "completed"
        FAILED = "failed"
        CANCELLED = "cancelled"

    paper = models.ForeignKey("question_papers.UploadedPaper", on_delete=models.CASCADE, related_name="ai_jobs")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="ai_jobs")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED, db_index=True)
    force = models.BooleanField(default=False)
    question_ids = models.JSONField(default=list, blank=True)       # [] = whole paper; otherwise only these questions
    only_missing = models.BooleanField(default=False)                # retry: only questions with no usable answer
    only_uncertain = models.BooleanField(default=False)              # regenerate: only unverified / needs-manual / conflicting / unreadable
    total = models.PositiveIntegerField(default=0)
    processed = models.PositiveIntegerField(default=0)
    source_supported = models.PositiveIntegerField(default=0)
    ai_suggested = models.PositiveIntegerField(default=0)
    needs_manual = models.PositiveIntegerField(default=0)
    skipped = models.PositiveIntegerField(default=0)
    failed_batches = models.PositiveIntegerField(default=0)
    provider = models.CharField(max_length=20, blank=True)
    model = models.CharField(max_length=80, blank=True)
    search_stats = models.JSONField(default=dict, blank=True)      # what the online search did (no secrets): see search.Retriever.summary
    error = models.TextField(blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(
            fields=["paper"], condition=Q(status__in=["queued", "running"]), name="one_active_ai_job_per_paper")]
