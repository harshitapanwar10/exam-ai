from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import TimeStampedModel

OPTION_LABELS = ["A", "B", "C", "D", "E"]


class Question(TimeStampedModel):
    class Origin(models.TextChoices):
        PAPER = "paper", "Extracted from paper"
        AI_GENERATED = "ai_generated", "AI generated"
        MANUAL = "manual", "Entered manually"

    class Difficulty(models.TextChoices):
        EASY = "easy", "Easy"
        MEDIUM = "medium", "Medium"
        HARD = "hard", "Hard"
        UNKNOWN = "unknown", "Unknown"

    class QuestionType(models.TextChoices):
        MCQ = "mcq", "Multiple choice"
        ASSERTION_REASON = "assertion_reason", "Assertion / reason"
        MATCH_FOLLOWING = "match_following", "Match the following"
        STATEMENT_BASED = "statement_based", "Statement based"

    class Verification(models.TextChoices):      # is the *extracted text* correct?
        UNVERIFIED = "unverified", "Unverified"
        FLAGGED = "flagged", "Flagged for review"
        VERIFIED = "verified", "Verified by a person"

    paper = models.ForeignKey("question_papers.UploadedPaper", null=True, blank=True, on_delete=models.CASCADE,
                              related_name="questions")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="created_questions")
    origin = models.CharField(max_length=15, choices=Origin.choices, default=Origin.PAPER)
    question_number = models.PositiveIntegerField(null=True, blank=True)
    raw_text = models.TextField(blank=True, help_text="Verbatim text as extracted (audit trail)")
    text_en = models.TextField(blank=True)
    text_hi = models.TextField(blank=True)
    examination = models.ForeignKey("examinations.Examination", null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="questions")
    subject = models.ForeignKey("subjects.Subject", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="questions")
    topic = models.ForeignKey("subjects.Topic", null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="questions")
    difficulty = models.CharField(max_length=10, choices=Difficulty.choices, default=Difficulty.UNKNOWN)
    question_type = models.CharField(max_length=20, choices=QuestionType.choices, default=QuestionType.MCQ)
    image_path = models.CharField(max_length=400, blank=True, help_text="Storage path of the page image (figure/table)")
    has_figure = models.BooleanField(default=False)
    source_page = models.PositiveIntegerField(null=True, blank=True)
    flags = models.JSONField(default=list, blank=True)
    is_duplicate = models.BooleanField(default=False)
    duplicate_of = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="duplicates")
    is_incomplete = models.BooleanField(default=False)
    verification_status = models.CharField(max_length=12, choices=Verification.choices, default=Verification.UNVERIFIED,
                                           db_index=True)
    extraction_confidence = models.FloatField(null=True, blank=True)

    class Meta:
        ordering = ["paper_id", "question_number", "created_at"]
        constraints = [models.UniqueConstraint(
            fields=["paper", "question_number"], name="uniq_question_number_per_paper",
            condition=Q(paper__isnull=False) & Q(question_number__isnull=False))]
        indexes = [models.Index(fields=["paper", "question_number"]), models.Index(fields=["subject", "topic"])]

    def __str__(self):
        return f"Q{self.question_number or '-'} ({self.pk})"


class QuestionOption(TimeStampedModel):
    class Label(models.TextChoices):
        A = "A"; B = "B"; C = "C"; D = "D"; E = "E"

    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="options")
    label = models.CharField(max_length=1, choices=Label.choices)
    text_en = models.TextField(blank=True)
    text_hi = models.TextField(blank=True)
    image_path = models.CharField(max_length=400, blank=True)

    class Meta:
        ordering = ["label"]
        constraints = [models.UniqueConstraint(fields=["question", "label"], name="uniq_option_label_per_question")]


class CorrectAnswer(TimeStampedModel):
    """One answer per question. Verification statuses follow the platform rules:
    only a person with an official source can reach OFFICIALLY_VERIFIED."""

    class Status(models.TextChoices):
        AI_SUGGESTED = "ai_suggested", "AI Suggested"
        SOURCE_SUPPORTED = "source_supported", "Source Supported"
        OFFICIALLY_VERIFIED = "officially_verified", "Officially Verified"
        NEEDS_MANUAL = "needs_manual_verification", "Needs Manual Verification"
        DISPUTED = "disputed", "Disputed"
        CORRECTED = "corrected", "Corrected"
        CONFLICTING = "conflicting_sources", "Conflicting sources"      # sources point to a different option than the AI chose
        UNREADABLE = "unreadable_question", "Unreadable question"        # question/options could not be read, so nothing was guessed
        CALCULATED = "calculated", "Verified by calculation"             # EXAMAI computed it itself with safe code from the question text
        GENERATION_FAILED = "generation_failed", "Generation failed"      # the AI call for this question failed; retry later
        AI_AGREEMENT = "ai_agreement", "AI agreement"                    # several AIs chose the same option, no source page confirms it (NOT verified)
        AI_DISAGREEMENT = "ai_disagreement", "AI disagreement"           # the AIs chose different options and the research could not settle it

    class Source(models.TextChoices):
        AI = "ai", "AI generated"
        OFFICIAL_KEY = "official_key", "Official answer key"
        UPLOADER_KEY = "uploader_key", "Key supplied by uploader"
        MANUAL = "manual", "Manual entry"

    question = models.OneToOneField(Question, on_delete=models.CASCADE, related_name="answer")
    correct_option = models.CharField(max_length=1, choices=QuestionOption.Label.choices, null=True, blank=True)
    explanation = models.TextField(blank=True)
    short_explanation = models.TextField(blank=True)
    answer_source = models.CharField(max_length=14, choices=Source.choices, default=Source.AI)
    # The model's SELF-REPORTED certainty (0..1). It is NOT a measure of factual correctness.
    ai_confidence_score = models.FloatField(null=True, blank=True)
    verification_status = models.CharField(max_length=26, choices=Status.choices, default=Status.NEEDS_MANUAL, db_index=True)
    generated_by = models.CharField(max_length=100, blank=True)
    decision = models.JSONField(default=dict, blank=True)    # decision-engine record: mode, per-provider votes, research notes, other options
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="verified_answers")
    verified_at = models.DateTimeField(null=True, blank=True)

    TRUSTED = (Status.SOURCE_SUPPORTED, Status.OFFICIALLY_VERIFIED, Status.CORRECTED, Status.CALCULATED)

    @property
    def is_trusted(self):
        return self.correct_option is not None and self.verification_status in self.TRUSTED


class AnswerReference(TimeStampedModel):
    class SourceType(models.TextChoices):
        OFFICIAL_RPSC = "official_rpsc", "RPSC"
        OFFICIAL_RSSB = "official_rssb", "RSSB/RSMSSB"
        OFFICIAL_GOVT = "official_govt", "Government publication"
        NCERT = "ncert", "NCERT"
        RAJASTHAN_EDU = "rajasthan_edu", "Rajasthan govt educational resource"
        ACADEMIC = "academic", "Academic reference"
        UPLOADER = "uploader_provided", "Provided by uploader"
        OFFICIAL_KEY = "official_key", "Official answer key (library)"
        LIBRARY_PYQ = "library_pyq", "Previous-year paper (library)"
        LIBRARY_BOOK = "library_book", "Reference book (library)"
        OTHER = "other", "Other web source"

    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="references")
    source_title = models.CharField(max_length=300)
    source_url = models.URLField(max_length=1000, blank=True)
    source_domain = models.CharField(max_length=200, blank=True)
    source_type = models.CharField(max_length=20, choices=SourceType.choices, default=SourceType.OTHER)
    supporting_text = models.TextField(blank=True)       # the sentence of the page that mentions the answer (shown to the student)
    is_official = models.BooleanField(default=False)
    document_title = models.CharField(max_length=300, blank=True)    # reference library: the book/document name (from the admin's upload)
    chapter = models.CharField(max_length=200, blank=True)
    page_number = models.PositiveIntegerField(null=True, blank=True)
    priority = models.PositiveSmallIntegerField(null=True, blank=True)   # 1 official key ... 5 trusted web (library sources only)
    verification_date = models.DateTimeField(null=True, blank=True)
    added_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")


class AnswerHistory(models.Model):
    """Append-only record of every answer change."""

    class ChangeType(models.TextChoices):
        AI_GENERATED = "ai_generated"
        OFFICIAL_KEY = "official_key"
        UPLOADER_KEY = "uploader_key"
        MANUAL_CORRECTION = "manual_correction"
        VERIFIED = "verified"
        DISPUTED = "disputed"
        REGENERATED = "regenerated"

    id = models.BigAutoField(primary_key=True)
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="answer_history")
    old_option = models.CharField(max_length=1, null=True, blank=True)
    new_option = models.CharField(max_length=1, null=True, blank=True)
    old_status = models.CharField(max_length=26, blank=True)
    new_status = models.CharField(max_length=26)
    change_type = models.CharField(max_length=20, choices=ChangeType.choices)
    reason = models.TextField(blank=True)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class SavedQuestion(TimeStampedModel):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="saved_questions")
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="saved_by")
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "question"], name="uniq_saved_question")]
        ordering = ["-created_at"]


class WrongAnswerEntry(TimeStampedModel):
    """The student's wrong-answer notebook, filled automatically after each submission."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="wrong_answers")
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="wrong_entries")
    times_wrong = models.PositiveIntegerField(default=1)
    last_selected_option = models.CharField(max_length=1, blank=True)
    last_wrong_at = models.DateTimeField()
    resolved = models.BooleanField(default=False)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "question"], name="uniq_wrong_entry")]
        ordering = ["-last_wrong_at"]
