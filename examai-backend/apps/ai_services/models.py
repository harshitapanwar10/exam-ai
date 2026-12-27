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
    mode = models.CharField(max_length=10, blank=True)               # fast | research | multi ("" = the admin's default)
    decision_stats = models.JSONField(default=dict, blank=True)      # providers asked, agreements, disagreements, failures (no secrets)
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


class AIEngineConfig(models.Model):
    """The administrator's choices for the decision engine (one row). API keys are NOT stored here - they stay in the server
    environment. Empty provider fields mean 'use whatever is configured'."""

    class Mode(models.TextChoices):
        FAST = "fast", "Fast answer"
        RESEARCH = "research", "Research answer"
        MULTI = "multi", "Multi-AI verification"

    primary_provider = models.CharField(max_length=20, blank=True)
    backup_provider = models.CharField(max_length=20, blank=True)
    enabled_providers = models.JSONField(default=list, blank=True)           # [] = every provider that has a key
    free_only = models.BooleanField(default=True)                            # admin switch; the FREE_ONLY_MODE env var is a lock on top of it
    default_mode = models.CharField(max_length=10, choices=Mode.choices, default=Mode.RESEARCH)
    max_research_attempts = models.PositiveSmallIntegerField(default=2)      # judge calls per disputed question (1-3)
    daily_request_limits = models.JSONField(default=dict, blank=True)        # {"openai": 200} requests per 24h per provider; {} = none
    price_per_million_tokens = models.JSONField(default=dict, blank=True)    # {"openai": 0.5} USD, entered by the admin for cost estimates
    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj
