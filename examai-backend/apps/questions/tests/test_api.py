import pytest

from apps.questions.models import AnswerReference, CorrectAnswer, Question, QuestionOption, SavedQuestion, WrongAnswerEntry
from apps.questions.services import apply_answer

pytestmark = pytest.mark.django_db
URL = "/api/v1/questions/"
OFFICIAL = {"source_title": "RPSC key", "source_url": "https://rpsc.rajasthan.gov.in/key.pdf"}


@pytest.fixture
def q(student):
    q = Question.objects.create(created_by=student, origin="manual", text_en="Capital of Rajasthan?", question_number=None)
    for l, t in zip("ABCD", ["Jaipur", "Jodhpur", "Kota", "Ajmer"]):
        QuestionOption.objects.create(question=q, label=l, text_en=t)
    return q


def test_list_filter_search_and_detail(auth, student, q):
    c = auth(student)
    assert c.get(URL).data["count"] == 1
    assert c.get(URL + "?search=Rajasthan").data["count"] == 1
    assert c.get(URL + "?search=zzzz").data["count"] == 0
    assert c.get(URL + "?is_duplicate=true").data["count"] == 0
    d = c.get(f"{URL}{q.pk}/").data
    assert [o["label"] for o in d["options"]] == list("ABCD") and d["answer"] is None


def test_patch_text_and_difficulty_but_not_protected_fields(auth, student, q):
    c = auth(student)
    r = c.patch(f"{URL}{q.pk}/", {"text_en": "Capital city of Rajasthan?", "difficulty": "easy", "origin": "paper",
                                  "is_duplicate": True, "verification_status": "verified"}, format="json")
    assert r.status_code == 400 and "verification_status" in r.json()["error"]["details"]      # student can't self-verify
    r = c.patch(f"{URL}{q.pk}/", {"text_en": "Capital city of Rajasthan?", "difficulty": "easy", "origin": "paper",
                                  "is_duplicate": True}, format="json")
    assert r.status_code == 200
    q.refresh_from_db()
    assert q.text_en.startswith("Capital city") and q.difficulty == "easy"
    assert q.origin == "manual" and q.is_duplicate is False            # read-only fields ignored


def test_clearing_text_flags_empty_question(auth, student, q):
    auth(student).patch(f"{URL}{q.pk}/", {"text_en": "", "text_hi": ""}, format="json")
    q.refresh_from_db()
    assert "empty_question" in q.flags and q.is_incomplete


def test_replace_options_rules(auth, student, q):
    c = auth(student)
    ok = [{"label": "A", "text_en": "Jaipur"}, {"label": "B", "text_en": "Udaipur"}, {"label": "C", "text_hi": "कोटा"}]
    assert c.put(f"{URL}{q.pk}/options/", {"options": ok}, format="json").status_code == 200
    assert q.options.count() == 3
    assert c.put(f"{URL}{q.pk}/options/", {"options": ok[:1]}, format="json").status_code == 400          # < 2
    dup = [{"label": "A", "text_en": "x"}, {"label": "A", "text_en": "y"}]
    assert c.put(f"{URL}{q.pk}/options/", {"options": dup}, format="json").json()["error"]["code"] == "duplicate_label"
    assert c.put(f"{URL}{q.pk}/options/", {"options": [{"label": "A"}, {"label": "B", "text_en": "b"}]}, format="json").status_code == 400
    assert c.put(f"{URL}{q.pk}/options/", {"options": [{"label": "Z", "text_en": "b"}]}, format="json").status_code == 400


def test_cannot_remove_the_correct_option(auth, student, q):
    c = auth(student)
    c.put(f"{URL}{q.pk}/answer/", {"correct_option": "D", "reason": "Ajmer"}, format="json")
    r = c.put(f"{URL}{q.pk}/options/", {"options": [{"label": "A", "text_en": "a"}, {"label": "B", "text_en": "b"}]}, format="json")
    assert r.status_code == 400 and r.json()["error"]["code"] == "answer_conflict"


def test_manual_answer_correction_and_history(auth, student, q):
    c = auth(student)
    assert c.put(f"{URL}{q.pk}/answer/", {"correct_option": "A"}, format="json").status_code == 400         # reason required
    assert c.put(f"{URL}{q.pk}/answer/", {"correct_option": "A", "reason": " "}, format="json").status_code == 400
    assert c.put(f"{URL}{q.pk}/answer/", {"correct_option": "Z", "reason": "x"}, format="json").status_code == 400
    r = c.put(f"{URL}{q.pk}/answer/", {"correct_option": "A", "reason": "Jaipur is the capital", "explanation": "Pink City"}, format="json")
    assert r.data["answer"]["correct_option"] == "A" and r.data["answer"]["verification_status"] == "corrected"
    c.put(f"{URL}{q.pk}/answer/", {"correct_option": "B", "reason": "changed my mind"}, format="json")
    h = c.get(f"{URL}{q.pk}/history/").data
    assert [x["new_option"] for x in h] == ["B", "A"] and h[0]["old_option"] == "A" and h[0]["changed_by"]


def test_option_not_on_question_rejected(auth, student, q):
    q.options.filter(label="D").delete()
    assert auth(student).put(f"{URL}{q.pk}/answer/", {"correct_option": "D", "reason": "x"}, format="json").status_code == 400


def test_verify_rules(auth, student, admin_user, moderator, q):
    apply_answer(q, option="A", status="ai_suggested", source="ai", change_type="ai_generated", confidence=0.99)
    body = {"status": "officially_verified", "references": [OFFICIAL]}
    assert auth(student).post(f"{URL}{q.pk}/verify/", body, format="json").status_code == 403
    adm = auth(admin_user)
    assert adm.post(f"{URL}{q.pk}/verify/", {"status": "officially_verified"}, format="json").status_code == 400       # no source
    assert adm.post(f"{URL}{q.pk}/verify/", {"status": "corrected", "references": [OFFICIAL]}, format="json").status_code == 400
    r = adm.post(f"{URL}{q.pk}/verify/", body, format="json")
    assert r.status_code == 200 and r.data["answer"]["verification_status"] == "officially_verified"
    assert r.data["references"][0]["is_official"] is True
    assert q.answer.ai_confidence_score == 0.99                            # confidence is kept but is not "verification"
    from apps.core.models import AdminActivityLog
    log = AdminActivityLog.objects.get(action="verify_answer")
    assert log.target_type == "question" and log.target_id == str(q.pk) and log.actor == admin_user


def test_verify_requires_existing_answer(auth, admin_user, q):
    r = auth(admin_user).post(f"{URL}{q.pk}/verify/", {"status": "source_supported", "references": [OFFICIAL]}, format="json")
    assert r.status_code == 400 and r.json()["error"]["code"] == "no_answer"


def test_dispute_and_moderator_permissions(auth, student, make_user, q):
    apply_answer(q, option="A", status="source_supported", source="ai", change_type="ai_generated")
    assert auth(student).post(f"{URL}{q.pk}/dispute/", {"reason": "wrong"}, format="json").status_code == 403
    mod_no = make_user("moderator", moderator_permissions=["review_papers"])
    assert auth(mod_no).post(f"{URL}{q.pk}/dispute/", {"reason": "wrong"}, format="json").status_code in (403, 404)
    mod = make_user("moderator", moderator_permissions=["verify_answers"])
    r = auth(mod).post(f"{URL}{q.pk}/dispute/", {"reason": "key says B"}, format="json")
    assert r.status_code == 200 and r.data["answer"]["verification_status"] == "disputed"
    assert auth(mod).post(f"{URL}{q.pk}/dispute/", {}, format="json").status_code == 400


def test_mark_duplicate_and_delete(auth, student, q):
    c = auth(student)
    assert c.post(f"{URL}{q.pk}/mark-duplicate/").data["is_duplicate"] is True
    assert c.post(f"{URL}{q.pk}/mark-duplicate/").data["is_duplicate"] is False
    assert c.delete(f"{URL}{q.pk}/").status_code == 204
    assert not Question.objects.filter(pk=q.pk).exists()


def test_answers_hidden_from_non_managers_in_public_contexts(auth, make_user, q):
    """A reader who cannot manage the question never sees its answer in the serializer."""
    from apps.questions.serializers import QuestionSerializer
    apply_answer(q, option="A", status="ai_suggested", source="ai", change_type="ai_generated")
    class R: user = make_user("student")
    assert QuestionSerializer(q, context={"request": R}).data["answer"] is None


def test_saved_questions(auth, student, make_user, q):
    c = auth(student)
    other_q = Question.objects.create(created_by=make_user("student"), origin="manual", text_en="x")
    r = c.post(URL + "saved/", {"question": str(q.pk), "note": "revise"}, format="json")
    assert r.status_code == 201
    assert c.post(URL + "saved/", {"question": str(q.pk)}, format="json").status_code == 200       # idempotent
    assert SavedQuestion.objects.count() == 1
    assert c.get(URL + "saved/").data["count"] == 1
    assert c.post(URL + "saved/", {"question": "not-a-uuid"}, format="json").status_code == 400
    other = auth(make_user("student"))
    assert other.get(URL + "saved/").data["count"] == 0
    assert other.delete(f"{URL}saved/{r.data['id']}/").status_code == 404
    assert c.delete(f"{URL}saved/{r.data['id']}/").status_code == 204


def test_wrong_answer_notebook_is_private_and_resolvable(auth, student, make_user, q):
    from django.utils import timezone
    e = WrongAnswerEntry.objects.create(user=student, question=q, last_selected_option="B", last_wrong_at=timezone.now())
    c = auth(student)
    assert c.get(URL + "wrong-answers/").data["count"] == 1
    assert auth(make_user("student")).get(URL + "wrong-answers/").data["count"] == 0
    assert auth(make_user("student")).patch(f"{URL}wrong-answers/{e.pk}/", {"resolved": True}, format="json").status_code == 404
    r = c.patch(f"{URL}wrong-answers/{e.pk}/", {"resolved": True, "times_wrong": 99}, format="json")
    e.refresh_from_db()
    assert r.status_code == 200 and e.resolved and e.times_wrong == 1
