import logging

from celery import shared_task
from celery.exceptions import SoftTimeLimitExceeded

from apps.core.storage import StorageError

from .models import UploadedPaper
from .pipeline import _fail, run_pipeline

log = logging.getLogger(__name__)


@shared_task(bind=True, name="question_papers.process_paper", autoretry_for=(StorageError,),
             retry_backoff=15, retry_kwargs={"max_retries": 3}, acks_late=True)
def process_paper_task(self, paper_id):
    """Heavy OCR/PDF work runs here, never inside an HTTP request."""
    try:
        run_pipeline(paper_id)
    except SoftTimeLimitExceeded:
        paper = UploadedPaper.objects.filter(pk=paper_id).first()
        if paper:
            _fail(paper, "Processing took too long. Try splitting the paper into smaller files.")
