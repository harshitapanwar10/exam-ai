import json
from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.results.models import TestResult
from apps.test_attempts import services
from apps.test_attempts.models import TestAttempt

from .conftest import make_test, tq_ids

pytestmark = pytest.mark.django_db
A = "/api/v1/attempts/"


def start(c, test):
    return c.post(A + "start/", {"test": str(test.pk)}, format="json")


def answer(c, aid, mapping, **extra):
    return c.post(f"{A}{aid}/save/", {"responses": [{"test_question": k, "selected_option": v, **extra} for k, v in mapping.items()]}, format="json")


def expire(attempt, seconds=3600):
    TestAttempt.objects.filter(pk=attempt["id"] if isinstance(attempt, dict) else attempt.pk).update(
        deadline_at=timezone.now() - timedelta(seconds=seconds))


def test_full_flow_scoring_negative_marking(auth, student):
    test = make_test(student)                              # 4 q, +4 / -1, key A,B,C,D
    c = auth(student)
    r = start(c, test)
    assert r.status_code == 201 and r.data["remaining_seconds"] > 29 * 60 and r.data["status"] == "in_progress"
    assert {p["state"] for p in r.data["palette"]} == {"not_visited"}
    ids = tq_ids(test)
    q = c.get(f"{A}{r.data['id']}/questions/").data
    assert [x["position"] for x in q["questions"]] == [1, 2, 3, 4] and len(q["questions"][0]["options"]) == 4
    blob = json.dumps(q, default=str).lower()
    for leaked in ("correct_option", "explanation", "verification", "references", "ai_confidence"):
        assert leaked not in blob
    s = answer(c, r.data["id"], {ids[0]: "A", ids[1]: "C", ids[3]: "D"})
    assert s.status_code == 200
    states = {p["position"]: p["state"] for p in s.data["palette"]}
    assert states == {1: "answered", 2: "answered", 3: "not_visited", 4: "answered"}
    c.post(f"{A}{r.data['id']}/save/", {"responses": [{"test_question": ids[2], "marked_for_review": True}]}, format="json")
    sub = c.post(f"{A}{r.data['id']}/submit/", {}, format="json")
    assert sub.status_code == 200
    res = sub.data["result"]
    assert (res["correct_count"], res["incorrect_count"], res["unanswered_count"], res["void_count"]) == (2, 1, 1, 0)
    assert Decimal(res["score"]) == 7 and Decimal(res["max_score"]) == 16 and Decimal(res["total_marks"]) == 16
    assert Decimal(res["percentage"]) == Decimal("43.75") and Decimal(res["accuracy"]) == Decimal("66.67")
    assert sub.data["attempt"]["status"] == "submitted" and sub.data["attempt"]["remaining_seconds"] == 0
    from apps.questions.models import WrongAnswerEntry
    assert WrongAnswerEntry.objects.filter(user=student).count() == 1


def test_palette_marked_states(auth, student):
    test = make_test(student)
    c = auth(student); aid = start(c, test).data["id"]; ids = tq_ids(test)
    c.post(f"{A}{aid}/save/", {"responses": [{"test_question": ids[0], "selected_option": "A", "marked_for_review": True},
                                             {"test_question": ids[1], "marked_for_review": True},
                                             {"test_question": ids[2], "selected_option": None}]}, format="json")
    st = {p["position"]: p["state"] for p in c.get(f"{A}{aid}/").data["palette"]}
    assert st == {1: "answered_marked", 2: "marked", 3: "not_answered", 4: "not_visited"}
    answer(c, aid, {ids[0]: None})                                      # clearing an answer
    assert {p["position"]: p["state"] for p in c.get(f"{A}{aid}/").data["palette"]}[1] == "marked"


def test_resume_does_not_create_second_attempt(auth, student):
    test = make_test(student); c = auth(student)
    a1 = start(c, test).data
    a2 = start(c, test)
    assert a2.status_code == 200 and a2.data["resumed"] and a2.data["id"] == a1["id"]
    test.refresh_from_db()
    assert test.attempt_count == 1 and TestAttempt.objects.count() == 1
    answer(c, a1["id"], {tq_ids(test)[0]: "B"})
    assert c.get(f"{A}{a1['id']}/questions/").data["questions"][0]["response"]["selected_option"] == "B"   # progress survives


def test_db_forbids_two_active_attempts(student):
    test = make_test(student)
    now = timezone.now()
    TestAttempt.objects.create(test=test, user=student, attempt_number=1, started_at=now, deadline_at=now + timedelta(hours=1))
    with pytest.raises(IntegrityError), transaction.atomic():
        TestAttempt.objects.create(test=test, user=student, attempt_number=2, started_at=now, deadline_at=now + timedelta(hours=1))


def test_duplicate_submission_blocked(auth, student):
    test = make_test(student); c = auth(student); aid = start(c, test).data["id"]
    answer(c, aid, {tq_ids(test)[0]: "A"})
    assert c.post(f"{A}{aid}/submit/", {}, format="json").status_code == 200
    r = c.post(f"{A}{aid}/submit/", {}, format="json")
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_submitted"
    assert TestResult.objects.count() == 1
    assert answer(c, aid, {tq_ids(test)[0]: "B"}).json()["error"]["code"] == "already_submitted"      # no edits after submit
    assert TestResult.objects.get().correct_count == 1


def test_submit_with_final_responses(auth, student):
    test = make_test(student); c = auth(student); aid = start(c, test).data["id"]; ids = tq_ids(test)
    r = c.post(f"{A}{aid}/submit/", {"responses": [{"test_question": ids[0], "selected_option": "A"}]}, format="json")
    assert r.data["result"]["correct_count"] == 1


def test_time_expiry_blocks_saves_and_auto_submits(auth, student):
    test = make_test(student); c = auth(student); a = start(c, test).data; ids = tq_ids(test)
    answer(c, a["id"], {ids[0]: "A"})
    expire(a, 60)                                                        # 60s past deadline > grace (10s)
    r = answer(c, a["id"], {ids[1]: "B"})
    assert r.status_code == 409 and r.json()["error"]["code"] in ("time_over", "already_submitted")
    att = TestAttempt.objects.get(pk=a["id"])
    assert att.status == "auto_submitted"
    res = TestResult.objects.get(attempt=att)
    assert res.correct_count == 1 and res.unanswered_count == 3          # the late answer was NOT counted
    assert c.get(f"{A}{a['id']}/").data["status"] == "auto_submitted"
    assert c.post(f"{A}{a['id']}/submit/", {}, format="json").status_code == 409


def test_grace_period_allows_last_second_save(auth, student, settings):
    settings.EXAM_SUBMIT_GRACE_SECONDS = 10
    test = make_test(student); c = auth(student); a = start(c, test).data
    expire(a, 3)
    assert answer(c, a["id"], {tq_ids(test)[0]: "A"}).status_code == 200
    expire(a, 30)
    assert answer(c, a["id"], {tq_ids(test)[0]: "A"}).status_code == 409


def test_late_submit_ignores_attached_responses(auth, student):
    test = make_test(student); c = auth(student); a = start(c, test).data
    expire(a, 600)
    r = c.post(f"{A}{a['id']}/submit/", {"responses": [{"test_question": tq_ids(test)[0], "selected_option": "A"}]}, format="json")
    assert r.status_code == 200 and r.data["result"]["correct_count"] == 0 and r.data["attempt"]["status"] == "auto_submitted"
    from django.utils.dateparse import parse_datetime
    att = TestAttempt.objects.get(pk=a["id"])
    assert parse_datetime(r.data["attempt"]["submitted_at"]) <= att.deadline_at + timedelta(seconds=10)     # time is capped at the deadline


def test_client_cannot_influence_deadline_or_score(auth, student):
    test = make_test(student); c = auth(student)
    r = c.post(A + "start/", {"test": str(test.pk), "deadline_at": "2099-01-01T00:00:00Z", "duration_minutes": 9999, "score": 100}, format="json")
    assert r.data["remaining_seconds"] <= 30 * 60
    sub = c.post(f"{A}{r.data['id']}/submit/", {"score": 100, "correct_count": 4}, format="json")
    assert sub.data["result"]["score"] == "0.00"
    c2 = c.patch(f"{A}{r.data['id']}/", {"status": "in_progress"}, format="json")
    assert c2.status_code == 405


def test_auto_submit_task_closes_abandoned_attempts(auth, student, make_user):
    from apps.test_attempts.tasks import auto_submit_expired_task
    t1, t2 = make_test(student), make_test(student)
    c = auth(student)
    a1, a2 = start(c, t1).data, start(c, t2).data
    answer(c, a1["id"], {tq_ids(t1)[0]: "A"})
    expire(a1, 120)                                         # student closed the app; a2 is still running
    assert auto_submit_expired_task.apply().get() == 1
    assert TestAttempt.objects.get(pk=a1["id"]).status == "auto_submitted" and TestResult.objects.get(attempt_id=a1["id"]).correct_count == 1
    assert TestAttempt.objects.get(pk=a2["id"]).status == "in_progress"
    assert auto_submit_expired_task.apply().get() == 0       # idempotent


def test_attempts_are_private(auth, student, make_user):
    test = make_test(student, visibility="public"); a = start(auth(student), test).data
    other = auth(make_user("student")); ids = tq_ids(test)
    assert other.get(f"{A}{a['id']}/").status_code == 404
    assert other.get(f"{A}{a['id']}/questions/").status_code == 404
    assert answer(other, a["id"], {ids[0]: "A"}).status_code == 404
    assert other.post(f"{A}{a['id']}/submit/", {}, format="json").status_code == 404
    assert other.get(A).data["count"] == 0 and auth(student).get(A).data["count"] == 1
    assert TestAttempt.objects.get(pk=a["id"]).status == "in_progress"


def test_cannot_start_unavailable_tests(auth, student, make_user):
    c = auth(student)
    draft = make_test(student, status="draft")
    assert start(c, draft).json()["error"]["code"] == "test_not_published"
    private = make_test(make_user("student"))
    assert start(c, private).status_code == 404
    assert c.post(A + "start/", {"test": "nope"}, format="json").status_code == 400
    assert c.post(A + "start/", {}, format="json").status_code == 400


def test_availability_window(auth, student):
    c = auth(student)
    future = make_test(student, available_from=timezone.now() + timedelta(days=1))
    assert start(c, future).json()["error"]["code"] == "test_not_open"
    closed = make_test(student); closed.available_until = timezone.now() - timedelta(minutes=1); closed.save()
    assert start(c, closed).json()["error"]["code"] == "test_closed"
    closing = make_test(student, duration_minutes=30)
    closing.available_until = timezone.now() + timedelta(minutes=5); closing.save()
    assert start(c, closing).data["remaining_seconds"] <= 5 * 60          # deadline capped by the window end


def test_retake_policies(auth, student):
    c = auth(student)
    once = make_test(student, retake_policy="once")
    a = start(c, once).data; c.post(f"{A}{a['id']}/submit/", {}, format="json")
    assert start(c, once).json()["error"]["code"] == "no_retakes"
    ltd = make_test(student, retake_policy="limited", max_attempts=2)
    for n in (1, 2):
        a = start(c, ltd).data; assert a["attempt_number"] == n
        c.post(f"{A}{a['id']}/submit/", {}, format="json")
    assert start(c, ltd).json()["error"]["code"] == "attempts_exhausted"
    unl = make_test(student)
    for n in (1, 2, 3):
        a = start(c, unl).data; assert a["attempt_number"] == n
        c.post(f"{A}{a['id']}/submit/", {}, format="json")


def test_expired_attempt_counts_against_once_policy(auth, student):
    c = auth(student)
    once = make_test(student, retake_policy="once")
    a = start(c, once).data
    expire(a, 600)
    assert start(c, once).json()["error"]["code"] == "no_retakes"
    assert TestAttempt.objects.get(pk=a["id"]).status == "auto_submitted"


def test_save_validation(auth, student):
    test, other_test = make_test(student), make_test(student)
    c = auth(student); a = start(c, test).data
    assert answer(c, a["id"], {tq_ids(other_test)[0]: "A"}).json()["error"]["code"] == "invalid_question"
    assert answer(c, a["id"], {tq_ids(test)[0]: "E"}).json()["error"]["code"] == "invalid_option"       # question has A-D only
    assert answer(c, a["id"], {tq_ids(test)[0]: "Z"}).status_code == 400
    assert c.post(f"{A}{a['id']}/save/", {"responses": []}, format="json").status_code == 400
    r = c.post(f"{A}{a['id']}/save/", {"responses": [{"test_question": tq_ids(test)[0], "time_spent_seconds": 10**7}]}, format="json")
    assert r.status_code == 400
    assert answer(c, a["id"], {tq_ids(test)[0]: "A"}, time_spent_seconds=999999).status_code == 400
    assert answer(c, a["id"], {tq_ids(test)[0]: "A"}, time_spent_seconds=500).status_code == 200


def test_void_and_unverified_scoring(auth, student):
    test = make_test(student, n=4, answers=("A", None, "C", "D"), answer_status="ai_suggested")
    c = auth(student); a = start(c, test).data; ids = tq_ids(test)
    r = c.post(f"{A}{a['id']}/submit/", {"responses": [{"test_question": ids[0], "selected_option": "A"},
                                                      {"test_question": ids[1], "selected_option": "A"},      # void question
                                                      {"test_question": ids[2], "selected_option": "A"}]}, format="json").data["result"]
    assert (r["correct_count"], r["incorrect_count"], r["void_count"], r["unverified_count"]) == (1, 1, 1, 3)
    assert Decimal(r["score"]) == 3 and Decimal(r["max_score"]) == 12 and Decimal(r["total_marks"]) == 16
    strict = make_test(student, answers=("A", "B", "C", "D"), answer_status="ai_suggested", allow_unverified_answers=False)
    from apps.test_series.services import validate_for_publication
    assert validate_for_publication(strict)["errors"][0]["code"] == "nothing_gradable"


def test_ai_helper_blocked_during_test_then_restored(auth, student, fake_ai=None, monkeypatch=None):
    test = make_test(student); c = auth(student)
    a = start(c, test).data
    r = c.post("/api/v1/ai/ask/", {"question": "capital?"}, format="json")
    assert r.status_code == 409 and r.json()["error"]["code"] == "attempt_in_progress"
    assert c.post("/api/v1/ai/explain-mcq/", {"question_text": "x", "options": {"A": "1", "B": "2"}}, format="json").status_code == 409
    c.post(f"{A}{a['id']}/submit/", {}, format="json")
    assert c.post("/api/v1/ai/ask/", {"question": "capital?"}, format="json").status_code != 409


def test_attempt_listing_and_filters(auth, student):
    t1, t2 = make_test(student), make_test(student)
    c = auth(student)
    a = start(c, t1).data; c.post(f"{A}{a['id']}/submit/", {}, format="json"); start(c, t2)
    assert c.get(A).data["count"] == 2
    assert c.get(A + "?status=in_progress").data["count"] == 1
    assert c.get(f"{A}?test={t1.pk}").data["count"] == 1
    assert c.get(f"{A}{a['id']}/questions/").json()["error"]["code"] == "already_submitted"      # no re-reading questions after submit


def test_requires_auth(client):
    assert client.get(A).status_code == 401 and client.post(A + "start/", {}, format="json").status_code == 401


def test_default_negative_marking_is_exactly_one_third_of_a_mark(auth, student):
    """Test created from a paper WITHOUT choosing negative marks: +1 each, -1/3 each, bilingual. 3 wrong = -1.00 exactly."""
    from apps.test_series import services as ts
    from apps.test_series.tests.conftest import make_paper
    from django.utils import timezone
    paper = make_paper(student, 6, answers=("A", "A", "A", "A", "A", "A"), answer_status="ai_suggested")
    test = ts.create_from_paper(student, paper, {"title": "Defaults", "duration_minutes": 30})
    test.publication_status, test.published_at = "published", timezone.now(); test.save()
    assert test.marks_per_question == 1 and test.negative_marks_per_question == Decimal("0.333333") and test.language == "both"
    assert test.allow_unverified_answers is True                       # AI-suggested answers are enough to take the test
    c = auth(student)
    a = start(c, test).data["id"]
    ids = tq_ids(test)
    answer(c, a, {ids[0]: "A", ids[1]: "A", ids[2]: "B", ids[3]: "B", ids[4]: "B"})            # 2 right, 3 wrong, 1 skipped
    res = c.post(f"{A}{a}/submit/", {}, format="json").data["result"]
    assert (res["correct_count"], res["incorrect_count"], res["unanswered_count"]) == (2, 3, 1)
    assert Decimal(res["score"]) == Decimal("1.00")                     # 2 - 3 * (1/3) = 1.00 (not 1.01 from rounding 1/3 to 0.33)
    from apps.results.models import QuestionResult
    wrong = QuestionResult.objects.filter(result__attempt_id=a, outcome="incorrect")
    assert wrong.count() == 3 and all(q.negative_marks == Decimal("0.333333") and q.marks_awarded == Decimal("-0.333333") for q in wrong)
