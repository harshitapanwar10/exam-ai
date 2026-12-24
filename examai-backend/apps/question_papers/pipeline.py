"""The document-processing pipeline executed by Celery:
 queued -> processing (extract text/OCR -> parse questions) -> extracted -> awaiting_verification.
Failures set status=failed with a safe message; unexpected errors are logged with a traceback."""
import logging

from django.db import transaction
from django.utils import timezone

from apps.core.storage import get_storage
from apps.notifications import services as notifications
from apps.notifications.models import Notification
from apps.questions.models import Question, QuestionOption
from apps.questions.parsing import parse_pages

from .extraction import ProcessingError, extract_document
from .models import UploadedPaper

log = logging.getLogger(__name__)
S = UploadedPaper.Status


def _progress(paper_id, percent, step, **fields):
    UploadedPaper.objects.filter(pk=paper_id).update(progress_percent=min(100, percent), current_step=step[:80],
                                                      updated_at=timezone.now(), **fields)


def _fail(paper, message, *, notify=True):
    UploadedPaper.objects.filter(pk=paper.pk).update(status=S.FAILED, error_message=message[:500], current_step="Failed",
                                                      updated_at=timezone.now())
    if notify:
        notifications.notify(paper.uploaded_by, Notification.Type.PAPER_FAILED, "Paper processing failed",
                             f"'{paper.title}': {message}", {"paper_id": str(paper.pk)})


def run_pipeline(paper_id) -> UploadedPaper:
    paper = UploadedPaper.objects.select_related("uploaded_by").get(pk=paper_id)
    if paper.status == S.PROCESSING:
        return paper                                   # another worker already has it (idempotent redelivery)
    storage = get_storage()
    warnings: list[str] = []
    try:
        UploadedPaper.objects.filter(pk=paper.pk).update(status=S.PROCESSING, error_message="", warnings=[],
                                                         progress_percent=2, current_step="Reading document")
        page_total = [paper.page_count]

        def on_progress(done, total):
            page_total[0] = total
            _progress(paper.pk, 5 + int(65 * done / max(total, 1)), f"Reading page {done} of {total}", page_count=total)

        pages = extract_document(paper, storage, on_progress, warnings)
        methods = {p.method for p in pages}
        method = "mixed" if len(methods) > 1 else (methods.pop() if methods else "")
        _progress(paper.pk, 72, "Detecting questions", extraction_method=method, page_count=len(pages),
                  extracted_pages=[p.as_dict() for p in pages])

        result = parse_pages([(p.page, p.text, p.confidence) for p in pages])
        warnings.extend(result.warnings)
        if not result.questions:
            _fail(paper, "No questions were detected. Check the scan quality or upload clearer pages.")
            UploadedPaper.objects.filter(pk=paper.pk).update(warnings=warnings)
            return paper

        _progress(paper.pk, 85, "Saving questions")
        flagged = persist_questions(paper, result.questions, {p.page: p for p in pages})
        UploadedPaper.objects.filter(pk=paper.pk).update(
            status=S.EXTRACTED, questions_found=len(result.questions), questions_flagged=flagged, warnings=warnings,
            processed_at=timezone.now(), progress_percent=95, current_step="Extraction complete")
        UploadedPaper.objects.filter(pk=paper.pk).update(status=S.AWAITING_VERIFICATION, progress_percent=100,
                                                         current_step="Awaiting your review")
        notifications.notify(paper.uploaded_by, Notification.Type.PAPER_PROCESSED, "Paper ready for review",
                             f"'{paper.title}': {len(result.questions)} questions found, {flagged} need attention.",
                             {"paper_id": str(paper.pk)})
        _auto_answer_key(paper.pk)
    except ProcessingError as exc:
        _fail(paper, str(exc.detail))
        UploadedPaper.objects.filter(pk=paper.pk).update(warnings=warnings)
    except Exception:
        log.exception("paper %s: unexpected processing failure", paper.pk)
        _fail(paper, "Processing failed unexpectedly. Please try again or contact support.")
    paper.refresh_from_db()
    return paper


@transaction.atomic
def persist_questions(paper, parsed, pages_by_no) -> int:
    """Replace this paper's extracted questions with the parsed set. Returns number needing review."""
    Question.objects.filter(paper=paper).delete()
    flagged = 0
    created: dict[int, Question] = {}
    for pq in parsed:
        page = pages_by_no.get(pq.page)
        needs_review = bool(pq.flags) or pq.is_incomplete
        flagged += needs_review
        q = Question.objects.create(
            paper=paper, created_by=paper.uploaded_by, origin=Question.Origin.PAPER, question_number=pq.number,
            raw_text=pq.raw_text, text_en=pq.text_en, text_hi=pq.text_hi, examination=paper.examination,
            subject=paper.subject, question_type=pq.question_type, has_figure=pq.has_figure, source_page=pq.page,
            image_path=(page.image_path if page and (pq.has_figure or page.image_path) else ""),
            flags=list(pq.flags), is_duplicate=pq.is_duplicate, is_incomplete=pq.is_incomplete,
            verification_status=Question.Verification.FLAGGED if needs_review else Question.Verification.UNVERIFIED,
            extraction_confidence=pq.confidence)
        created[pq.number] = q
        QuestionOption.objects.bulk_create([QuestionOption(question=q, label=o.label, text_en=o.text_en, text_hi=o.text_hi)
                                            for o in pq.options])
    _store_paper_answers(paper, parsed, created)
    for pq in parsed:
        if pq.duplicate_of and pq.duplicate_of in created:
            Question.objects.filter(pk=created[pq.number].pk).update(duplicate_of=created[pq.duplicate_of])
    return flagged


def _store_paper_answers(paper, parsed, created):
    """Answers printed in the uploaded paper count as 'Source Supported' (uploader-provided), never as official."""
    from apps.questions.models import AnswerHistory, AnswerReference, CorrectAnswer
    from apps.questions.services import add_reference, apply_answer
    for pq in parsed:
        if not pq.answer:
            continue
        q = created[pq.number]
        add_reference(q, title=f"Answer printed in uploaded paper: {paper.title}"[:300],
                      source_type=AnswerReference.SourceType.UPLOADER, added_by=paper.uploaded_by)
        apply_answer(q, option=pq.answer, status=CorrectAnswer.Status.SOURCE_SUPPORTED,
                     source=CorrectAnswer.Source.UPLOADER_KEY, change_type=AnswerHistory.ChangeType.UPLOADER_KEY,
                     user=None, reason="Answer found in the uploaded paper")


def _auto_answer_key(paper_id):
    """Optional step after extraction: start the AI answer-key job. Never breaks or fails the extraction itself."""
    paper = UploadedPaper.objects.get(pk=paper_id)
    if not paper.auto_answer_key:
        return
    from apps.ai_services import services as ai
    try:
        ai.start_answer_job(paper, paper.uploaded_by)
    except Exception as exc:
        detail = getattr(exc, "detail", None)
        msg = str(detail) if detail else exc.__class__.__name__
        log.warning("paper %s: automatic answer key not started: %s", paper_id, msg)
        warnings = list(paper.warnings or [])
        warnings.append(f"Automatic answer key was not started: {msg}")
        UploadedPaper.objects.filter(pk=paper_id).update(warnings=warnings)
