from datetime import timedelta

import pytest
from django.utils import timezone

from apps.examinations.models import Examination
from apps.leaderboards.models import LeaderboardExclusion
from apps.test_attempts.tests.conftest import make_test, tq_ids

pytestmark = pytest.mark.django_db
LB = "/api/v1/leaderboards/"
A = "/api/v1/attempts/"


def take(user, test, picks, auth, fast_ok=True):
    c = auth(user)
    a = c.post(A + "start/", {"test": str(test.pk)}, format="json").data
    ids = tq_ids(test)
    c.post(f"{A}{a['id']}/submit/", {"responses": [{"test_question": ids[i], "selected_option": o} for i, o in picks.items()]}, format="json")
    from apps.results.models import TestResult
    if fast_ok:                                  # pretend the student took a realistic amount of time
        TestResult.objects.filter(attempt_id=a["id"]).update(time_taken_seconds=600)
    return a["id"]


def names(r):
    return [e["display_name"] for e in r.data["entries"]]


def test_test_leaderboard_ranks_and_hides_private_data(auth, student, make_user):
    test = make_test(student, visibility="public", marks="1", neg="0")
    u1, u2, u3 = (make_user("student", first_name=n) for n in ("Asha", "Bhim", "Chitra"))
    take(u1, test, {0: "A"}, auth); take(u2, test, {0: "A", 1: "B", 2: "C"}, auth); take(u3, test, {0: "A", 1: "B"}, auth)
    take(student, test, {0: "A", 1: "B", 2: "C", 3: "D"}, auth)                         # creator: never ranked
    r = auth(u1).get(f"{LB}test/{test.pk}/")
    assert names(r) == ["Bhim", "Chitra", "Asha"] and [e["rank"] for e in r.data["entries"]] == [1, 2, 3]
    assert r.data["you"]["rank"] == 3 and r.data["entries"][2]["is_you"] is True
    flat = str(r.data)
    for secret in ("@", "email", "username", u1.email):
        assert secret not in flat or secret == "@" and "@" not in flat
    assert auth(student).get(f"{LB}test/{test.pk}/").data["you"] is None


def test_privacy_opt_out_and_exclusion(auth, student, make_user, admin_user):
    test = make_test(student, visibility="public", marks="1", neg="0")
    u1, u2 = make_user("student", first_name="Asha"), make_user("student", first_name="Bhim")
    take(u1, test, {0: "A"}, auth); take(u2, test, {0: "A", 1: "B"}, auth)
    u2.profile.show_on_leaderboard = False; u2.profile.save()
    r = auth(u2).get(f"{LB}test/{test.pk}/")
    assert names(r) == ["Asha"] and r.data["you"] is None and "hidden" in r.data["note"]
    u2.profile.show_on_leaderboard = True; u2.profile.display_name = "Topper"; u2.profile.save()
    assert names(auth(u1).get(f"{LB}test/{test.pk}/")) == ["Topper", "Asha"]
    LeaderboardExclusion.objects.create(user=u2, reason="cheating", excluded_by=admin_user)
    r = auth(u2).get(f"{LB}test/{test.pk}/")
    assert names(r) == ["Asha"] and "not eligible" in r.data["note"]


def test_only_first_attempt_and_public_published_count(auth, student, make_user):
    u = make_user("student", first_name="Asha")
    pub, priv = make_test(student, visibility="public", marks="1", neg="0"), make_test(u, marks="1", neg="0")
    take(u, pub, {0: "A"}, auth); take(u, pub, {0: "A", 1: "B", 2: "C", 3: "D"}, auth)          # retake must not improve rank
    take(u, priv, {0: "A"}, auth)
    r = auth(u).get(f"{LB}test/{pub.pk}/").data
    assert r["entries"][0]["average_percentage"] == 25.0 and r["entries"][0]["tests"] == 1
    assert auth(make_user("student")).get(f"{LB}test/{priv.pk}/").status_code == 404


def test_suspiciously_fast_attempts_ignored(auth, student, make_user):
    test = make_test(student, visibility="public", marks="1", neg="0")
    u = make_user("student", first_name="Bot")
    take(u, test, {0: "A", 1: "B", 2: "C", 3: "D"}, auth, fast_ok=False)                   # finished in ~0s for 4 questions
    assert auth(u).get(f"{LB}test/{test.pk}/").data["entries"] == []


def test_overall_exam_weekly_need_minimum_tests(auth, student, make_user):
    exam = Examination.objects.create(name="REET")
    tests = [make_test(student, visibility="public", marks="1", neg="0", examination=exam) for _ in range(3)]
    u, v = make_user("student", first_name="Asha"), make_user("student", first_name="Bhim")
    for t in tests:
        take(u, t, {0: "A", 1: "B"}, auth)
    take(v, tests[0], {0: "A", 1: "B", 2: "C", 3: "D"}, auth)                              # only one test: below the minimum
    for scope in ("overall", "weekly", "monthly", f"exam/{exam.pk}"):
        r = auth(u).get(f"{LB}{scope}/").data
        assert [e["display_name"] for e in r["entries"]] == ["Asha"] and r["entries"][0]["tests"] == 3, scope
    r = auth(v).get(LB + "overall/").data
    assert r["you"] is None and "at least 3" in r["note"]
    from apps.test_attempts.models import TestAttempt
    TestAttempt.objects.filter(user=u).update(submitted_at=timezone.now() - timedelta(days=10))
    assert auth(u).get(LB + "weekly/").data["entries"] == []
    assert len(auth(u).get(LB + "monthly/").data["entries"]) == 1


def test_leaderboards_require_auth(client):
    for p in ("overall/", "weekly/", "monthly/"):
        assert client.get(LB + p).status_code == 401
