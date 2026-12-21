"""Leaderboards are computed on demand from real results, so they can never drift from the data.

Fairness rules: only the FIRST attempt of each user on a test counts; only public published tests; the test creator and
excluded/opted-out users are not ranked; attempts finished implausibly fast (< 2s per question) are ignored.
"""
from datetime import timedelta

from django.conf import settings
from django.db.models import Avg, Count, ExpressionWrapper, F, FloatField, Max, Min, Q
from django.utils import timezone

from apps.results.models import TestResult
from apps.test_series.models import TestSeries

MIN_TESTS = 3
MIN_SECONDS_PER_QUESTION = 2
WINDOWS = {"weekly": timedelta(days=7), "monthly": timedelta(days=30)}


def valid_results():
    return (TestResult.objects.filter(attempt__attempt_number=1, test__visibility=TestSeries.Visibility.PUBLIC,
                                      test__publication_status=TestSeries.Publication.PUBLISHED)
            .exclude(user=F("test__created_by"))
            .filter(time_taken_seconds__gte=F("test__question_count") * MIN_SECONDS_PER_QUESTION)
            .filter(user__leaderboard_exclusion__isnull=True))


def display_name(user) -> str:
    p = getattr(user, "profile", None)
    return (p.display_name if p and p.display_name else user.get_full_name() or user.username)


def _hidden(user) -> bool:
    p = getattr(user, "profile", None)
    return bool(p and not p.show_on_leaderboard)


def _rank(rows, user, key_fields, min_tests):
    ranked = []
    for r in rows:
        if r["tests"] >= min_tests:
            ranked.append(r)
    ranked.sort(key=lambda r: (-r["average_percentage"], -r["tests"], r["first_at"]))
    out, me = [], None
    for i, r in enumerate(ranked, 1):
        entry = {"rank": i, "display_name": r["name"], "average_percentage": r["average_percentage"], "tests": r["tests"],
                 "best_percentage": r["best"], "is_you": r["user_id"] == user.pk}
        if entry["is_you"]:
            me = entry
        out.append(entry)
    return out, me


def _aggregate(qs):
    rows = (qs.values("user_id").annotate(avg=Avg("percentage"), tests=Count("id"), best=Max("percentage"), first_at=Min("created_at"))
            .exclude(user__profile__show_on_leaderboard=False).order_by())
    from apps.accounts.models import User
    users = {u.pk: u for u in User.objects.filter(pk__in=[r["user_id"] for r in rows]).select_related("profile")}
    return [{"user_id": r["user_id"], "average_percentage": round(float(r["avg"]), 2), "tests": r["tests"], "best": float(r["best"]),
             "first_at": r["first_at"], "name": display_name(users[r["user_id"]])} for r in rows]


def board(user, *, scope, test=None, exam=None, limit=50):
    qs = valid_results()
    min_tests = MIN_TESTS
    if scope == "test":
        qs, min_tests = qs.filter(test=test), 1
    elif scope == "exam":
        qs = qs.filter(test__examination=exam)
    elif scope in WINDOWS:
        qs = qs.filter(attempt__submitted_at__gte=timezone.now() - WINDOWS[scope])
    rows, me = _rank(_aggregate(qs), user, None, min_tests)
    note = None
    if me is None:
        if _hidden(user):
            note = "You are hidden from leaderboards (privacy setting)."
        elif hasattr(user, "leaderboard_exclusion"):
            note = "You are not eligible for leaderboards."
        else:
            note = f"Complete at least {min_tests} qualifying test(s) to be ranked."
    return {"scope": scope, "minimum_tests": min_tests, "total_ranked": len(rows), "entries": rows[:limit], "you": me, "note": note}
