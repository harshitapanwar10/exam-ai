from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.questions.models import Question
from apps.questions.services import apply_answer
from apps.test_series.models import TestSeries

from .conftest import make_paper

pytestmark = pytest.mark.django_db
URL = "/api/v1/tests/"


def from_paper(c, paper, **kw):
    return c.post(URL + "from-paper/", {"paper": str(paper.pk), **kw}, format="json")


def test_from_paper_creates_ordered_test_with_marking(auth, student):
    paper = make_paper(student, 4)
    r = from_paper(auth(student), paper, title="Mock 1", duration_minutes=45, marks_per_question="2", negative_marks_per_question="0.5")
    assert r.status_code == 201, r.data
    assert r.data["question_count"] == 4 and Decimal(r.data["total_marks"]) == 8 and r.data["publication_status"] == "draft"
    d = auth(student).get(f"{URL}{r.data['id']}/").data
    assert [q["position"] for q in d["questions"]] == [1, 2, 3, 4]
    assert d["questions"][0]["question"]["text_en"] == "Question 1?" and Decimal(d["questions"][0]["negative_marks"]) == Decimal("0.5")


def test_from_paper_rules(auth, student, make_user):
    paper = make_paper(student, 2, status="processing")
    assert from_paper(auth(student), paper).json()["error"]["code"] == "paper_not_ready"
    paper.status = "awaiting_verification"; paper.save()
    assert from_paper(auth(make_user("student")), paper).status_code == 404
    paper.questions.update(is_duplicate=True)
    assert from_paper(auth(student), paper).json()["error"]["code"] == "no_questions"


def test_marking_validation(auth, student):
    paper = make_paper(student, 2)
    c = auth(student)
    assert from_paper(c, paper, negative_marks_per_question="-1").status_code == 400
    assert from_paper(c, paper, marks_per_question="0").status_code == 400
    r = c.post(URL, {"title": "t", "marks_per_question": "1", "negative_marks_per_question": "2"}, format="json")
    assert r.status_code == 400 and "negative_marks_per_question" in r.json()["error"]["details"]
    assert c.post(URL, {"title": "t", "duration_minutes": 0}, format="json").status_code == 400
    assert c.post(URL, {"title": "t", "retake_policy": "limited"}, format="json").status_code == 400
    bad_window = {"title": "t", "available_from": "2030-01-02T00:00:00Z", "available_until": "2030-01-01T00:00:00Z"}
    assert c.post(URL, bad_window, format="json").status_code == 400


def test_generate_from_bank_only_gradable_and_never_leaks_private(auth, student, make_user):
    mine = make_paper(student, 4, answers=("A", "B", None, "D"))
    other = make_paper(make_user("student"), 4, publication="private")
    public = make_paper(make_user("student"), 3, publication="published")
    c = auth(student)
    r = c.post(URL + "generate/", {"count": 50}, format="json")
    assert r.status_code == 201
    ids = {tq["question"]["id"] for tq in c.get(f"{URL}{r.data['id']}/").data["questions"]}
    allowed = set(map(str, list(mine.questions.exclude(answer__isnull=True).values_list("id", flat=True)) +
                      list(public.questions.exclude(answer__isnull=True).values_list("id", flat=True))))
    assert ids and ids <= allowed and not (ids & set(map(str, other.questions.values_list("id", flat=True))))
    assert r.data["available_questions"] == len(allowed) == 3 + 3


def test_generate_filters_and_empty(auth, student):
    make_paper(student, 3, answers=())
    assert auth(student).post(URL + "generate/", {"count": 5}, format="json").json()["error"]["code"] == "no_matching_questions"
    assert auth(student).post(URL + "generate/", {"count": 0}, format="json").status_code == 400


def test_set_questions_rules(auth, student, make_user):
    mine = make_paper(student, 3)
    other = make_paper(make_user("student"), 1)
    c = auth(student)
    t = c.post(URL, {"title": "manual"}, format="json").data
    qs = list(mine.questions.values_list("id", flat=True))
    r = c.put(f"{URL}{t['id']}/questions/", {"questions": [{"question": str(qs[0])}, {"question": str(qs[1]), "marks": "4", "negative_marks": "1"}]}, format="json")
    assert r.status_code == 200 and Decimal(r.data["total_marks"]) == 5
    assert c.put(f"{URL}{t['id']}/questions/", {"questions": []}, format="json").json()["error"]["code"] == "no_questions"
    assert c.put(f"{URL}{t['id']}/questions/", {"questions": [{"question": str(qs[0])}, {"question": str(qs[0])}]}, format="json").json()["error"]["code"] == "duplicate_question"
    foreign = other.questions.first().pk
    assert c.put(f"{URL}{t['id']}/questions/", {"questions": [{"question": str(foreign)}]}, format="json").json()["error"]["code"] == "question_unavailable"
    assert c.put(f"{URL}{t['id']}/questions/", {"questions": [{"question": str(qs[0]), "marks": "1", "negative_marks": "3"}]}, format="json").status_code == 400
    assert auth(make_user("student")).put(f"{URL}{t['id']}/questions/", {"questions": [{"question": str(qs[0])}]}, format="json").status_code == 404


def test_publish_private_with_warnings_and_blocking_errors(auth, student):
    c = auth(student)
    empty = c.post(URL, {"title": "e"}, format="json").data
    assert c.post(f"{URL}{empty['id']}/publish/").json()["error"]["code"] == "no_questions"
    paper = make_paper(student, 4, answers=("A", None, None, None))
    t = from_paper(c, paper).data
    v = c.get(f"{URL}{t['id']}/validate/").data
    assert v["summary"] == {"total": 4, "verified": 1, "unverified": 0, "void": 3} and len(v["issues"]) == 3 and not v["errors"]
    r = c.post(f"{URL}{t['id']}/publish/")
    assert r.status_code == 200 and r.data["test"]["publication_status"] == "published" and r.data["report"]["summary"]["void"] == 3
    assert c.post(f"{URL}{t['id']}/publish/").status_code == 409
    paper2 = make_paper(student, 2, answers=())
    t2 = from_paper(c, paper2).data
    assert c.post(f"{URL}{t2['id']}/publish/").json()["error"]["code"] == "nothing_gradable"


def test_unverified_ai_answers_policy(auth, student):
    c = auth(student)
    paper = make_paper(student, 2, answer_status="ai_suggested", answers=("A", "B"))
    t = from_paper(c, paper).data                                       # default allow_unverified_answers=True
    v = c.get(f"{URL}{t['id']}/validate/").data
    assert v["summary"]["unverified"] == 2 and not v["errors"]
    t2 = from_paper(c, paper, allow_unverified_answers=False).data
    assert c.get(f"{URL}{t2['id']}/validate/").data["errors"][0]["code"] == "nothing_gradable"


def test_public_publish_needs_approval_only_when_issues(auth, student, moderator, admin_user):
    c = auth(student)
    clean = from_paper(c, make_paper(student, 3)).data
    c.patch(f"{URL}{clean['id']}/", {"visibility": "public"}, format="json")
    assert c.post(f"{URL}{clean['id']}/publish/").data["test"]["publication_status"] == "published"
    messy = from_paper(c, make_paper(student, 3, answers=("A", None, None))).data
    c.patch(f"{URL}{messy['id']}/", {"visibility": "public"}, format="json")
    assert c.post(f"{URL}{messy['id']}/publish/").data["test"]["publication_status"] == "pending_approval"
    # pending test is hidden from other students, visible to moderators
    assert any(t["id"] == messy["id"] for t in auth(admin_user).get(URL + "?visibility=public").data["results"])
    assert c.patch(f"{URL}{messy['id']}/", {"visibility": "private"}, format="json").status_code == 409
    # staff publishing their own messy public test is not blocked
    t = from_paper(auth(admin_user), make_paper(admin_user, 2, answers=("A", None))).data
    auth(admin_user).patch(f"{URL}{t['id']}/", {"visibility": "public"}, format="json")
    assert auth(admin_user).post(f"{URL}{t['id']}/publish/").data["test"]["publication_status"] == "published"


def test_visibility_rules(auth, student, make_user):
    c = auth(student)
    priv = from_paper(c, make_paper(student, 2)).data
    pub = from_paper(c, make_paper(student, 2)).data
    c.patch(f"{URL}{pub['id']}/", {"visibility": "public"}, format="json"); c.post(f"{URL}{pub['id']}/publish/")
    draft_pub = from_paper(c, make_paper(student, 2)).data
    c.patch(f"{URL}{draft_pub['id']}/", {"visibility": "public"}, format="json")
    other = auth(make_user("student"))
    ids = {t["id"] for t in other.get(URL).data["results"]}
    assert ids == {pub["id"]}                                          # others see only published public tests
    assert other.get(f"{URL}{priv['id']}/").status_code == 404
    d = other.get(f"{URL}{pub['id']}/").data
    assert d["questions"] is None and d["is_owner"] is False           # no questions/answers for non-owners
    assert other.patch(f"{URL}{pub['id']}/", {"title": "hack"}, format="json").status_code == 403
    assert other.delete(f"{URL}{pub['id']}/").status_code == 403
    assert other.post(f"{URL}{pub['id']}/publish/").status_code == 403
    assert len(c.get(URL + "?mine=true").data["results"]) == 3


def test_lock_after_attempts_and_delete_rules(auth, student):
    c = auth(student)
    t = from_paper(c, make_paper(student, 2)).data
    TestSeries.objects.filter(pk=t["id"]).update(attempt_count=1)
    assert c.patch(f"{URL}{t['id']}/", {"duration_minutes": 5}, format="json").json()["error"]["code"] == "test_locked"
    assert c.patch(f"{URL}{t['id']}/", {"title": "renamed"}, format="json").status_code == 200
    assert c.put(f"{URL}{t['id']}/questions/", {"questions": [{"question": str(Question.objects.first().pk)}]}, format="json").json()["error"]["code"] == "test_locked"
    assert c.delete(f"{URL}{t['id']}/").json()["error"]["code"] == "test_has_attempts"
    TestSeries.objects.filter(pk=t["id"]).update(attempt_count=0)
    assert c.delete(f"{URL}{t['id']}/").status_code == 204


def test_marking_change_reapplies_to_questions(auth, student):
    c = auth(student)
    t = from_paper(c, make_paper(student, 3)).data
    r = c.patch(f"{URL}{t['id']}/", {"marks_per_question": "4", "negative_marks_per_question": "1"}, format="json")
    assert Decimal(r.data["total_marks"]) == 12
    assert {Decimal(q["negative_marks"]) for q in c.get(f"{URL}{t['id']}/").data["questions"]} == {Decimal("1")}


def test_unpublish_release_answers_and_bookmarks(auth, student, make_user):
    c = auth(student)
    t = from_paper(c, make_paper(student, 2)).data
    c.patch(f"{URL}{t['id']}/", {"answer_release_policy": "manual", "visibility": "public"}, format="json")
    c.post(f"{URL}{t['id']}/publish/")
    assert c.post(f"{URL}{t['id']}/release-answers/").data["answers_released_at"]
    auto = from_paper(c, make_paper(student, 2)).data
    assert c.post(f"{URL}{auto['id']}/release-answers/").json()["error"]["code"] == "not_manual"
    other = auth(make_user("student"))
    assert other.post(f"{URL}{t['id']}/bookmark/").data["is_bookmarked"] is True
    assert other.get(URL + "?bookmarked=true").data["count"] == 1
    assert other.get(f"{URL}{t['id']}/").data["is_bookmarked"] is True
    assert other.delete(f"{URL}{t['id']}/bookmark/").data["is_bookmarked"] is False
    assert c.post(f"{URL}{t['id']}/unpublish/").data["publication_status"] == "archived"
    assert other.get(f"{URL}{t['id']}/").status_code == 404
    assert c.post(f"{URL}{t['id']}/unpublish/").status_code == 409


def test_window_validation_blocks_publish(auth, student):
    c = auth(student)
    t = from_paper(c, make_paper(student, 2)).data
    past = (timezone.now() - timedelta(days=1)).isoformat()
    TestSeries.objects.filter(pk=t["id"]).update(available_until=past)
    assert c.post(f"{URL}{t['id']}/publish/").json()["error"]["code"] == "window_closed"


def test_moderation_service(auth, student, moderator, make_user):
    from apps.core.exceptions import Conflict, DomainError, Forbidden
    from apps.test_series import services
    c = auth(student)
    t = from_paper(c, make_paper(student, 3, answers=("A", None, None))).data
    c.patch(f"{URL}{t['id']}/", {"visibility": "public"}, format="json"); c.post(f"{URL}{t['id']}/publish/")
    test = TestSeries.objects.get(pk=t["id"])
    with pytest.raises(Forbidden):
        services.moderate(test, student, approve=True)
    with pytest.raises(DomainError):
        services.moderate(test, moderator, approve=False, note=" ")
    assert services.moderate(test, moderator, approve=True, note="ok").publication_status == "published"
    assert student.notifications.filter(type="test_moderated").exists()
    with pytest.raises(Conflict):
        services.moderate(test, moderator, approve=True)


def test_answer_release_policy_logic(student, make_user):
    from apps.test_series import services
    t = TestSeries.objects.create(created_by=student, title="x")
    other = make_user("student")
    assert services.answers_released(t, other)
    t.answer_release_policy = "after_window"; t.available_until = timezone.now() + timedelta(days=1)
    assert not services.answers_released(t, other) and services.answers_released(t, student)
    t.available_until = timezone.now() - timedelta(minutes=1)
    assert services.answers_released(t, other)
    t.answer_release_policy = "manual"
    assert not services.answers_released(t, other)
    t.answers_released_at = timezone.now()
    assert services.answers_released(t, other)


def test_requires_auth(client):
    assert client.get(URL).status_code == 401
    assert client.post(URL + "generate/", {}, format="json").status_code == 401
