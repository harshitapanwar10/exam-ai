import threading
from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import connection
from django.utils import timezone

from apps.questions.services import apply_answer
from apps.results.models import QuestionResult, TestResult
from apps.test_attempts import services as att
from apps.test_attempts.tests.conftest import make_test, tq_ids

pytestmark = pytest.mark.django_db
R = "/api/v1/results/"
A = "/api/v1/attempts/"


def take(user, test, picks, auth):
    c = auth(user)
    a = c.post(A + "start/", {"test": str(test.pk)}, format="json").data
    ids = tq_ids(test)
    body = {"responses": [{"test_question": ids[i], "selected_option": o} for i, o in picks.items()]}
    r = c.post(f"{A}{a['id']}/submit/", body, format="json")
    return a["id"], r


def test_result_summary_and_history(auth, student):
    test = make_test(student)
    aid, _ = take(student, test, {0: "A", 1: "A"}, auth)
    c = auth(student)
    d = c.get(f"{R}{aid}/").data
    assert Decimal(d["score"]) == 3 and d["correct_count"] == 1 and d["incorrect_count"] == 1 and d["unanswered_count"] == 2
    assert d["answers_released"] is True and len(d["questions"]) == 4
    assert d["questions"][0]["outcome"] == "correct" and d["questions"][1]["correct_option"] == "B"
    assert d["subject_breakdown"][0]["subject"] == "Unclassified"
    assert d["standing"] == {"rank": None, "participants": 0, "percentile": None}      # creator is never ranked; no fake rank
    assert c.get(R).data["count"] == 1 and c.get(f"{R}?test={test.pk}").data["count"] == 1


def test_results_private_to_owner(auth, student, make_user):
    test = make_test(student, visibility="public")
    aid, _ = take(student, test, {0: "A"}, auth)
    other = auth(make_user("student"))
    assert other.get(f"{R}{aid}/").status_code == 404 and other.get(f"{R}{aid}/solutions/").status_code == 404
    assert other.get(R).data["count"] == 0
    assert other.post(f"{R}{aid}/rescore/").status_code == 404


def test_answer_release_policies_gate_details(auth, student, make_user):
    taker = make_user("student")
    test = make_test(student, visibility="public", answer_release_policy="manual")
    aid, _ = take(taker, test, {0: "A"}, auth)
    c = auth(taker)
    d = c.get(f"{R}{aid}/").data
    assert d["answers_released"] is False and d["questions"] is None and d["score"]           # score yes, keys no
    s = c.get(f"{R}{aid}/solutions/")
    assert s.status_code == 409 and s.json()["error"]["code"] == "answers_not_released"
    assert "correct_option" not in str(c.get(f"{R}{aid}/").data["subject_breakdown"])
    auth(student).post(f"/api/v1/tests/{test.pk}/release-answers/")
    s = c.get(f"{R}{aid}/solutions/")
    assert s.status_code == 200 and s.data["solutions"][0]["correct_option"] == "A" and len(s.data["solutions"]) == 4


def test_solutions_content(auth, student):
    test = make_test(student)
    q = test.test_questions.first().question
    apply_answer(q, option="A", status="officially_verified" if False else "source_supported", source="manual",
                 change_type="manual_correction", explanation="Because Jaipur.")
    aid, _ = take(student, test, {0: "B"}, auth)
    s = auth(student).get(f"{R}{aid}/solutions/").data["solutions"][0]
    assert s["selected_option"] == "B" and s["correct_option"] == "A" and s["outcome"] == "incorrect"
    assert s["explanation"] == "Because Jaipur." and s["answer_status"] == "source_supported" and len(s["options"]) == 4


def test_standing_rank_percentile_excludes_creator_and_retakes(auth, student, make_user):
    test = make_test(student, visibility="public")
    users = [make_user("student") for _ in range(3)]
    take(student, test, {0: "A", 1: "B", 2: "C", 3: "D"}, auth)                        # creator's perfect score is not ranked
    ids = {}
    for u, picks in zip(users, [{0: "A"}, {0: "A", 1: "B"}, {}]):
        ids[u.pk] = take(u, test, picks, auth)[0]
    st = lambda u: auth(u).get(f"{R}{ids[u.pk]}/").data["standing"]
    assert st(users[1]) == {"rank": 1, "participants": 3, "percentile": 100.0}
    assert st(users[0])["rank"] == 2 and st(users[0])["percentile"] == 50.0
    assert st(users[2])["rank"] == 3 and st(users[2])["percentile"] == 0.0
    a2, _ = take(users[2], test, {0: "A", 1: "B", 2: "C", 3: "D"}, auth)                # a retake cannot jump the ranking
    assert auth(users[2]).get(f"{R}{a2}/").data["standing"]["rank"] is None
    assert st(users[2])["rank"] == 3


def test_rescore_after_answer_correction(auth, student, make_user, moderator):
    test = make_test(student, visibility="public")
    taker = make_user("student")
    aid, _ = take(taker, test, {0: "A", 1: "A"}, auth)                                  # Q1 right, Q2 wrong
    res = TestResult.objects.get(attempt_id=aid)
    assert res.score == 3
    q2 = test.test_questions.get(position=2).question
    apply_answer(q2, option="A", status="corrected", source="manual", change_type="manual_correction", user=moderator, reason="key was wrong")
    assert TestResult.objects.get(attempt_id=aid).score == 3                            # nothing changes silently
    assert auth(make_user("student")).post(f"{R}{aid}/rescore/").status_code == 404
    r = auth(moderator).post(f"{R}{aid}/rescore/")
    assert r.status_code == 200 and Decimal(r.data["score"]) == 8 and r.data["version"] == 2 and r.data["rescored_at"]
    assert QuestionResult.objects.filter(result=res).count() == 4
    assert taker.notifications.filter(title="Your result was updated").exists()
    assert auth(student).post(f"{R}{aid}/rescore/").status_code == 200                 # test creator may rescore too


def test_disputed_answer_voids_question_on_rescore(auth, student, make_user, moderator):
    test = make_test(student, visibility="public")
    taker = make_user("student")
    aid, _ = take(taker, test, {0: "A", 1: "A"}, auth)
    from apps.questions.services import dispute_answer
    dispute_answer(test.test_questions.get(position=2).question, user=moderator, reason="ambiguous")
    r = auth(moderator).post(f"{R}{aid}/rescore/").data
    assert r["void_count"] == 1 and r["incorrect_count"] == 0 and Decimal(r["score"]) == 4 and Decimal(r["max_score"]) == 12


def test_scoring_is_idempotent(student):
    test = make_test(student)
    from django.utils import timezone as tz
    now = tz.now()
    from apps.test_attempts.models import TestAttempt
    a = TestAttempt.objects.create(test=test, user=student, attempt_number=1, started_at=now, deadline_at=now + timedelta(hours=1),
                                   status="submitted", submitted_at=now)
    from apps.results.services import score_attempt
    r1, r2 = score_attempt(a), score_attempt(a)
    assert r1.pk == r2.pk and TestResult.objects.count() == 1 and QuestionResult.objects.count() == 4


def test_wrong_notebook_counts_repeated_mistakes(auth, student):
    test = make_test(student)
    take(student, test, {0: "B"}, auth); take(student, test, {0: "C"}, auth)
    c = auth(student)
    e = c.get("/api/v1/questions/wrong-answers/").data["results"]
    assert len(e) == 1 and e[0]["times_wrong"] == 2


@pytest.mark.django_db(transaction=True)
def test_concurrent_submit_scores_exactly_once(student, django_user_model):
    from rest_framework.test import APIClient
    from rest_framework_simplejwt.tokens import AccessToken
    test = make_test(student)
    attempt, _ = att.start_attempt(student, test.pk)
    token = str(AccessToken.for_user(student))
    codes, barrier = [], threading.Barrier(4)

    def hit():
        c = APIClient(); c.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        barrier.wait()
        codes.append(c.post(f"{A}{attempt.pk}/submit/", {}, format="json").status_code)
        connection.close()

    ts = [threading.Thread(target=hit) for _ in range(4)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert sorted(codes) == [200, 409, 409, 409], codes
    assert TestResult.objects.filter(attempt=attempt).count() == 1


@pytest.mark.django_db(transaction=True)
def test_concurrent_start_creates_one_attempt(student):
    from rest_framework.test import APIClient
    from rest_framework_simplejwt.tokens import AccessToken
    test = make_test(student)
    token = str(AccessToken.for_user(student))
    out, barrier = [], threading.Barrier(4)

    def hit():
        c = APIClient(); c.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        barrier.wait()
        out.append(c.post(A + "start/", {"test": str(test.pk)}, format="json").data["id"])
        connection.close()

    ts = [threading.Thread(target=hit) for _ in range(4)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert len(set(out)) == 1
    test.refresh_from_db()
    assert test.attempt_count == 1


# ---- notebook / saved-question API used by the web and mobile apps -------------------------------------------
Q = "/api/v1/questions/"


def test_solutions_include_question_id_for_saving(auth, student):
    test = make_test(student)
    aid, _ = take(student, test, {0: "A"}, auth)
    sol = auth(student).get(f"{R}{aid}/solutions/").data["solutions"]
    assert all(s["question"] for s in sol)


def test_wrong_notebook_has_question_detail_and_resolved_filter(auth, student):
    test = make_test(student)
    aid, _ = take(student, test, {1: "A"}, auth)                      # Q2 wrong (correct is B)
    c = auth(student)
    rows = c.get(Q + "wrong-answers/").data["results"]
    assert len(rows) == 1 and rows[0]["detail"]["text_en"] and len(rows[0]["detail"]["options"]) >= 2
    assert rows[0]["detail"]["answer_released"] is True and rows[0]["detail"]["correct_option"] == "B"
    assert c.get(Q + "wrong-answers/?resolved=true").data["count"] == 0
    assert c.patch(f"{Q}wrong-answers/{rows[0]['id']}/", {"resolved": True}, format="json").status_code == 200
    assert c.get(Q + "wrong-answers/?resolved=true").data["count"] == 1 and c.get(Q + "wrong-answers/?resolved=false").data["count"] == 0


def test_notebook_hides_correct_answer_until_released(auth, student, make_user):
    test = make_test(student, visibility="public")
    test.answer_release_policy = "manual"
    test.save(update_fields=["answer_release_policy"])
    taker = make_user("student")
    aid, _ = take(taker, test, {1: "A"}, auth)
    row = auth(taker).get(Q + "wrong-answers/").data["results"][0]
    assert row["detail"]["answer_released"] is False and row["detail"]["correct_option"] is None and not row["detail"]["explanation"]


def test_saved_questions_need_access_and_are_private(auth, student, make_user):
    test = make_test(student)
    qid = str(test.questions.first().question_id) if hasattr(test, "questions") else None
    from apps.test_series.models import TestQuestion
    qid = str(TestQuestion.objects.filter(test=test).first().question_id)
    stranger = auth(make_user("student"))
    assert stranger.post(Q + "saved/", {"question": qid}, format="json").status_code == 400      # cannot save what you can't see
    owner = auth(student)
    r = owner.post(Q + "saved/", {"question": qid}, format="json")
    assert r.status_code == 201 and r.data["detail"]["text_en"]
    assert stranger.get(Q + "saved/").data["count"] == 0 and owner.get(Q + "saved/").data["count"] == 1
