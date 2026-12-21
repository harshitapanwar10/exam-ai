import logging

from celery import shared_task

from .engine import run_job

log = logging.getLogger(__name__)


@shared_task(name="ai_services.generate_answers", acks_late=True)
def generate_answers_task(job_id):
    """Whole-paper answer generation. Runs in a worker, never in an HTTP request."""
    from .models import AIJob
    try:
        run_job(job_id)
    except Exception as exc:                                 # a crashed job must not stay 'running' forever
        log.exception("AI job %s crashed", job_id)
        AIJob.objects.filter(pk=job_id, status__in=["queued", "running"]).update(status="failed", error=f"Internal error: {exc.__class__.__name__}")
