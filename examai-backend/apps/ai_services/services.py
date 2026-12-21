from django.db import IntegrityError, transaction

from apps.core.exceptions import Conflict, DomainError, Forbidden
from apps.questions.services import can_edit_question

from . import providers, quota
from .models import AIJob
from .tasks import generate_answers_task


def start_answer_job(paper, user, *, force=False) -> AIJob:
    from apps.question_papers.models import UploadedPaper
    from apps.core.permissions import has_perm, REVIEW_PAPERS, VERIFY_ANSWERS
    if not (paper.uploaded_by_id == user.pk or has_perm(user, REVIEW_PAPERS) or has_perm(user, VERIFY_ANSWERS)):
        raise Forbidden("You cannot run AI on this paper.")
    if paper.status not in (UploadedPaper.Status.AWAITING_VERIFICATION, UploadedPaper.Status.APPROVED,
                            UploadedPaper.Status.PUBLISHED):
        raise Conflict("The paper must finish text extraction before answers can be generated.", "paper_not_ready")
    if not paper.questions.exists():
        raise DomainError("This paper has no questions.", "no_questions")
    try:                                                   # fail fast and clearly when AI is not configured
        providers.get_provider()
    except providers.AIConfigurationError:
        from apps.core.exceptions import ServiceUnavailable
        raise ServiceUnavailable("AI features are not configured on this server.", "ai_not_configured")
    quota.check_paper_job_quota(user)
    try:
        with transaction.atomic():
            job = AIJob.objects.create(paper=paper, requested_by=user, force=force)
    except IntegrityError:
        raise Conflict("Answer generation is already running for this paper.", "ai_job_active")
    transaction.on_commit(lambda: generate_answers_task.delay(str(job.pk)))
    return job
