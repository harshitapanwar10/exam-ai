from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from apps.core.exceptions import QuotaExceeded
from apps.core.permissions import is_staff_role

from .models import AIJob, AIProcessingLog


def daily_limit(user) -> int:
    return settings.AI_DAILY_LIMITS.get(user.role, settings.AI_DAILY_LIMITS["student"])


def used_today(user) -> int:
    since = timezone.now() - timedelta(hours=24)
    return AIProcessingLog.objects.filter(user=user, counts_toward_quota=True, created_at__gte=since).count()


def check_assistant_quota(user):
    if used_today(user) >= daily_limit(user):
        raise QuotaExceeded(f"Daily AI limit of {daily_limit(user)} requests reached. Try again later.", "ai_quota_exceeded")


def check_paper_job_quota(user):
    if is_staff_role(user):
        return
    since = timezone.now() - timedelta(hours=24)
    n = AIJob.objects.filter(requested_by=user, created_at__gte=since).count()
    if n >= settings.AI_PAPER_ANSWER_LIMIT_PER_DAY:
        raise QuotaExceeded(f"You can run answer generation {settings.AI_PAPER_ANSWER_LIMIT_PER_DAY} times per day.",
                            "ai_paper_quota_exceeded")


def usage(user) -> dict:
    return {"limit": daily_limit(user), "used": used_today(user), "remaining": max(0, daily_limit(user) - used_today(user)),
            "paper_jobs_limit": settings.AI_PAPER_ANSWER_LIMIT_PER_DAY, "window_hours": 24}
