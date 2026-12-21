import logging
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.utils import timezone

from apps.core.exceptions import Conflict, DomainError
from apps.test_series.models import TestQuestion, TestSeries
from apps.test_series.services import tests_visible_to

from .models import StudentResponse, TestAttempt

log = logging.getLogger(__name__)
S = TestAttempt.Status


def grace() -> timedelta:
    return timedelta(seconds=settings.EXAM_SUBMIT_GRACE_SECONDS)


def is_expired(attempt, now=None) -> bool:
    return (now or timezone.now()) > attempt.deadline_at + grace()


def user_has_active_attempt(user) -> bool:
    """True while the user is inside a running (unexpired) test: used to switch off the AI helper."""
    return TestAttempt.objects.filter(user=user, status=S.IN_PROGRESS, deadline_at__gt=timezone.now() - grace()).exists()


# ------------------------------------------------------------------ start / resume
def start_attempt(user, test_id):
    test = tests_visible_to(user).filter(pk=test_id).first()
    if test is None:
        from rest_framework.exceptions import NotFound
        raise NotFound()
    stale = TestAttempt.objects.filter(test=test, user=user, status=S.IN_PROGRESS).first()
    if stale and is_expired(stale):
        submit(stale.pk, user, auto=True)                                    # committed on its own, so later errors cannot undo it
    now = timezone.now()
    with transaction.atomic():
        test = TestSeries.objects.select_for_update().get(pk=test.pk)       # serialises concurrent starts on one test
        if test.publication_status != TestSeries.Publication.PUBLISHED:
            raise Conflict("This test is not published.", "test_not_published")
        if test.available_from and now < test.available_from:
            raise Conflict("This test has not opened yet.", "test_not_open", extra={"available_from": test.available_from})
        if test.available_until and now >= test.available_until:
            raise Conflict("This test is closed.", "test_closed")
        active = TestAttempt.objects.select_for_update().filter(test=test, user=user, status=S.IN_PROGRESS).first()
        if active:
            return active, True
        used = TestAttempt.objects.filter(test=test, user=user).count()
        if test.retake_policy == TestSeries.Retake.ONCE and used >= 1:
            raise Conflict("This test can be attempted only once.", "no_retakes")
        if test.retake_policy == TestSeries.Retake.LIMITED and used >= (test.max_attempts or 0):
            raise Conflict(f"You have used all {test.max_attempts} attempts.", "attempts_exhausted")
        if not test.test_questions.exists():
            raise Conflict("This test has no questions.", "no_questions")
        deadline = now + timedelta(minutes=test.duration_minutes)
        if test.available_until:
            deadline = min(deadline, test.available_until)
        try:
            with transaction.atomic():
                attempt = TestAttempt.objects.create(test=test, user=user, attempt_number=used + 1, started_at=now, deadline_at=deadline)
        except IntegrityError:                                               # concurrent double-click: return the winner
            return TestAttempt.objects.get(test=test, user=user, status=S.IN_PROGRESS), True
        TestSeries.objects.filter(pk=test.pk).update(attempt_count=test.attempt_count + 1)
    return attempt, False


# ------------------------------------------------------------------ reading state
def live_attempt(user, attempt_id) -> TestAttempt:
    """Own attempt only. Lazily closes it if the deadline (+grace) has passed."""
    attempt = TestAttempt.objects.select_related("test").filter(pk=attempt_id, user=user).first()
    if attempt is None:
        from rest_framework.exceptions import NotFound
        raise NotFound()
    if attempt.status == S.IN_PROGRESS and is_expired(attempt):
        submit(attempt.pk, user, auto=True)
        attempt.refresh_from_db()
    return attempt


def remaining_seconds(attempt, now=None) -> int:
    if attempt.is_finished:
        return 0
    return max(0, int((attempt.deadline_at - (now or timezone.now())).total_seconds()))


def palette(attempt) -> list[dict]:
    resp = {r.test_question_id: r for r in attempt.responses.all()}
    out = []
    for tq in attempt.test.test_questions.order_by("position"):
        r = resp.get(tq.pk)
        answered = bool(r and r.selected_option)
        marked = bool(r and r.marked_for_review)
        state = ("answered_marked" if answered and marked else "marked" if marked else "answered" if answered
                 else "not_answered" if r and r.visited else "not_visited")
        out.append({"test_question": tq.pk, "position": tq.position, "state": state})
    return out


# ------------------------------------------------------------------ saving answers
def _check_open(attempt, now):
    if attempt.status != S.IN_PROGRESS:
        raise Conflict("This attempt has already been submitted.", "already_submitted")
    if now > attempt.deadline_at + grace():
        raise Conflict("Time is over for this attempt.", "time_over")


class _TimeOver(Exception):
    pass


def save_responses(attempt_id, user, items):
    try:
        return _save_responses(attempt_id, user, items)
    except _TimeOver:
        submit(attempt_id, user, auto=True)          # its own transaction: the auto-submit is kept
        raise Conflict("Time is over for this attempt. It was submitted automatically.", "time_over")


@transaction.atomic
def _save_responses(attempt_id, user, items):
    attempt = TestAttempt.objects.select_for_update().filter(pk=attempt_id, user=user).first()
    if attempt is None:
        from rest_framework.exceptions import NotFound
        raise NotFound()
    now = timezone.now()
    if attempt.status == S.IN_PROGRESS and is_expired(attempt, now):
        raise _TimeOver()
    _check_open(attempt, now)
    tq_ids = {i["test_question"] for i in items}
    tqs = {tq.pk: tq for tq in TestQuestion.objects.filter(test_id=attempt.test_id, pk__in=tq_ids).prefetch_related("question__options")}
    if len(tqs) != len(tq_ids):
        raise DomainError("One or more questions do not belong to this test.", "invalid_question")
    existing = {r.test_question_id: r for r in attempt.responses.filter(test_question_id__in=tq_ids)}
    cap = attempt.test.duration_minutes * 60
    for i in items:
        tq = tqs[i["test_question"]]
        opt = i.get("selected_option")
        if opt and opt not in {o.label for o in tq.question.options.all()}:
            raise DomainError(f"Option {opt} does not exist for question {tq.position}.", "invalid_option")
        r = existing.get(tq.pk) or StudentResponse(attempt=attempt, test_question=tq)
        if "selected_option" in i:
            changed = (opt or "") != r.selected_option
            r.selected_option = opt or ""
            if changed:
                r.answered_at = now if opt else None
        if "marked_for_review" in i:
            r.marked_for_review = i["marked_for_review"]
        if "time_spent_seconds" in i:
            r.time_spent_seconds = min(i["time_spent_seconds"], cap)
        r.visited = True
        r.save()
    return attempt


# ------------------------------------------------------------------ submit
def _finish(attempt, *, auto, now):
    attempt.status = S.AUTO_SUBMITTED if auto else S.SUBMITTED
    attempt.submitted_at = min(now, attempt.deadline_at + grace())
    attempt.save(update_fields=["status", "submitted_at", "updated_at"])
    from apps.results.services import score_attempt
    return score_attempt(attempt)


def submit(attempt_id, user, *, auto=False, items=None):
    """Locks the attempt row, so two simultaneous submits cannot both score it."""
    with transaction.atomic():
        attempt = TestAttempt.objects.select_for_update().select_related("test").filter(pk=attempt_id, user=user).first()
        if attempt is None:
            from rest_framework.exceptions import NotFound
            raise NotFound()
        if attempt.status != S.IN_PROGRESS:
            if auto:
                return attempt
            raise Conflict("This attempt has already been submitted.", "already_submitted")
        now = timezone.now()
        expired = is_expired(attempt, now)
        if items and not expired:
            _save_locked(attempt, items, now)
        _finish(attempt, auto=auto or expired, now=now)
    return attempt


def _save_locked(attempt, items, now):
    # same validation as save_responses, reusing the row lock already held
    tq_ids = {i["test_question"] for i in items}
    tqs = {tq.pk: tq for tq in TestQuestion.objects.filter(test_id=attempt.test_id, pk__in=tq_ids).prefetch_related("question__options")}
    if len(tqs) != len(tq_ids):
        raise DomainError("One or more questions do not belong to this test.", "invalid_question")
    for i in items:
        tq = tqs[i["test_question"]]
        opt = i.get("selected_option")
        if opt and opt not in {o.label for o in tq.question.options.all()}:
            raise DomainError(f"Option {opt} does not exist for question {tq.position}.", "invalid_option")
        r, _ = StudentResponse.objects.get_or_create(attempt=attempt, test_question=tq)
        if "selected_option" in i:
            r.selected_option = opt or ""
            r.answered_at = now if opt else None
        if "marked_for_review" in i:
            r.marked_for_review = i["marked_for_review"]
        if "time_spent_seconds" in i:
            r.time_spent_seconds = min(i["time_spent_seconds"], attempt.test.duration_minutes * 60)
        r.save()


def auto_submit_expired(limit=500) -> int:
    ids = list(TestAttempt.objects.filter(status=S.IN_PROGRESS, deadline_at__lt=timezone.now() - grace())
               .values_list("pk", "user_id")[:limit])
    n = 0
    for pk, uid in ids:
        try:
            from apps.accounts.models import User
            submit(pk, User.objects.get(pk=uid), auto=True)
            n += 1
        except Exception:
            log.exception("auto-submit failed for attempt %s", pk)
    return n
