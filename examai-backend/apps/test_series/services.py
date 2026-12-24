import random
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone

from apps.core.exceptions import Conflict, DomainError, Forbidden
from apps.core.permissions import MODERATE_TESTS, REVIEW_PAPERS, has_perm
from apps.notifications.models import Notification
from apps.notifications.services import notify
from apps.question_papers.models import UploadedPaper
from apps.questions.models import Question
from apps.questions.services import can_edit_question

from .grading import basis_of, usable_answer
from .models import TestQuestion, TestSeries

MAX_QUESTIONS = 300
P = TestSeries.Publication


# ------------------------------------------------------------------ access
def tests_visible_to(user):
    qs = TestSeries.objects.select_related("examination", "subject", "topic", "created_by")
    if has_perm(user, MODERATE_TESTS):
        return qs
    return qs.filter(Q(created_by=user) | Q(visibility=TestSeries.Visibility.PUBLIC, publication_status=P.PUBLISHED))


def can_manage(user, test) -> bool:
    return test.created_by_id == user.pk or has_perm(user, MODERATE_TESTS)


def require_manage(user, test):
    if not can_manage(user, test):
        raise Forbidden("You cannot modify this test.")


def selectable_questions(user):
    """Questions a user may put in a test: their own, or those from publicly published papers."""
    return Question.objects.filter(
        Q(paper__uploaded_by=user) | Q(created_by=user, paper__isnull=True) |
        Q(paper__publication_status=UploadedPaper.Publication.PUBLISHED)
    ).filter(is_duplicate=False, is_incomplete=False)


def require_unlocked(test):
    if test.is_locked:
        raise Conflict("Students have already attempted this test, so its questions, marking and duration can no longer change.",
                       "test_locked")


# ------------------------------------------------------------------ questions
@transaction.atomic
def _replace_questions(test, rows):
    """rows: [(question, marks|None, negative|None)] in order."""
    test.test_questions.all().delete()
    objs = [TestQuestion(test=test, question=q, position=i, marks=m if m is not None else test.marks_per_question,
                         negative_marks=n if n is not None else test.negative_marks_per_question)
            for i, (q, m, n) in enumerate(rows, 1)]
    TestQuestion.objects.bulk_create(objs)
    recompute(test)


def recompute(test):
    agg = test.test_questions.aggregate(n=Count("id"), m=Sum("marks"))
    test.question_count, test.total_marks = agg["n"], agg["m"] or Decimal("0")
    test.save(update_fields=["question_count", "total_marks", "updated_at"])


def set_questions(test, user, items):
    require_manage(user, test)
    require_unlocked(test)
    if not items:
        raise DomainError("A test needs at least one question.", "no_questions")
    if len(items) > MAX_QUESTIONS:
        raise DomainError(f"A test can have at most {MAX_QUESTIONS} questions.", "too_many_questions")
    ids = [i["question"] for i in items]
    if len(set(ids)) != len(ids):
        raise DomainError("The same question appears twice.", "duplicate_question")
    found = {q.pk: q for q in selectable_questions(user).filter(pk__in=ids).prefetch_related("options")}
    for qid in ids:
        q = found.get(qid)
        if q is None:
            raise DomainError(f"Question {qid} is not available to you.", "question_unavailable")
        if q.options.count() < 2:
            raise DomainError(f"Question {qid} has fewer than two options.", "question_incomplete")
    _replace_questions(test, [(found[i["question"]], i.get("marks"), i.get("negative_marks")) for i in items])
    return test


def apply_marking(test):
    """Re-apply the test-level marking scheme to every question (draft/unlocked tests only)."""
    test.test_questions.update(marks=test.marks_per_question, negative_marks=test.negative_marks_per_question)
    recompute(test)


# ------------------------------------------------------------------ creation helpers
def _exam_fields(data, paper=None):
    return {k: data.get(k) or (getattr(paper, k, None) if paper else None) for k in ("examination", "subject", "topic")}


def create_from_paper(user, paper, data):
    if not (paper.uploaded_by_id == user.pk or has_perm(user, REVIEW_PAPERS)):
        raise Forbidden("You cannot create a test from this paper.")
    if paper.status not in (UploadedPaper.Status.AWAITING_VERIFICATION, UploadedPaper.Status.APPROVED, UploadedPaper.Status.PUBLISHED):
        raise Conflict("The paper is still being processed.", "paper_not_ready")
    qs = [q for q in paper.questions.filter(is_duplicate=False, is_incomplete=False).prefetch_related("options").order_by("question_number")
          if q.options.count() >= 2]
    if not qs:
        raise DomainError("This paper has no complete questions to build a test from.", "no_questions")
    with transaction.atomic():
        fields = {**data, **_exam_fields(data, paper)}
        marks = Decimal(str(fields.get("marks_per_question") or 1))
        fields.setdefault("marks_per_question", marks)
        fields.setdefault("negative_marks_per_question", (marks / 3).quantize(Decimal("0.000001")))   # default: one third of a mark
        fields.setdefault("language", TestSeries.Language.BOTH)
        fields["kind"] = data.get("kind") or (TestSeries.Kind.PREVIOUS_YEAR if paper.is_previous_year else TestSeries.Kind.CUSTOM)
        test = TestSeries.objects.create(created_by=user, source_paper=paper, **fields)
        _replace_questions(test, [(q, None, None) for q in qs])
    return test


def create_from_bank(user, data, *, count, difficulty="any", shuffle=True):
    """Practice test sampled from questions the user may use. Only gradable questions are drawn."""
    allow = data.get("allow_unverified_answers", True)
    qs = selectable_questions(user).select_related("answer").prefetch_related("options")
    for f in ("examination", "subject", "topic"):
        if data.get(f):
            qs = qs.filter(**{f: data[f]})
    if difficulty != "any":
        qs = qs.filter(difficulty=difficulty)
    pool = [q for q in qs if q.options.count() >= 2 and usable_answer(q, allow)]
    if not pool:
        raise DomainError("No questions with usable answers match these filters.", "no_matching_questions")
    chosen = random.sample(pool, min(count, len(pool))) if shuffle else pool[:count]
    with transaction.atomic():
        test = TestSeries.objects.create(created_by=user, **{**data, "kind": data.get("kind") or TestSeries.Kind.PRACTICE})
        _replace_questions(test, [(q, None, None) for q in chosen])
    return test, len(pool)


# ------------------------------------------------------------------ validation + publication
def validate_for_publication(test) -> dict:
    """-> {"errors": [...blocking...], "issues": [...non-blocking...], "summary": {...}}"""
    errors, issues = [], []
    tqs = list(test.test_questions.select_related("question__answer").prefetch_related("question__options").order_by("position"))
    if not tqs:
        errors.append({"code": "no_questions", "message": "The test has no questions."})
    if test.available_from and test.available_until and test.available_until <= test.available_from:
        errors.append({"code": "bad_window", "message": "available_until must be after available_from."})
    if test.available_until and test.available_until <= timezone.now():
        errors.append({"code": "window_closed", "message": "The availability window has already ended."})
    if test.retake_policy == TestSeries.Retake.LIMITED and not test.max_attempts:
        errors.append({"code": "max_attempts_required", "message": "Limited retakes need max_attempts."})
    counts = {"total": len(tqs), "verified": 0, "unverified": 0, "void": 0}
    for tq in tqs:
        a = usable_answer(tq.question, test.allow_unverified_answers)
        basis = basis_of(a)
        if basis == "verified":
            counts["verified"] += 1
        elif basis == "unverified":
            counts["unverified"] += 1
            issues.append({"code": "unverified_answer", "position": tq.position, "message": "Answer is AI-suggested and not verified."})
        else:
            counts["void"] += 1
            issues.append({"code": "no_usable_answer", "position": tq.position,
                           "message": "No usable answer: this question will not be scored."})
    if tqs and counts["verified"] + counts["unverified"] == 0:
        errors.append({"code": "nothing_gradable", "message": "No question has a usable answer. Generate or add answers first."})
    return {"errors": errors, "issues": issues, "summary": counts}


@transaction.atomic
def publish(test, user):
    test = TestSeries.objects.select_for_update().get(pk=test.pk)
    require_manage(user, test)
    if test.publication_status in (P.PUBLISHED, P.PENDING_APPROVAL):
        raise Conflict("This test is already published or awaiting approval.", "already_published")
    report = validate_for_publication(test)
    if report["errors"]:
        raise DomainError(report["errors"][0]["message"], report["errors"][0]["code"], extra=report)
    if test.visibility == TestSeries.Visibility.PUBLIC and report["issues"] and not has_perm(user, MODERATE_TESTS):
        test.publication_status = P.PENDING_APPROVAL      # unverified/void questions in a public test need a moderator
    else:
        test.publication_status, test.published_at = P.PUBLISHED, timezone.now()
    test.moderation_note = ""
    test.save(update_fields=["publication_status", "published_at", "moderation_note", "updated_at"])
    return test, report


@transaction.atomic
def moderate(test, moderator, *, approve: bool, note=""):
    if not has_perm(moderator, MODERATE_TESTS):
        raise Forbidden("You are not allowed to moderate tests.")
    test = TestSeries.objects.select_for_update().get(pk=test.pk)
    if test.publication_status != P.PENDING_APPROVAL:
        raise Conflict("This test is not awaiting approval.", "not_pending")
    if not approve and not note.strip():
        raise DomainError("A reason is required when rejecting a test.", "reason_required")
    test.publication_status = P.PUBLISHED if approve else P.REJECTED
    test.published_at = timezone.now() if approve else None
    test.moderation_note = note
    test.save(update_fields=["publication_status", "published_at", "moderation_note", "updated_at"])
    notify(test.created_by, Notification.Type.TEST_MODERATED, f"Your test was {'approved' if approve else 'rejected'}",
           note, {"test": str(test.pk)})
    return test


def unpublish(test, user):
    require_manage(user, test)
    if test.publication_status not in (P.PUBLISHED, P.PENDING_APPROVAL):
        raise Conflict("The test is not published.", "not_published")
    test.publication_status = P.ARCHIVED
    test.save(update_fields=["publication_status", "updated_at"])
    return test


def release_answers(test, user):
    require_manage(user, test)
    if test.answer_release_policy != TestSeries.AnswerRelease.MANUAL:
        raise Conflict("Answers for this test are released automatically.", "not_manual")
    if not test.answers_released_at:
        test.answers_released_at = timezone.now()
        test.save(update_fields=["answers_released_at", "updated_at"])
    return test


def delete_test(test, user):
    require_manage(user, test)
    if test.attempt_count:
        raise Conflict("This test has attempts. Archive it instead of deleting.", "test_has_attempts")
    test.delete()


def answers_released(test, user) -> bool:
    """May `user` (who has finished an attempt) see correct answers/explanations?"""
    if test.created_by_id == user.pk or has_perm(user, MODERATE_TESTS):
        return True
    pol = test.answer_release_policy
    if pol == TestSeries.AnswerRelease.AFTER_SUBMIT:
        return True
    if pol == TestSeries.AnswerRelease.AFTER_WINDOW:
        return not test.available_until or test.available_until <= timezone.now()
    return test.answers_released_at is not None and test.answers_released_at <= timezone.now()
