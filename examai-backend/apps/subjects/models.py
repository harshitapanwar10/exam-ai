from django.db import models
from django.db.models.functions import Lower

from apps.core.models import TimeStampedModel


class Subject(TimeStampedModel):
    examination = models.ForeignKey("examinations.Examination", on_delete=models.PROTECT, related_name="subjects")
    name = models.CharField(max_length=150)
    name_hi = models.CharField(max_length=150, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(Lower("name"), "examination", name="uniq_subject_per_exam_ci")]

    def __str__(self):
        return f"{self.name} ({self.examination})"


class Topic(TimeStampedModel):
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT, related_name="topics")
    name = models.CharField(max_length=200)
    name_hi = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(Lower("name"), "subject", name="uniq_topic_per_subject_ci")]

    def __str__(self):
        return f"{self.name} / {self.subject.name}"
