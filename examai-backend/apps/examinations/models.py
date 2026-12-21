from django.db import models
from django.db.models.functions import Lower
from django.utils.text import slugify

from apps.core.models import TimeStampedModel


class Examination(TimeStampedModel):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"

    name = models.CharField(max_length=150)
    slug = models.SlugField(max_length=160, unique=True, blank=True)
    authority = models.CharField(max_length=200, blank=True, help_text="Conducting body, e.g. RPSC, RSSB")
    description = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE, db_index=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(Lower("name"), name="uniq_examination_name_ci")]

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name) or "exam"
            slug, n = base, 2
            while Examination.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug, n = f"{base}-{n}", n + 1
            self.slug = slug
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name
