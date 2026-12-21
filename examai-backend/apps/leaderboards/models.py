from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class LeaderboardExclusion(TimeStampedModel):
    """Staff can remove a user from every leaderboard (cheating, abuse). Their results stay on their own account."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="leaderboard_exclusion")
    reason = models.TextField()
    excluded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
