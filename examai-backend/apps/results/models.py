from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class TestResult(TimeStampedModel):
    __test__ = False

    attempt = models.OneToOneField("test_attempts.TestAttempt", on_delete=models.CASCADE, related_name="result")
    test = models.ForeignKey("test_series.TestSeries", on_delete=models.PROTECT, related_name="results")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="results")
    score = models.DecimalField(max_digits=8, decimal_places=2)
    total_marks = models.DecimalField(max_digits=8, decimal_places=2)          # whole test
    max_score = models.DecimalField(max_digits=8, decimal_places=2)            # marks of the questions that could be scored
    percentage = models.DecimalField(max_digits=5, decimal_places=2)           # score / max_score, clamped to 0..100
    correct_count = models.PositiveIntegerField(default=0)
    incorrect_count = models.PositiveIntegerField(default=0)
    unanswered_count = models.PositiveIntegerField(default=0)
    void_count = models.PositiveIntegerField(default=0)                        # no usable answer: nobody gains/loses
    unverified_count = models.PositiveIntegerField(default=0)                  # scored against AI-suggested (unverified) keys
    accuracy = models.DecimalField(max_digits=5, decimal_places=2, null=True)  # correct / attempted
    time_taken_seconds = models.PositiveIntegerField(default=0)
    version = models.PositiveSmallIntegerField(default=1)
    rescored_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "-created_at"]), models.Index(fields=["test", "-score"])]


class QuestionResult(TimeStampedModel):
    class Outcome(models.TextChoices):
        CORRECT = "correct"
        INCORRECT = "incorrect"
        UNANSWERED = "unanswered"
        VOID = "void"

    result = models.ForeignKey(TestResult, on_delete=models.CASCADE, related_name="question_results")
    test_question = models.ForeignKey("test_series.TestQuestion", on_delete=models.PROTECT, related_name="+")
    question = models.ForeignKey("questions.Question", on_delete=models.PROTECT, related_name="+")
    position = models.PositiveIntegerField()
    subject = models.ForeignKey("subjects.Subject", null=True, on_delete=models.SET_NULL, related_name="+")
    topic = models.ForeignKey("subjects.Topic", null=True, on_delete=models.SET_NULL, related_name="+")
    selected_option = models.CharField(max_length=1, blank=True, default="")
    correct_option = models.CharField(max_length=1, blank=True, default="")    # snapshot at scoring time
    outcome = models.CharField(max_length=10, choices=Outcome.choices)
    marks = models.DecimalField(max_digits=6, decimal_places=2)
    negative_marks = models.DecimalField(max_digits=8, decimal_places=6)
    marks_awarded = models.DecimalField(max_digits=10, decimal_places=6)
    answer_basis = models.CharField(max_length=10, default="none")             # verified | unverified | none
    marked_for_review = models.BooleanField(default=False)
    time_spent_seconds = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["position"]
        constraints = [models.UniqueConstraint(fields=["result", "test_question"], name="uniq_qresult")]
        indexes = [models.Index(fields=["subject", "topic"])]
