import logging

from django.utils import timezone

from .models import Notification

log = logging.getLogger(__name__)


def notify(user, type, title, message="", data=None):
    """Create a notification. Never raises: a failed notification must not break the business action."""
    try:
        return Notification.objects.create(user=user, type=type, title=title[:160], message=message, data=data or {})
    except Exception:
        log.exception("could not create notification")
        return None


def mark_read(user, ids=None):
    qs = Notification.objects.filter(user=user, is_read=False)
    if ids is not None:
        qs = qs.filter(pk__in=ids)
    return qs.update(is_read=True, read_at=timezone.now())


def unread_count(user):
    return Notification.objects.filter(user=user, is_read=False).count()
