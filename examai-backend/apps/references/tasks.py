import logging

from celery import shared_task

log = logging.getLogger(__name__)


@shared_task(name="references.index_source", acks_late=True)
def index_source_task(source_id):
    from .indexing import index_source
    from .models import ReferenceSource
    try:
        index_source(source_id)
    except Exception as exc:                                  # a crashed task must not stay 'indexing' forever
        log.exception("reference indexing %s crashed", source_id)
        ReferenceSource.objects.filter(pk=source_id, status__in=["pending", "indexing"]).update(status="failed", error=f"Internal error: {exc.__class__.__name__}")
