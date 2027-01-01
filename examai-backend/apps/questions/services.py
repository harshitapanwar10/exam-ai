"""Question / answer business rules. Every answer mutation goes through ``apply_answer`` so that
history is always recorded and the verification rules cannot be bypassed from a view."""
from urllib.parse import urlparse

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.core.exceptions import DomainError, Forbidden
from apps.core.permissions import EDIT_QUESTIONS, VERIFY_ANSWERS, has_perm

from .models import AnswerHistory, AnswerReference, CorrectAnswer, Question, QuestionOption

Status = CorrectAnswer.Status
Source = CorrectAnswer.Source


# ------------------------------------------------------------------ access rules
def can_edit_question(user, question: Question) -> bool:
    if has_perm(user, EDIT_QUESTIONS) or has_perm(user, VERIFY_ANSWERS):
        return True
    owner = question.paper.uploaded_by_id if question.paper_id else question.created_by_id
    return owner == user.pk


def questions_visible_to(user):
    """Question rows a user may manage (own papers/creations; staff with edit/verify rights see all)."""
    from django.db.models import Q
    qs = Question.objects.select_related("answer", "paper", "subject", "topic").prefetch_related("options", "references")
    if has_perm(user, EDIT_QUESTIONS) or has_perm(user, VERIFY_ANSWERS):
        return qs
    return qs.filter(Q(paper__uploaded_by=user) | Q(created_by=user))


# ------------------------------------------------------------------ official-source rules
def domain_of(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""


def is_official_domain(domain: str) -> bool:
    domain = (domain or "").lower().strip(".")
    return any(domain == d or domain.endswith("." + d) for d in settings.OFFICIAL_ANSWER_DOMAINS)


def classify_source(domain: str) -> str:
    domain = (domain or "").lower()
    T = AnswerReference.SourceType
    if domain.endswith("rpsc.rajasthan.gov.in"): return T.OFFICIAL_RPSC
    if domain.endswith("rssb.rajasthan.gov.in"): return T.OFFICIAL_RSSB
    if domain.endswith("ncert.nic.in") or domain.endswith("ncert.gov.in"): return T.NCERT
    if is_official_domain(domain): return T.OFFICIAL_GOVT
    if domain.endswith(".edu") or domain.endswith(".ac.in") or domain.endswith(".edu.in"): return T.ACADEMIC
    return T.OTHER


def add_reference(question, *, title, url="", source_type=None, added_by=None, domain=None, supporting_text="", meta=None):
    meta = meta or {}                                   # reference-library details: document_title/chapter/page_number/priority/is_official
    domain = (domain or domain_of(url)).lower()
    official = meta["is_official"] if "is_official" in meta else (is_official_domain(domain) and (not url or url.startswith("https://") or domain != domain_of(url)))
    return AnswerReference.objects.create(
        question=question, source_title=(title or url or domain or "Source")[:300], source_url=url or "", supporting_text=supporting_text[:600],
        source_domain=domain[:200], source_type=source_type or classify_source(domain),
        is_official=official, verification_date=timezone.now() if added_by else None, added_by=added_by,
        document_title=(meta.get("document_title") or "")[:300], chapter=(meta.get("chapter") or "")[:200],
        page_number=meta.get("page_number"), priority=meta.get("priority"))


# ------------------------------------------------------------------ the single answer-writing path
@transaction.atomic
def apply_answer(question, *, option, status, source, change_type, user=None, explanation=None,
                 short_explanation=None, confidence=None, generated_by="", reason="", decision=None):
    if option is not None and not question.options.filter(label=option).exists():
        raise DomainError(f"Option {option} does not exist for this question.", "invalid_option")
    if status == Status.OFFICIALLY_VERIFIED and not question.references.filter(is_official=True).exists():
        # hard rule: never claim official verification without an official source
        raise DomainError("Official verification requires at least one official source reference.", "official_source_required")
    answer, created = CorrectAnswer.objects.select_for_update().get_or_create(
        question=question, defaults={"verification_status": Status.NEEDS_MANUAL})
    old_option = None if created else answer.correct_option
    old_status = "" if created else answer.verification_status
    answer.correct_option = option
    answer.verification_status = status
    answer.answer_source = source
    if explanation is not None: answer.explanation = explanation
    if short_explanation is not None: answer.short_explanation = short_explanation
    if confidence is not None: answer.ai_confidence_score = max(0.0, min(1.0, float(confidence)))
    if generated_by: answer.generated_by = generated_by[:100]
    if decision is not None: answer.decision = decision
    if user is not None and status in (Status.OFFICIALLY_VERIFIED, Status.CORRECTED, Status.SOURCE_SUPPORTED):
        answer.verified_by, answer.verified_at = user, timezone.now()
    elif status in (Status.GENERATION_FAILED, Status.AI_SUGGESTED, Status.AI_AGREEMENT, Status.AI_DISAGREEMENT, Status.NEEDS_MANUAL, Status.CONFLICTING):
        answer.verified_by = answer.verified_at = None
    answer.save()
    AnswerHistory.objects.create(question=question, old_option=old_option, new_option=option, old_status=old_status,
                                 new_status=status, change_type=change_type, reason=reason[:1000], changed_by=user)
    return answer


def correct_answer(question, *, user, option, reason, explanation=None):
    """Manual correction by the uploader or authorised staff."""
    if not can_edit_question(user, question):
        raise Forbidden("You cannot modify this question.")
    if not reason.strip():
        raise DomainError("A reason is required when correcting an answer.", "reason_required")
    return apply_answer(question, option=option, status=Status.CORRECTED, source=Source.MANUAL,
                        change_type=AnswerHistory.ChangeType.MANUAL_CORRECTION, user=user, reason=reason,
                        explanation=explanation)


def verify_answer(question, *, user, status, references, reason=""):
    """Authorised moderators/admins promote an answer after checking sources."""
    if not has_perm(user, VERIFY_ANSWERS):
        raise Forbidden("You are not allowed to verify answers.")
    answer = getattr(question, "answer", None)
    if not answer or not answer.correct_option:
        raise DomainError("This question has no answer to verify.", "no_answer")
    if status not in (Status.SOURCE_SUPPORTED, Status.OFFICIALLY_VERIFIED):
        raise DomainError("Status must be source_supported or officially_verified.", "invalid_status")
    with transaction.atomic():
        for ref in references:
            add_reference(question, title=ref.get("source_title"), url=ref.get("source_url", ""), added_by=user,
                          source_type=ref.get("source_type"))
        if not AnswerReference.objects.filter(question=question).exists():   # bypass prefetch cache
            raise DomainError("At least one source reference is required.", "reference_required")
        return apply_answer(question, option=answer.correct_option, status=status, source=answer.answer_source,
                            change_type=AnswerHistory.ChangeType.VERIFIED, user=user, reason=reason)


def dispute_answer(question, *, user, reason):
    if not has_perm(user, VERIFY_ANSWERS):
        raise Forbidden("You are not allowed to dispute answers.")
    answer = getattr(question, "answer", None)
    if not answer:
        raise DomainError("This question has no answer.", "no_answer")
    return apply_answer(question, option=answer.correct_option, status=Status.DISPUTED, source=answer.answer_source,
                        change_type=AnswerHistory.ChangeType.DISPUTED, user=user, reason=reason or "Disputed")


# ------------------------------------------------------------------ answer-key import
def parse_answer_key_text(text: str) -> dict[int, str]:
    from .parsing import parse_key_text
    return parse_key_text(text)


@transaction.atomic
def import_answer_key(paper, mapping: dict, *, user, reference: dict | None):
    """Apply an answer key to a paper. Authorised staff + an OFFICIAL source => Officially Verified.
    Anyone else (the uploader) => Source Supported only, never 'official'."""
    reference = reference or {}
    staff = has_perm(user, VERIFY_ANSWERS)
    url = reference.get("source_url", "")
    official_ref = bool(url) and is_official_domain(domain_of(url)) and url.startswith("https://")
    applied, skipped = [], []
    for number, label in mapping.items():
        q = paper.questions.filter(question_number=int(number)).first()
        if not q or not q.options.filter(label=label).exists():
            skipped.append({"question_number": int(number), "reason": "question or option not found"})
            continue
        title = reference.get("source_title") or "Answer key"
        if staff and official_ref:
            add_reference(q, title=title, url=url, added_by=user)
            apply_answer(q, option=label, status=Status.OFFICIALLY_VERIFIED, source=Source.OFFICIAL_KEY,
                         change_type=AnswerHistory.ChangeType.OFFICIAL_KEY, user=user, confidence=1.0,
                         reason=f"Official key: {url}")
        else:
            add_reference(q, title=title, url=url, added_by=user, source_type=AnswerReference.SourceType.UPLOADER)
            apply_answer(q, option=label, status=Status.SOURCE_SUPPORTED, source=Source.UPLOADER_KEY,
                         change_type=AnswerHistory.ChangeType.UPLOADER_KEY, user=user,
                         reason="Answer key supplied by uploader (awaiting moderator verification)")
        applied.append(int(number))
    return {"applied": sorted(applied), "skipped": skipped, "official": bool(staff and official_ref)}


# ------------------------------------------------------------------ options / flags
@transaction.atomic
def replace_options(question, options: list[dict], user):
    if not can_edit_question(user, question):
        raise Forbidden("You cannot modify this question.")
    labels = [o["label"] for o in options]
    if len(set(labels)) != len(labels):
        raise DomainError("Option labels must be unique.", "duplicate_label")
    if not 2 <= len(options) <= 5:
        raise DomainError("A question needs between 2 and 5 options.", "invalid_option_count")
    answer = getattr(question, "answer", None)
    if answer and answer.correct_option and answer.correct_option not in labels:
        raise DomainError("The current correct option would be removed; correct the answer first.", "answer_conflict")
    question.options.exclude(label__in=labels).delete()
    for o in options:
        QuestionOption.objects.update_or_create(question=question, label=o["label"], defaults={
            "text_en": o.get("text_en", ""), "text_hi": o.get("text_hi", ""), "image_path": o.get("image_path", "")})
    refresh_completeness(question)
    return question


def refresh_completeness(question):
    n = question.options.count()
    has_text = bool((question.text_en or question.text_hi).strip())
    flags = [f for f in question.flags if f not in ("missing_options", "only_two_options", "empty_question")]
    if n < 2: flags.append("missing_options")
    if not has_text: flags.append("empty_question")
    question.flags = flags
    question.is_incomplete = n < 2 or not has_text
    question.save(update_fields=["flags", "is_incomplete", "updated_at"])


def question_issues(question) -> list[str]:
    """Reasons a question is not safe to publish."""
    issues = []
    n = question.options.count()
    if not (question.text_en or question.text_hi).strip(): issues.append("empty question text")
    if n < 2: issues.append("fewer than two options")
    if question.is_duplicate: issues.append("marked as duplicate")
    if question.is_incomplete: issues.append("marked incomplete")
    answer = getattr(question, "answer", None)
    if not answer or not answer.correct_option:
        issues.append("no answer")
    elif answer.verification_status not in CorrectAnswer.TRUSTED:
        issues.append(f"answer is '{answer.verification_status}'")
    elif not question.options.filter(label=answer.correct_option).exists():
        issues.append("correct option does not exist")
    return issues


@transaction.atomic
def save_manual_answers(paper, answers: dict, *, user) -> dict:
    """OMR sheet save. `answers` = {question_uuid: "A" | None}. Only the questions sent are touched.
    A letter becomes a protected 'Corrected by you' answer (source=manual). None clears a previous MANUAL entry only
    (AI / official / uploader-key answers are never cleared this way). Unchanged bubbles create no history."""
    saved, cleared, unchanged, errors = [], [], [], []
    questions = {str(q.pk): q for q in paper.questions.select_related("answer").prefetch_related("options")}
    for qid, label in answers.items():
        q = questions.get(str(qid))
        if q is None:
            errors.append({"question": str(qid), "reason": "not a question of this paper"})
            continue
        if not can_edit_question(user, q):
            errors.append({"question": str(qid), "reason": "you cannot modify this question"})
            continue
        current = getattr(q, "answer", None)
        if label is None:
            if current is not None and current.answer_source == Source.MANUAL and current.correct_option:
                apply_answer(q, option=None, status=Status.NEEDS_MANUAL, source=Source.AI,
                             change_type=AnswerHistory.ChangeType.MANUAL_CORRECTION, user=user, reason="Cleared on the OMR sheet")
                cleared.append(str(qid))
            else:
                unchanged.append(str(qid))
            continue
        label = str(label).upper()
        if not any(o.label == label for o in q.options.all()):
            errors.append({"question": str(qid), "reason": f"option {label} does not exist for this question"})
            continue
        if current is not None and current.correct_option == label and current.answer_source == Source.MANUAL \
                and current.verification_status == Status.CORRECTED:
            unchanged.append(str(qid))
            continue
        apply_answer(q, option=label, status=Status.CORRECTED, source=Source.MANUAL,
                     change_type=AnswerHistory.ChangeType.MANUAL_CORRECTION, user=user, reason="Entered on the OMR sheet")
        saved.append(str(qid))
    return {"saved": saved, "cleared": cleared, "unchanged": unchanged, "errors": errors}
