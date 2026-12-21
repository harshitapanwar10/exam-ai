from celery import shared_task


@shared_task(name="test_attempts.auto_submit_expired")
def auto_submit_expired_task():
    """Beat task: submits attempts whose time ran out while the student was offline/closed the app."""
    from .services import auto_submit_expired
    return auto_submit_expired()
