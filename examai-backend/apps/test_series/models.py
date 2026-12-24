from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q

from apps.core.models import TimeStampedModel


class TestSeries(TimeStampedModel):
    __test__ = False          # not a pytest class

    class Kind(models.TextChoices):
        FULL_LENGTH = "full_length", "Full length"
        SUBJECT = "subject", "Subject test"
        TOPIC = "topic", "Topic test"
        PREVIOUS_YEAR = "previous_year", "Previous year paper"
        PRACTICE = "practice", "Practice"
        CUSTOM = "custom", "Custom"

    class Visibility(models.TextChoices):
        PRIVATE = "private", "Private (only me)"
        PUBLIC = "public", "Public"

    class Publication(models.TextChoices):
        DRAFT = "draft", "Draft"
        PENDING_APPROVAL = "pending_approval", "Pending approval"
        PUBLISHED = "published", "Published"
        REJECTED = "rejected", "Rejected"
        ARCHIVED = "archived", "Archived"

    class AnswerRelease(models.TextChoices):
        AFTER_SUBMIT = "after_submit", "Right after submitting"
        AFTER_WINDOW = "after_window", "After the test window closes"
        MANUAL = "manual", "When the creator releases them"

    class Retake(models.TextChoices):
        UNLIMITED = "unlimited", "Unlimited attempts"
        LIMITED = "limited", "Limited attempts"
        ONCE = "once", "One attempt only"

    class Language(models.TextChoices):
        EN = "en", "English"
        HI = "hi", "Hindi"
        BOTH = "both", "Bilingual"

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tests")
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    kind = models.CharField(max_length=14, choices=Kind.choices, default=Kind.CUSTOM)
    language = models.CharField(max_length=4, choices=Language.choices, default=Language.BOTH)
    examination = models.ForeignKey("examinations.Examination", null=True, blank=True, on_delete=models.SET_NULL, related_name="tests")
    subject = models.ForeignKey("subjects.Subject", null=True, blank=True, on_delete=models.SET_NULL, related_name="tests")
    topic = models.ForeignKey("subjects.Topic", null=True, blank=True, on_delete=models.SET_NULL, related_name="tests")
    source_paper = models.ForeignKey("question_papers.UploadedPaper", null=True, blank=True, on_delete=models.SET_NULL, related_name="tests")

    duration_minutes = models.PositiveIntegerField(validators=[MinValueValidator(1)], default=60)
    marks_per_question = models.DecimalField(max_digits=6, decimal_places=2, default=Decimal("1"))
    negative_marks_per_question = models.DecimalField(max_digits=8, decimal_places=6, default=Decimal("0"))   # 6 places so 1/3 = 0.333333 is exact enough
    allow_unverified_answers = models.BooleanField(
        default=True, help_text="Grade with AI-suggested answers too. Results then show answers are unverified.")

    visibility = models.CharField(max_length=8, choices=Visibility.choices, default=Visibility.PRIVATE, db_index=True)
    publication_status = models.CharField(max_length=18, choices=Publication.choices, default=Publication.DRAFT, db_index=True)
    moderation_note = models.TextField(blank=True)
    published_at = models.DateTimeField(null=True, blank=True)

    answer_release_policy = models.CharField(max_length=12, choices=AnswerRelease.choices, default=AnswerRelease.AFTER_SUBMIT)
    answers_released_at = models.DateTimeField(null=True, blank=True)
    retake_policy = models.CharField(max_length=10, choices=Retake.choices, default=Retake.UNLIMITED)
    max_attempts = models.PositiveSmallIntegerField(null=True, blank=True)
    available_from = models.DateTimeField(null=True, blank=True)
    available_until = models.DateTimeField(null=True, blank=True)

    question_count = models.PositiveIntegerField(default=0)
    total_marks = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("0"))
    attempt_count = models.PositiveIntegerField(default=0)      # >0 locks questions/marking/duration

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["visibility", "publication_status"]), models.Index(fields=["examination", "subject"])]
        constraints = [
            models.CheckConstraint(condition=Q(negative_marks_per_question__gte=0), name="test_negative_marks_gte_0"),
            models.CheckConstraint(condition=Q(marks_per_question__gt=0), name="test_marks_gt_0"),
        ]

    def __str__(self):
        return self.title

    @property
    def is_locked(self):
        return self.attempt_count > 0


class TestQuestion(TimeStampedModel):
    __test__ = False

    test = models.ForeignKey(TestSeries, on_delete=models.CASCADE, related_name="test_questions")
    question = models.ForeignKey("questions.Question", on_delete=models.PROTECT, related_name="test_usages")
    position = models.PositiveIntegerField()
    marks = models.DecimalField(max_digits=6, decimal_places=2)
    negative_marks = models.DecimalField(max_digits=8, decimal_places=6, default=Decimal("0"))

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["test", "question"], name="uniq_question_per_test"),
            models.UniqueConstraint(fields=["test", "position"], name="uniq_position_per_test", deferrable=models.Deferrable.DEFERRED),
            models.CheckConstraint(condition=Q(marks__gt=0) & Q(negative_marks__gte=0), name="testq_marks_valid"),
        ]


class TestBookmark(TimeStampedModel):
    __test__ = False

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="test_bookmarks")
    test = models.ForeignKey(TestSeries, on_delete=models.CASCADE, related_name="bookmarks")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "test"], name="uniq_test_bookmark")]
