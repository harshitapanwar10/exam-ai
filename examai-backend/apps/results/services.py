from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from apps.core.exceptions import Conflict, Forbidden
from apps.core.permissions import MODERATE_TESTS, has_perm
from apps.notifications.models import Notification
from apps.notifications.services import notify
from apps.questions.models import WrongAnswerEntry
from apps.test_series.grading import basis_of, usable_answer

from .models import QuestionResult, TestResult

O = QuestionResult.Outcome
D2 = Decimal("0.01")


def _q(x) -> Decimal:
    return Decimal(x).quantize(D2, rounding=ROUND_HALF_UP)


def compute(attempt):
    """Pure scoring from the stored responses and the CURRENT answer keys. Never uses anything sent by the client
    other than the selected option that was saved on the server. Returns (rows, totals)."""
    test = attempt.test
    responses = {r.test_question_id: r for r in attempt.responses.all()}
    tqs = test.test_questions.select_related("question__answer", "question__subject", "question__topic").prefetch_related("question__options")
    rows = []
    t = dict(score=Decimal(0), max_score=Decimal(0), correct=0, incorrect=0, unanswered=0, void=0, unverified=0)
    for tq in tqs:
        r = responses.get(tq.pk)
        selected = (r.selected_option if r else "") or ""
        ans = usable_answer(tq.question, test.allow_unverified_answers)
        if ans is None:
            outcome, awarded, correct = O.VOID, Decimal(0), ""
            t["void"] += 1
        else:
            correct = ans.correct_option
            t["max_score"] += tq.marks
            if basis_of(ans) == "unverified":
                t["unverified"] += 1
            if not selected:
                outcome, awarded = O.UNANSWERED, Decimal(0); t["unanswered"] += 1
            elif selected == correct:
                outcome, awarded = O.CORRECT, tq.marks; t["correct"] += 1
            else:
                outcome, awarded = O.INCORRECT, -tq.negative_marks; t["incorrect"] += 1
        t["score"] += awarded
        rows.append(QuestionResult(test_question=tq, question=tq.question, position=tq.position, subject=tq.question.subject,
                                   topic=tq.question.topic, selected_option=selected, correct_option=correct, outcome=outcome,
                                   marks=tq.marks, negative_marks=tq.negative_marks, marks_awarded=awarded,
                                   answer_basis=basis_of(ans), marked_for_review=bool(r and r.marked_for_review),
                                   time_spent_seconds=r.time_spent_seconds if r else 0))
    return rows, t


def _apply(result, rows, t):
    attempted = t["correct"] + t["incorrect"]
    pct = Decimal(0) if t["max_score"] <= 0 else max(Decimal(0), min(Decimal(100), t["score"] * 100 / t["max_score"]))
    result.score, result.max_score, result.total_marks = _q(t["score"]), _q(t["max_score"]), _q(result.test.total_marks)
    result.percentage = _q(pct)
    result.correct_count, result.incorrect_count, result.unanswered_count = t["correct"], t["incorrect"], t["unanswered"]
    result.void_count, result.unverified_count = t["void"], t["unverified"]
    result.accuracy = _q(Decimal(t["correct"]) * 100 / attempted) if attempted else None


@transaction.atomic
def score_attempt(attempt) -> TestResult:
    """Idempotent: a second call returns the existing result and never creates a duplicate."""
    existing = TestResult.objects.filter(attempt=attempt).first()
    if existing:
        return existing
    rows, t = compute(attempt)
    taken = int(((attempt.submitted_at or timezone.now()) - attempt.started_at).total_seconds())
    result = TestResult(attempt=attempt, test=attempt.test, user=attempt.user,
                        time_taken_seconds=max(0, min(taken, attempt.test.duration_minutes * 60)))
    _apply(result, rows, t)
    result.save()
    for r in rows:
        r.result = result
    QuestionResult.objects.bulk_create(rows)
    _update_wrong_notebook(attempt.user, rows)
    notify(attempt.user, Notification.Type.RESULT_READY, "Your result is ready",
           f"{attempt.test.title}: {result.score}/{result.max_score}", {"attempt": str(attempt.pk), "test": str(attempt.test_id)})
    return result


def _update_wrong_notebook(user, rows):
    now = timezone.now()
    for r in rows:
        if r.outcome != O.INCORRECT:
            continue
        entry, created = WrongAnswerEntry.objects.get_or_create(
            user=user, question=r.question, defaults={"last_selected_option": r.selected_option, "last_wrong_at": now})
        if not created:
            entry.times_wrong += 1
            entry.last_selected_option, entry.last_wrong_at, entry.resolved = r.selected_option, now, False
            entry.save()


@transaction.atomic
def rescore(result, actor) -> TestResult:
    """Recompute with the current answer keys (e.g. after a moderator corrected an answer)."""
    if not (has_perm(actor, MODERATE_TESTS) or result.test.created_by_id == actor.pk):
        raise Forbidden("You cannot rescore this result.")
    result = TestResult.objects.select_for_update().select_related("attempt__test").get(pk=result.pk)
    old = result.score
    rows, t = compute(result.attempt)
    result.question_results.all().delete()
    for r in rows:
        r.result = result
    QuestionResult.objects.bulk_create(rows)
    _apply(result, rows, t)
    result.version += 1
    result.rescored_at = timezone.now()
    result.save()
    if result.score != old:
        notify(result.user, Notification.Type.RESULT_READY, "Your result was updated",
               f"{result.test.title}: score changed from {old} to {result.score} after an answer correction.",
               {"attempt": str(result.attempt_id)})
    return result


def standing(result) -> dict:
    """Rank among other users' FIRST attempts on the same test (the test creator is excluded). Real data only."""
    base = TestResult.objects.filter(test=result.test, attempt__attempt_number=1).exclude(user=result.test.created_by)
    n = base.count()
    if result.attempt.attempt_number != 1 or result.user_id == result.test.created_by_id or n < 2:
        return {"rank": None, "participants": n, "percentile": None}
    better = base.filter(Q(score__gt=result.score) | Q(score=result.score, time_taken_seconds__lt=result.time_taken_seconds)).count()
    below = base.filter(score__lt=result.score).count()
    return {"rank": better + 1, "participants": n, "percentile": float(_q(Decimal(below) * 100 / (n - 1)))}
