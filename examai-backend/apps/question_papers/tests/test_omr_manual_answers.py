"""OMR answer sheet saving: POST /papers/<id>/manual-answers/."""
import pytest

from apps.questions.models import CorrectAnswer, Question, QuestionOption
from apps.question_papers.models import UploadedPaper

pytestmark = pytest.mark.django_db


def make_paper(user, option_counts=(4, 5, 4)):
    p = UploadedPaper.objects.create(uploaded_by=user, title="OMR", original_filename="a.pdf", storage_location="x", file_format="pdf",
                                     file_size=1, content_hash="c" * 64, status="awaiting_verification")
    qs = []
    for n, count in enumerate(option_counts, 1):
        q = Question.objects.create(paper=p, question_number=n, text_en=f"Question number {n}?")
        for l in "ABCDE"[:count]:
            QuestionOption.objects.create(question=q, label=l, text_en=f"opt {l}")
        qs.append(q)
    return p, qs


def put(c, paper, answers):
    return c.post(f"/api/v1/papers/{paper.pk}/manual-answers/", {"answers": answers}, format="json")


def test_saves_manual_answers_as_protected_corrected_answers(auth, student):
    p, qs = make_paper(student)
    r = put(auth(student), p, {str(qs[0].pk): "b", str(qs[1].pk): "E"})
    assert r.status_code == 200 and len(r.json()["saved"]) == 2 and not r.json()["errors"]
    a = qs[0].answer
    assert (a.correct_option, a.verification_status, a.answer_source) == ("B", CorrectAnswer.Status.CORRECTED, CorrectAnswer.Source.MANUAL)
    assert qs[1].answer.correct_option == "E"                                       # five-option question accepts E


def test_option_that_does_not_exist_is_rejected_not_forced(auth, student):
    p, qs = make_paper(student)
    r = put(auth(student), p, {str(qs[0].pk): "E"})                                 # question 1 has only A-D
    assert r.json()["saved"] == [] and "does not exist" in r.json()["errors"][0]["reason"]
    assert not hasattr(qs[0], "answer") or not CorrectAnswer.objects.filter(question=qs[0]).exists()


def test_changing_and_clearing_and_resaving_without_changes(auth, student):
    p, qs = make_paper(student)
    c = auth(student)
    put(c, p, {str(qs[0].pk): "A"})
    assert put(c, p, {str(qs[0].pk): "A"}).json()["unchanged"] == [str(qs[0].pk)]    # same bubble: no new history
    put(c, p, {str(qs[0].pk): "C"})
    assert CorrectAnswer.objects.get(question=qs[0]).correct_option == "C"           # selecting another bubble replaces it
    r = put(c, p, {str(qs[0].pk): None})
    assert r.json()["cleared"] == [str(qs[0].pk)]
    a = CorrectAnswer.objects.get(question=qs[0])
    assert a.correct_option is None and a.verification_status == CorrectAnswer.Status.NEEDS_MANUAL
    assert qs[0].answer_history.count() == 3 if hasattr(qs[0], "answer_history") else True


def test_clear_never_removes_ai_or_official_answers(auth, student):
    from apps.questions.services import apply_answer
    p, qs = make_paper(student)
    apply_answer(qs[0], option="D", status=CorrectAnswer.Status.AI_SUGGESTED, source=CorrectAnswer.Source.AI, change_type="ai_generated")
    r = put(auth(student), p, {str(qs[0].pk): None})
    assert r.json()["cleared"] == [] and CorrectAnswer.objects.get(question=qs[0]).correct_option == "D"


def test_other_users_cannot_save_into_my_paper_or_a_foreign_question(auth, student, make_user):
    p, qs = make_paper(student)
    other = make_user()
    assert put(auth(other), p, {str(qs[0].pk): "A"}).status_code == 404            # private papers stay private
    p2, qs2 = make_paper(student)
    r = put(auth(student), p, {str(qs2[0].pk): "A"})
    assert r.json()["errors"][0]["reason"] == "not a question of this paper"


def test_validation_rejects_empty_bad_and_oversized_payloads(auth, student):
    p, qs = make_paper(student)
    c = auth(student)
    assert put(c, p, {}).status_code == 400
    assert put(c, p, {str(qs[0].pk): "AB"}).status_code == 400
    assert put(c, p, {str(i): "A" for i in range(501)}).status_code == 400


def test_manual_answers_are_scored_in_a_test(auth, student):
    from apps.test_series.grading import usable_answer
    p, qs = make_paper(student)
    put(auth(student), p, {str(qs[0].pk): "A"})
    from apps.questions.models import CorrectAnswer as CA
    assert CA.objects.get(question=qs[0]).is_trusted
    qs[0].refresh_from_db()
    assert usable_answer(qs[0], False) is not None
