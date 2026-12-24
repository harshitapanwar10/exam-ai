"""Upload, enqueue, review and lifecycle operations for question papers."""
import hashlib
import logging
import threading
import uuid

from django.conf import settings
from django.db import transaction
from django.db.models import ProtectedError
from django.utils import timezone

from apps.core.exceptions import Conflict, DomainError, Forbidden
from apps.core.permissions import REVIEW_PAPERS, has_perm
from apps.core.storage import get_storage

from .models import PaperFile, UploadedPaper
from .validators import ALLOWED_EXT, safe_filename, validate_upload_set

log = logging.getLogger(__name__)
S = UploadedPaper.Status


def can_access_paper(user, paper) -> bool:
    return paper.uploaded_by_id == user.pk or has_perm(user, REVIEW_PAPERS)


def papers_visible_to(user):
    qs = UploadedPaper.objects.select_related("examination", "subject").prefetch_related("files")
    return qs if has_perm(user, REVIEW_PAPERS) else qs.filter(uploaded_by=user)


def _close_thread_connections():
    from django.db import connections
    connections.close_all()


def _run_here(paper_id):
    """Process the paper in this process (no worker). The pipeline records its own failures on the paper."""
    from .tasks import process_paper_task
    try:
        process_paper_task.apply(args=[str(paper_id)])
    except Exception:
        log.exception("could not process paper %s", paper_id)
        UploadedPaper.objects.filter(pk=paper_id).update(
            status=S.FAILED, error_message="Processing could not start. Use 'reprocess' to retry.")


def _run_here_maybe_in_background(paper_id):
    """OCR of a scanned paper can take minutes - longer than a web request may last. With PROCESS_IN_BACKGROUND_THREAD the
    upload returns at once and a thread in this same server finishes the work while the page shows live progress."""
    if not settings.PROCESS_IN_BACKGROUND_THREAD:
        return _run_here(paper_id)

    def job():
        try:
            _run_here(paper_id)
        finally:
            _close_thread_connections()
    threading.Thread(target=job, name=f"process-paper-{paper_id}", daemon=True).start()


def enqueue_processing(paper_id):
    """Hand the paper to the Celery worker. If no queue is wanted/reachable (Render Free: no Redis, no worker), process it in
    this server instead, so a paper is never stuck or lost."""
    from .tasks import process_paper_task
    UploadedPaper.objects.filter(pk=paper_id).update(status=S.QUEUED, current_step="Queued", progress_percent=1, error_message="")
    if settings.CELERY_TASK_ALWAYS_EAGER:
        return _run_here_maybe_in_background(paper_id)
    try:
        res = process_paper_task.delay(str(paper_id))
        UploadedPaper.objects.filter(pk=paper_id).update(task_id=getattr(res, "id", "") or "")
        return
    except Exception:
        log.exception("processing queue unreachable for paper %s - processing it in this server instead", paper_id)
    _run_here_maybe_in_background(paper_id)


def create_paper(*, user, files: list, title, examination=None, subject=None, exam_year=None, is_previous_year=False,
                 allow_duplicate=False, auto_answer_key=False, text_encoding="auto") -> UploadedPaper:
    blobs = []
    for f in files:
        data = f.read()
        blobs.append((f.name or "paper", data))
    kinds = validate_upload_set(blobs)

    digest = hashlib.sha256()
    hashes = []
    for _, data in blobs:
        h = hashlib.sha256(data).hexdigest()
        hashes.append(h)
        digest.update(h.encode())
    content_hash = digest.hexdigest()
    existing = UploadedPaper.objects.filter(uploaded_by=user, content_hash=content_hash).exclude(status=S.FAILED).first()
    if existing and not allow_duplicate:
        raise Conflict("You already uploaded this file.", "duplicate_upload", {"paper_id": str(existing.pk)})

    storage = get_storage()
    paper_id = uuid.uuid4()
    folder = f"papers/{user.pk}/{paper_id}"
    uploaded_paths = []
    try:
        with transaction.atomic():
            paper = UploadedPaper.objects.create(
                id=paper_id, uploaded_by=user, title=title.strip(), original_filename=safe_filename(blobs[0][0]),
                storage_location=folder, file_format=kinds[0], file_size=sum(len(d) for _, d in blobs),
                content_hash=content_hash, examination=examination, subject=subject, exam_year=exam_year,
                is_previous_year=is_previous_year, auto_answer_key=auto_answer_key, text_encoding=text_encoding, status=S.UPLOADED, page_count=len(blobs) if kinds[0] != "pdf" else 0)
            for i, ((name, data), kind, h) in enumerate(zip(blobs, kinds, hashes)):
                path = f"{folder}/{i:03d}-{safe_filename(name)}"
                content_type = ALLOWED_EXT["jpg" if kind == "jpg" else kind]
                storage.upload(path, data, content_type)            # original document kept in Supabase Storage
                uploaded_paths.append(path)
                PaperFile.objects.create(paper=paper, order=i, original_filename=safe_filename(name), storage_path=path,
                                         content_type=content_type, file_format=kind, size=len(data), sha256=h)
            transaction.on_commit(lambda: enqueue_processing(paper.pk), robust=True)
    except Exception:
        for p in uploaded_paths:                                    # no orphaned files if the DB write failed
            try: storage.delete(p)
            except Exception: log.warning("could not clean up %s", p)
        raise
    return paper


def reprocess(paper, user, force=False):
    if not can_access_paper(user, paper):
        raise Forbidden()
    if paper.status in (S.QUEUED, S.PROCESSING):
        raise Conflict("This paper is already being processed.", "already_processing")
    from apps.questions.models import CorrectAnswer
    human_work = paper.questions.filter(verification_status="verified").exists() or \
        CorrectAnswer.objects.filter(question__paper=paper, verification_status__in=["corrected", "officially_verified"]).exists()
    if human_work and not force:
        raise Conflict("Reprocessing will discard reviewed questions/answers. Pass force=true to continue.", "needs_force")
    try:
        with transaction.atomic():
            paper.questions.all().delete()
            UploadedPaper.objects.filter(pk=paper.pk).update(questions_found=0, questions_flagged=0, status=S.UPLOADED)
    except ProtectedError:
        raise Conflict("Some questions are used by tests and cannot be re-extracted. Delete those tests first.", "protected")
    transaction.on_commit(lambda: enqueue_processing(paper.pk), robust=True)


def confirm_review(paper, user, acknowledge_issues=False):
    """Uploader attests the extracted content is correct -> paper becomes 'approved'."""
    if not can_access_paper(user, paper):
        raise Forbidden()
    if paper.status != S.AWAITING_VERIFICATION:
        raise Conflict(f"Paper is '{paper.status}', not awaiting verification.", "wrong_status")
    qs = paper.questions.filter(is_duplicate=False)
    problems = [q.question_number for q in qs if q.is_incomplete]
    if problems and not acknowledge_issues:
        raise DomainError("Some questions are incomplete. Fix or delete them, or acknowledge the issues.", "unresolved_issues",
                          {"incomplete_question_numbers": problems})
    qs.filter(is_incomplete=False).update(verification_status="verified", updated_at=timezone.now())
    UploadedPaper.objects.filter(pk=paper.pk).update(status=S.APPROVED, updated_at=timezone.now())
    paper.refresh_from_db()
    return paper


def delete_paper(paper, user):
    if not can_access_paper(user, paper):
        raise Forbidden()
    paths = list(paper.files.values_list("storage_path", flat=True))
    pages = [p.get("image_path") for p in paper.extracted_pages if p.get("image_path")]
    try:
        with transaction.atomic():
            paper.delete()
    except ProtectedError:
        raise Conflict("Questions from this paper are used by tests. Delete or unpublish those tests first.", "protected")
    storage = get_storage()
    for p in paths + pages:
        try: storage.delete(p)
        except Exception: log.warning("could not delete stored file %s", p)


def download_urls(paper, user):
    if not can_access_paper(user, paper):
        raise Forbidden()
    storage = get_storage()
    return [{"filename": f.original_filename, "url": storage.signed_url(f.storage_path)} for f in paper.files.all()]


def set_publication_status(paper, *, actor, status, reason=""):
    """Moderation decision on a paper's public availability."""
    if status not in UploadedPaper.Publication.values:
        raise DomainError("Unknown publication status.", "invalid_status")
    UploadedPaper.objects.filter(pk=paper.pk).update(
        publication_status=status, rejection_reason=reason[:300] if status == "rejected" else "",
        reviewed_by=actor, reviewed_at=timezone.now(),
        **({"status": S.PUBLISHED} if status == "published" else {}))
    paper.refresh_from_db()
    return paper
