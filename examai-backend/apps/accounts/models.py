import uuid

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models.functions import Lower

from apps.core.models import TimeStampedModel


class User(AbstractUser):
    class Role(models.TextChoices):
        STUDENT = "student", "Student"
        MODERATOR = "moderator", "Moderator"
        ADMINISTRATOR = "administrator", "Administrator"
        SUPERUSER = "superuser", "Superuser"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"
        DEACTIVATED = "deactivated", "Deactivated"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    full_name = models.CharField(max_length=150)
    email = models.EmailField(unique=True, null=True, blank=True)   # optional: the mobile number is the primary contact
    phone = models.CharField(max_length=16, unique=True, null=True, blank=True, help_text="E.164, e.g. +919876543210")
    phone_verified = models.BooleanField(default=False)
    role = models.CharField(max_length=15, choices=Role.choices, default=Role.STUDENT, db_index=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ACTIVE, db_index=True)
    email_verified = models.BooleanField(default=False)
    # Only meaningful for moderators: the exact permission codes they hold (see core.permissions).
    moderator_permissions = models.JSONField(default=list, blank=True)

    REQUIRED_FIELDS = ["email", "full_name"]

    class Meta:
        constraints = [models.UniqueConstraint(Lower("email"), condition=models.Q(email__isnull=False), name="uniq_user_email_ci")]
        ordering = ["-date_joined"]

    @property
    def created_at(self):
        return self.date_joined

    def save(self, *args, **kwargs):
        self.email = (self.email or "").strip().lower() or None
        if self.role == self.Role.SUPERUSER:
            self.is_staff = self.is_superuser = True      # Django admin access
        elif self.role == self.Role.ADMINISTRATOR:
            self.is_staff, self.is_superuser = True, False
        elif self.role == self.Role.MODERATOR:
            self.is_staff, self.is_superuser = True, False
        else:
            self.is_staff = self.is_superuser = False
        super().save(*args, **kwargs)

    def __str__(self):
        return self.email or self.phone or self.username


class StudentProfile(TimeStampedModel):
    class Language(models.TextChoices):
        ENGLISH = "en", "English"
        HINDI = "hi", "Hindi"

    class Preparation(models.TextChoices):
        BEGINNER = "beginner", "Beginner"
        INTERMEDIATE = "intermediate", "Intermediate"
        ADVANCED = "advanced", "Advanced"
        EXAM_READY = "exam_ready", "Exam ready"

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="profile")
    bio = models.CharField(max_length=300, blank=True)
    avatar_path = models.CharField(max_length=300, blank=True)
    preferred_language = models.CharField(max_length=2, choices=Language.choices, default=Language.ENGLISH)
    target_examinations = models.ManyToManyField("examinations.Examination", blank=True, related_name="aspirants")
    preparation_status = models.CharField(max_length=15, choices=Preparation.choices, default=Preparation.BEGINNER)
    # privacy: leaderboard visibility
    show_on_leaderboard = models.BooleanField(default=True)
    display_name = models.CharField(max_length=60, blank=True, help_text="Public name on leaderboards (defaults to full name)")

    def __str__(self):
        return f"Profile<{self.user_id}>"


class OTPVerification(TimeStampedModel):
    """One issued one-time code. Only a keyed hash of the code is stored (never the code itself)."""

    class Purpose(models.TextChoices):
        REGISTER = "register", "Registration"
        PASSWORD_RESET = "password_reset", "Password reset"
        PHONE_CHANGE = "phone_change", "Phone change"

    phone = models.CharField(max_length=16, db_index=True)
    purpose = models.CharField(max_length=15, choices=Purpose.choices)
    code_hash = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    failed_attempts = models.PositiveSmallIntegerField(default=0)
    verified_at = models.DateTimeField(null=True, blank=True)
    consumed_at = models.DateTimeField(null=True, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.CASCADE, related_name="otps")

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["phone", "purpose", "-created_at"])]


class UserSession(TimeStampedModel):
    """A logged-in device. The refresh-token chain carries this id in its `sid` claim."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="sessions")
    current_jti = models.CharField(max_length=64, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    last_used_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-last_used_at"]


class LoginEvent(TimeStampedModel):
    """Login history, including failures (for admin review and abuse spotting)."""

    user = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name="login_events")
    identifier = models.CharField(max_length=150)
    success = models.BooleanField(db_index=True)
    reason = models.CharField(max_length=40, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at"]
