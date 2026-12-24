from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class UploadedPaper(TimeStampedModel):
    class Status(models.TextChoices):
        UPLOADED = "uploaded", "Uploaded"
        QUEUED = "queued", "Queued"
        PROCESSING = "processing", "Processing"
        EXTRACTED = "extracted", "Extracted"
        AWAITING_VERIFICATION = "awaiting_verification", "Awaiting Verification"
        APPROVED = "approved", "Approved"
        PUBLISHED = "published", "Published"
        FAILED = "failed", "Failed"

    class Publication(models.TextChoices):
        PRIVATE = "private", "Private"
        PENDING_APPROVAL = "pending_approval", "Pending approval"
        PUBLISHED = "published", "Published"
        REJECTED = "rejected", "Rejected"

    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="papers")
    title = models.CharField(max_length=200)
    original_filename = models.CharField(max_length=255)
    storage_location = models.CharField(max_length=400, help_text="Storage folder holding the original file(s)")
    file_format = models.CharField(max_length=5)                 # pdf | jpg | jpeg | png
    file_size = models.BigIntegerField(help_text="Total bytes of all uploaded files")
    content_hash = models.CharField(max_length=64, db_index=True)
    examination = models.ForeignKey("examinations.Examination", null=True, blank=True, on_delete=models.SET_NULL, related_name="papers")
    subject = models.ForeignKey("subjects.Subject", null=True, blank=True, on_delete=models.SET_NULL, related_name="papers")
    exam_year = models.PositiveSmallIntegerField(null=True, blank=True)
    is_previous_year = models.BooleanField(default=False)
    status = models.CharField(max_length=22, choices=Status.choices, default=Status.UPLOADED, db_index=True)
    publication_status = models.CharField(max_length=18, choices=Publication.choices, default=Publication.PRIVATE, db_index=True)
    rejection_reason = models.CharField(max_length=300, blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    # processing telemetry exposed through the API
    progress_percent = models.PositiveSmallIntegerField(default=0)
    current_step = models.CharField(max_length=80, blank=True)
    error_message = models.CharField(max_length=500, blank=True)
    warnings = models.JSONField(default=list, blank=True)
    page_count = models.PositiveIntegerField(default=0)
    extraction_method = models.CharField(max_length=10, blank=True)       # text | ocr | mixed
    extracted_pages = models.JSONField(default=list, blank=True)           # [{page,text,method,confidence,image_path}]
    questions_found = models.PositiveIntegerField(default=0)
    questions_flagged = models.PositiveIntegerField(default=0)
    task_id = models.CharField(max_length=64, blank=True)
    auto_answer_key = models.BooleanField(default=False, help_text="Start AI answer generation right after extraction")
    text_encoding = models.CharField(max_length=10, default="auto", help_text="auto | unicode | krutidev - how Hindi text in the PDF is encoded")
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["uploaded_by", "-created_at"]),
                   models.Index(fields=["examination", "exam_year"])]

    def __str__(self):
        return self.title


class PaperFile(TimeStampedModel):
    paper = models.ForeignKey(UploadedPaper, on_delete=models.CASCADE, related_name="files")
    order = models.PositiveSmallIntegerField(default=0)
    original_filename = models.CharField(max_length=255)
    storage_path = models.CharField(max_length=500)
    content_type = models.CharField(max_length=60)
    file_format = models.CharField(max_length=5)
    size = models.BigIntegerField()
    sha256 = models.CharField(max_length=64)

    class Meta:
        ordering = ["order"]
        constraints = [models.UniqueConstraint(fields=["paper", "order"], name="uniq_file_order_per_paper")]
