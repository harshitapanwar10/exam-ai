from decimal import Decimal

import pytest

from apps.examinations.models import Examination
from apps.subjects.models import Subject, Topic
from apps.test_attempts.tests.conftest import make_test, tq_ids

pytestmark = pytest.mark.django_db
AN = "/api/v1/analytics/"
A = "/api/v1/attempts/"


def take(c, test, picks):
    a = c.post(A + "start/", {"test": str(test.pk)}, format="json").data
    ids = tq_ids(test)
    c.post(f"{A}{a['id']}/submit/", {"responses": [{"test_question": ids[i], "selected_option": o} for i, o in picks.items()]}, format="json")


def classify(test, exam, mapping):
    """mapping: position -> Topic"""
    for tq in test.test_questions.all():
        t = mapping.get(tq.position)
        if t:
            q = tq.question; q.subject, q.topic, q.examination = t.subject, t, exam; q.save()


def test_no_data_means_no_numbers(auth, student):
    c = auth(student)
    o = c.get(AN + "overview/").data
    assert o["has_data"] is False and o["tests_taken"] == 0 and o["average_percentage"] is None and o["questions"]["accuracy"] is None
    assert c.get(AN + "subjects/").data["results"] == [] and c.get(AN + "weak-topics/").data["results"] == []
    assert c.get(AN + "history/").data["results"] == []
    imp = c.get(AN + "improvement/").data
    assert imp["enough_data"] is False and imp["trend"] is None
    exam = Examination.objects.create(name="REET")
    assert c.get(f"{AN}readiness/?examination={exam.pk}").data["readiness_percent"] is None


def test_overview_subjects_topics_from_real_results(auth, student):
    exam = Examination.objects.create(name="RPSC")
    gk, math = Subject.objects.create(examination=exam, name="GK"), Subject.objects.create(examination=exam, name="Math")
    t_gk, t_alg = Topic.objects.create(subject=gk, name="History"), Topic.objects.create(subject=math, name="Algebra")
    test = make_test(student, n=4, marks="1", neg="0")
    classify(test, exam, {1: t_gk, 2: t_gk, 3: t_alg, 4: t_alg})
    c = auth(student)
    take(c, test, {0: "A", 1: "A", 2: "C"})                  # Q1 ok, Q2 wrong, Q3 ok, Q4 blank
    o = c.get(AN + "overview/").data
    assert o["tests_taken"] == 1 and o["questions"]["correct"] == 2 and o["questions"]["incorrect"] == 1 and o["questions"]["unanswered"] == 1
    assert o["questions"]["accuracy"] == 66.67 and o["average_percentage"] == 50.0
    subs = {r["subject_name"]: r for r in c.get(AN + "subjects/").data["results"]}
    assert subs["GK"]["correct"] == 1 and subs["GK"]["accuracy"] == 50.0 and subs["Math"]["accuracy"] == 100.0
    topics = c.get(f"{AN}topics/?subject={gk.pk}").data["results"]
    assert [t["topic_name"] for t in topics] == ["History"]
    assert c.get(f"{AN}overview/?examination={Examination.objects.create(name='Other').pk}").data["has_data"] is False


def test_weak_topics_need_enough_questions(auth, student):
    exam = Examination.objects.create(name="E")
    s = Subject.objects.create(examination=exam, name="S")
    weak, strong, tiny = (Topic.objects.create(subject=s, name=n) for n in ("Weak", "Strong", "Tiny"))
    test = make_test(student, n=4, answers=("A", "B", "C", "D"), marks="1", neg="0")
    classify(test, exam, {1: weak, 2: weak, 3: strong, 4: tiny})
    c = auth(student)
    for _ in range(3):
        take(c, test, {0: "B", 1: "A", 2: "C", 3: "A"})      # weak: 0/2, strong: 1/1, tiny: 0/1 (per attempt)
    res = c.get(AN + "weak-topics/").data["results"]
    assert [r["topic_name"] for r in res] == ["Weak", "Tiny"] or [r["topic_name"] for r in res] == ["Weak"]
    assert res[0]["topic_name"] == "Weak" and res[0]["accuracy"] == 0.0 and res[0]["attempted"] == 6
    assert all(r["attempted"] >= 5 for r in res)


def test_history_improvement_and_readiness(auth, student):
    exam = Examination.objects.create(name="RPSC")
    c = auth(student)
    tests = [make_test(student, n=4, marks="1", neg="0", examination=exam) for _ in range(5)]
    plans = [{0: "A"}, {0: "A"}, {0: "A", 1: "B"}, {0: "A", 1: "B", 2: "C"}, {0: "A", 1: "B", 2: "C", 3: "D"}]      # 25,25,50,75,100
    for t, p in zip(tests, plans):
        take(c, t, p)
    h = c.get(AN + "history/").data["results"]
    assert [float(x["percentage"]) for x in h] == [25.0, 25.0, 50.0, 75.0, 100.0]          # oldest -> newest
    assert float(c.get(AN + "history/?limit=2").data["results"][-1]["percentage"]) == 100.0 and len(c.get(AN + "history/?limit=2").data["results"]) == 2
    imp = c.get(AN + "improvement/").data
    assert imp["enough_data"] and imp["trend"] == "improving" and imp["change_points"] > 40
    r = c.get(f"{AN}readiness/?examination={exam.pk}").data
    assert r["readiness_percent"] == 55.0 and r["tests_used"] == 5 and "not a prediction" in r["reason"]
    assert c.get(AN + "readiness/").status_code == 400


def test_compare_with_other_participants(auth, student, make_user):
    test = make_test(student, visibility="public", marks="1", neg="0")
    me, a, b = make_user("student"), make_user("student"), make_user("student")
    take(auth(me), test, {0: "A"})
    d = auth(me).get(f"{AN}compare/?test={test.pk}").data
    assert d["average_percentage"] is None and d["participants"] == 1 and d["note"]
    take(auth(a), test, {0: "A", 1: "B"}); take(auth(b), test, {})
    d = auth(me).get(f"{AN}compare/?test={test.pk}").data
    assert d["participants"] == 3 and d["average_percentage"] == 25.0 and d["top_percentage"] == 50.0 and float(d["your_percentage"]) == 25.0
    assert auth(student).get(f"{AN}compare/?test={test.pk}").json()["error"]["code"] == "not_attempted"
    assert auth(me).get(AN + "compare/").status_code == 400


def test_analytics_are_per_user_and_authenticated(auth, student, make_user, client):
    test = make_test(student, marks="1", neg="0")
    take(auth(student), test, {0: "A"})
    assert auth(make_user("student")).get(AN + "overview/").data["has_data"] is False
    for p in ("overview", "subjects", "topics", "weak-topics", "history", "improvement", "compare", "readiness"):
        assert client.get(f"{AN}{p}/").status_code == 401
    assert auth(student).get(AN + "topics/?subject=nope").status_code == 404
    assert auth(student).get(AN + "overview/?examination=nope").status_code == 404
    assert auth(student).get(AN + "compare/?test=nope").status_code == 404
