"""Performance analytics computed straight from stored results. No cached/fabricated numbers: with no data,
values are null/zero and `has_data` is false."""
from decimal import Decimal

from django.db.models import Avg, Count, Max, Q, Sum

from apps.results.models import QuestionResult, TestResult

MIN_QUESTIONS_FOR_WEAK_TOPIC = 5


def _pct(num, den):
    return round(num * 100 / den, 2) if den else None


def _qr(user, exam=None):
    qs = QuestionResult.objects.filter(result__user=user)
    return qs.filter(result__test__examination=exam) if exam else qs


def _results(user, exam=None):
    qs = TestResult.objects.filter(user=user)
    return qs.filter(test__examination=exam) if exam else qs


_COUNTS = dict(
    correct=Count("id", filter=Q(outcome="correct")), incorrect=Count("id", filter=Q(outcome="incorrect")),
    unanswered=Count("id", filter=Q(outcome="unanswered")), void=Count("id", filter=Q(outcome="void")),
    avg_seconds=Avg("time_spent_seconds", filter=~Q(outcome="void")),
)


def _row(d, **extra):
    attempted = d["correct"] + d["incorrect"]
    return {**extra, "correct": d["correct"], "incorrect": d["incorrect"], "unanswered": d["unanswered"], "void": d["void"],
            "attempted": attempted, "accuracy": _pct(d["correct"], attempted),
            "avg_seconds_per_question": round(d["avg_seconds"], 1) if d["avg_seconds"] is not None else None}


def overview(user, exam=None):
    res = _results(user, exam)
    a = res.aggregate(n=Count("id"), avg=Avg("percentage"), best=Max("percentage"), secs=Sum("time_taken_seconds"),
                      score=Sum("score"))
    q = _qr(user, exam).aggregate(**_COUNTS)
    row = _row(q)
    return {"has_data": a["n"] > 0, "tests_taken": a["n"], "average_percentage": round(float(a["avg"]), 2) if a["avg"] is not None else None,
            "best_percentage": float(a["best"]) if a["best"] is not None else None, "total_time_seconds": a["secs"] or 0,
            "questions": {k: row[k] for k in ("correct", "incorrect", "unanswered", "void", "attempted", "accuracy")}}


def by_subject(user, exam=None):
    rows = (_qr(user, exam).values("subject_id", "subject__name").annotate(**_COUNTS).order_by("subject__name"))
    return [_row(r, subject=r["subject_id"], subject_name=r["subject__name"] or "Unclassified") for r in rows]


def by_topic(user, subject=None, exam=None):
    qs = _qr(user, exam).filter(topic__isnull=False)
    if subject:
        qs = qs.filter(subject=subject)
    rows = qs.values("topic_id", "topic__name", "subject_id", "subject__name").annotate(**_COUNTS).order_by("subject__name", "topic__name")
    return [_row(r, topic=r["topic_id"], topic_name=r["topic__name"], subject=r["subject_id"], subject_name=r["subject__name"]) for r in rows]


def weak_topics(user, limit=5, exam=None):
    """Lowest-accuracy topics with enough attempted questions to mean something."""
    rows = [r for r in by_topic(user, exam=exam) if r["attempted"] >= MIN_QUESTIONS_FOR_WEAK_TOPIC and r["accuracy"] is not None]
    return sorted(rows, key=lambda r: (r["accuracy"], -r["attempted"]))[:limit]


def history(user, limit=30, exam=None):
    rows = _results(user, exam).select_related("test").order_by("-attempt__submitted_at")[:limit]
    return [{"attempt": r.attempt_id, "test": r.test_id, "test_title": r.test.title, "submitted_at": r.attempt.submitted_at,
             "score": r.score, "max_score": r.max_score, "percentage": r.percentage, "accuracy": r.accuracy,
             "time_taken_seconds": r.time_taken_seconds} for r in reversed(list(rows))]


def improvement(user, exam=None, window=10):
    """Compares the older half of your last `window` results with the newer half. Needs at least 4 results."""
    pcts = [float(h["percentage"]) for h in history(user, window, exam)]
    if len(pcts) < 4:
        return {"enough_data": False, "results_used": len(pcts), "minimum_required": 4, "change_points": None, "trend": None}
    half = len(pcts) // 2
    old, new = sum(pcts[:half]) / half, sum(pcts[-half:]) / half
    change = round(new - old, 2)
    return {"enough_data": True, "results_used": len(pcts), "earlier_average": round(old, 2), "recent_average": round(new, 2),
            "change_points": change, "trend": "improving" if change > 2 else "declining" if change < -2 else "steady"}


def compare(user, test):
    """Your first-attempt result against other users' first attempts on the same test."""
    mine = TestResult.objects.filter(user=user, test=test).order_by("attempt__attempt_number").first()
    if mine is None:
        return None
    others = TestResult.objects.filter(test=test, attempt__attempt_number=1).exclude(user=test.created_by)
    n = others.count()
    agg = others.aggregate(avg=Avg("percentage"), best=Max("percentage"))
    return {"test": test.pk, "your_percentage": mine.percentage, "participants": n,
            "average_percentage": round(float(agg["avg"]), 2) if n >= 2 else None,
            "top_percentage": float(agg["best"]) if n >= 2 else None,
            "note": None if n >= 2 else "Comparison needs at least 2 other participants."}


def readiness(user, exam):
    """Average of your latest 5 results for an exam. Reported only with >= 3 tests; this is NOT a prediction."""
    rows = list(_results(user, exam).order_by("-attempt__submitted_at")[:5])
    if len(rows) < 3:
        return {"examination": exam.pk, "tests_used": len(rows), "readiness_percent": None,
                "reason": "Take at least 3 tests for this exam to see an indicator."}
    return {"examination": exam.pk, "tests_used": len(rows), "readiness_percent": round(sum(float(r.percentage) for r in rows) / len(rows), 2),
            "reason": "Average score over your latest tests for this exam. It describes past results, not a prediction."}
