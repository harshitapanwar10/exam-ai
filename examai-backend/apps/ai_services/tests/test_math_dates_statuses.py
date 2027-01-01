"""Safe maths, current-affairs date guard, new statuses, resource dashboard. All providers/search are SIMULATED."""
from datetime import date
from fractions import Fraction

import pytest

from apps.ai_services import datecheck, decision, mathcheck, providers
from apps.ai_services.models import AIJob
from apps.ai_services.providers import AIProviderError, AIResult
from apps.questions.models import CorrectAnswer, Question, QuestionOption
from apps.test_series.grading import usable_answer

from .conftest import answers_json
from .test_answer_key_flow import item, post
from .test_search import CITIES, JAIPUR, Web, q_with, retrieval  # noqa: F401

pytestmark = pytest.mark.django_db


# ------------------------------------------------------------------ safe evaluator
@pytest.mark.parametrize("expr,val", [("2+3*4", 14), ("(2+3)*4", 20), ("10/4", Fraction(5, 2)), ("2**10", 1024), ("sqrt(144)", 12), ("-3+5", 2), ("7%4", 3)])
def test_safe_eval_computes_exactly(expr, val):
    assert mathcheck.safe_eval(expr) == val


@pytest.mark.parametrize("bad", ["__import__('os').system('x')", "open('f')", "a+1", "2**999", "1/0", "[1]", "(1).real", "lambda:1", "9**9**9", "sqrt(-4)",
                                 "1+" * 100 + "1", "'a'*5", "", "x", "print(1)"])
def test_safe_eval_refuses_anything_that_is_not_plain_arithmetic(bad):
    with pytest.raises(ValueError):
        mathcheck.safe_eval(bad)


def mq(paper, text, options, n=1):
    q = Question.objects.create(paper=paper, question_number=n, text_en=text)
    for l, t in zip("ABCDE", options):
        QuestionOption.objects.create(question=q, label=l, text_en=t)
    return q


def test_expression_is_read_from_the_question_and_matched_to_exactly_one_option(paper):
    q = mq(paper, "Simplify: 12 + 15 × 3 − 8", ["49", "39", "57", "45"], 10)
    m = mathcheck.check(q)
    assert m["expression"] == "12 + 15 * 3 - 8" and m["value"] == "49" and m["option"] == "A" and m["source"] == "question"
    q2 = mq(paper, "What is 15% of 240?", ["24", "36", "48", "30"], 11)
    assert mathcheck.check(q2)["option"] == "B"
    q3 = mq(paper, "Find the square root of 196.", ["12", "13", "14", "16"], 12)
    assert mathcheck.check(q3)["option"] == "C"
    q4 = mq(paper, "Evaluate 3/4 + 1/4 ... 6 + 4", ["1,0", "10", "12", "9"], 13)
    assert mathcheck.check(q4) is not None
    q5 = mq(paper, "Cost is ₹ 1,200 and discount 25% of 1,200 is?", ["₹ 300", "₹ 250", "₹ 400", "₹ 120"], 14)
    assert mathcheck.check(q5)["option"] == "A"


def test_no_claim_when_nothing_matches_or_it_is_a_date_or_not_maths(paper):
    assert mathcheck.check(mq(paper, "Simplify: 2 + 2", ["5", "6", "7", "8"], 20))["option"] is None        # computed 4, no option equals it
    assert mathcheck.check(mq(paper, "The session 2024-25 began on 12-03-2024. Which month?", ["Jan", "Mar", "May", "Jul"], 21)) is None
    assert mathcheck.check(mq(paper, "Capital of Rajasthan?", ["Jaipur", "Kota", "Ajmer", "Alwar"], 22)) is None
    ambiguous = mq(paper, "What is 2 + 2?", ["4", "4.0", "5", "6"], 23)
    assert mathcheck.check(ambiguous)["option"] is None                                                    # two options equal: refuse to pick


def test_job_overrides_a_wrong_ai_answer_with_the_calculation(auth, student, paper, fake_ai, django_capture_on_commit_callbacks):
    paper.questions.all().delete()
    q = mq(paper, "Simplify: 12 + 15 × 3 − 8", ["49", "39", "57", "45"], 1)
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "B", calculation="12+15*3-8")]), [], "fake-1"))      # AI is wrong
    post(auth(student), paper, django_capture_on_commit_callbacks)
    a = q.answer
    assert a.correct_option == "A" and a.verification_status == "calculated" and a.is_trusted
    assert "AI chose B" in a.short_explanation and a.decision["math"]["source"] == "question" and a.decision["math"]["value"] == "49"
    assert usable_answer(Question.objects.get(pk=q.pk), False) is not None               # trusted for scoring


def test_ai_written_expression_never_upgrades_but_can_flag_a_contradiction(auth, student, paper, fake_ai, django_capture_on_commit_callbacks):
    paper.questions.all().delete()
    q = mq(paper, "A train covers a distance in some time. What is its speed?", ["30", "40", "50", "60"], 1)     # nothing extractable from the text
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "A", calculation="20*2")]), [], "fake-1"))              # AI's own sum gives 40 = option B
    post(auth(student), paper, django_capture_on_commit_callbacks)
    a = q.answer
    assert a.verification_status == "needs_manual_verification" and a.correct_option is None and "different option" in a.short_explanation
    q.answer.delete()
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "B", calculation="20*2")]), [], "fake-1"))              # consistent: stays a plain suggestion
    post(auth(student), paper, django_capture_on_commit_callbacks, force=True)
    assert Question.objects.get(pk=q.pk).answer.verification_status == "ai_suggested"


# ------------------------------------------------------------------ dates
def test_time_sensitivity_detection(paper):
    n = iter(range(100, 200))
    ts = lambda t: datecheck.time_sensitive(mq(paper, t, ["a", "b"], next(n)))
    assert ts("Who was recently appointed as the Governor of Rajasthan?") and ts("हाल ही में किसे नियुक्त किया गया?")
    assert ts(f"Which city hosted the Olympics in {__import__('datetime').date.today().year - 1}?") and not ts("Who founded the Indian National Congress?")
    assert not ts("Capital of Rajasthan?")


def test_assess_needs_a_recent_dated_supporting_source(paper):
    q = mq(paper, "Who was recently appointed chairman?", ["a", "b"], 31)
    sup = [{"url": "https://x.example/n", "title": "t", "sentence": "s"}]
    ok = datecheck.assess(q, sup, [{"url": "https://x.example/n", "date": "2026-11-01"}], today=date(2026, 12, 27))
    assert ok["ok"] and ok["source_dates"]
    old = datecheck.assess(q, sup, [{"url": "https://x.example/n", "date": "2019-01-01"}], today=date(2026, 12, 27))
    assert not old["ok"]
    undated = datecheck.assess(q, sup, [{"url": "https://x.example/n"}], today=date(2026, 12, 27))
    assert not undated["ok"] and "NOT marked verified" in undated["note"]
    assert datecheck.assess(mq(paper, "Capital of Rajasthan?", ["a", "b"], 32), sup, []) is None


def test_a_current_affairs_answer_with_an_undated_wikipedia_page_is_not_verified(auth, student, paper, fake_ai, monkeypatch, retrieval, django_capture_on_commit_callbacks):
    Web(monkeypatch, wiki={"Jaipur": JAIPUR})
    q = paper.questions.get(question_number=1)
    q.text_en = "Which city is recently declared the capital of Rajasthan?"
    q.save()
    q_with(paper, 1, CITIES)
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "A"), item(2), item(3)]), [], "fake-1"))
    post(auth(student), paper, django_capture_on_commit_callbacks)
    a = Question.objects.get(pk=q.pk).answer
    assert a.verification_status == "ai_suggested" and not a.question.references.exists()
    assert a.decision["date_check"]["ok"] is False


# ------------------------------------------------------------------ generation failed / summary
def test_failed_ai_call_marks_questions_generation_failed_and_retry_fixes_them(auth, student, paper, fake_ai, django_capture_on_commit_callbacks):
    state = {"fail": True}

    def script(pr, s):
        if state["fail"]:
            raise AIProviderError("boom", status=500)
        return AIResult(answers_json([item(i, "A") for i in (1, 2, 3)]), [], "fake-1")
    fake_ai(script)
    c = auth(student)
    r = post(c, paper, django_capture_on_commit_callbacks)
    assert r.status_code == 202
    assert AIJob.objects.get().status == "failed"
    assert set(paper.questions.values_list("answer__verification_status", flat=True)) == {"generation_failed"}
    s = c.get(f"/api/v1/ai/papers/{paper.pk}/answer-status/").json()["summary"]
    assert s["failed"] == 3
    AIJob.objects.all().update(status="completed")
    state["fail"] = False
    post(c, paper, django_capture_on_commit_callbacks, only_missing=True)
    assert set(paper.questions.values_list("answer__verification_status", flat=True)) == {"ai_suggested"}


# ------------------------------------------------------------------ resource dashboard
def test_resource_dashboard_numbers_and_resume(auth, admin_user, student, paper, fake_ai, django_capture_on_commit_callbacks):
    fake_ai(lambda pr, s: AIResult(answers_json([item(i, "A") for i in (1, 2, 3)]), [], "fake-1"))
    post(auth(student), paper, django_capture_on_commit_callbacks)
    decision.mark_exhausted("gemini")
    c = auth(admin_user)
    r = c.get("/api/v1/ai/engine/").json()["resources"]
    assert r["jobs_30d"] == {"completed": 1} and r["cache"]["answers_stored"] == 3 and r["cache"]["answers_with_option"] == 3
    assert r["quota"]["paused"]["gemini"] > 0 and r["quota"]["tavily"]["monthly_budget"] == 900
    assert r["ocr"]["papers_30d"] == 1 and r["storage"]["uploaded_bytes"] == 1 and r["failed_jobs"] == []
    assert auth(student).post("/api/v1/ai/engine/resume/gemini/").status_code == 403
    assert c.post("/api/v1/ai/engine/resume/gemini/").status_code == 200
    assert not decision.exhausted("gemini") and "gemini" not in c.get("/api/v1/ai/engine/").json()["resources"]["quota"]["paused"]


def test_final_status_labels_are_exposed_by_the_api(student, paper):
    labels = dict(CorrectAnswer.Status.choices)
    assert labels["calculated"] == "Verified by calculation" and labels["generation_failed"] == "Generation failed"
