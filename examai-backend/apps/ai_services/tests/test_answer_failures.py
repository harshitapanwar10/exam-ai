"""Answer generation must never leave a question silently 'pending': skipped items are retried alone, then reported with a reason.
NOTE: provider replies here are SIMULATED (shaped like Gemini's); no real Gemini/Wikipedia call is made by these tests."""
import pytest

from apps.ai_services import providers as p, search
from apps.ai_services.engine import validate_answers
from apps.ai_services.models import AIJob
from apps.ai_services.providers import AIResult
from apps.questions.models import CorrectAnswer, Question, QuestionOption
from apps.questions.parsing import parse_pages, split_script_runs

from .conftest import answers_json
from .test_answer_key_flow import item, post

pytestmark = pytest.mark.django_db


def test_question_skipped_by_the_ai_is_asked_again_alone(auth, student, paper, fake_ai, django_capture_on_commit_callbacks):
    def script(prompt, search_):
        if '"id": 3' in prompt or '"id": 2' in prompt:       # first (batch) call: the AI forgets question 3
            return AIResult(answers_json([item(1, "A"), item(2, "B")]), [], "fake-1")
        return AIResult(answers_json([item(1, "C")]), [], "fake-1")          # single retry: id is always 1
    fake_ai(script)
    post(auth(student), paper, django_capture_on_commit_callbacks)
    job = AIJob.objects.get()
    assert job.status == "completed" and job.processed == 3
    assert paper.questions.get(question_number=3).answer.correct_option == "C"


def test_question_still_missing_is_marked_failed_with_a_reason_not_pending(auth, student, paper, fake_ai, django_capture_on_commit_callbacks):
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "A"), item(2, "B")]) if "id\": 3" in pr else answers_json([]), [], "fake-1"))
    post(auth(student), paper, django_capture_on_commit_callbacks)
    a = paper.questions.get(question_number=3).answer
    assert a.verification_status == CorrectAnswer.Status.GENERATION_FAILED and a.correct_option in (None, "")
    assert "Retry missing" in a.short_explanation


def test_invalid_option_letter_gets_an_explicit_reason(paper):
    batch = [(1, paper.questions.get(question_number=1))]
    out = validate_answers({"answers": [{"id": 1, "answer": "Z", "confidence": 0.9}]}, batch)
    assert out[1]["answer"] is None and "does not exist" in out[1]["short"]
    out = validate_answers({"answers": [{"id": 1, "answer": None, "confidence": None}]}, batch)
    assert "not sure" in out[1]["short"]


def test_gemini_empty_reply_names_the_reason(monkeypatch):
    from .test_providers import Resp, patch_post
    patch_post(monkeypatch, Resp(200, {"candidates": [{"finishReason": "SAFETY", "content": {"parts": []}}]}))
    with pytest.raises(p.AIInvalidResponse) as e:
        p.GeminiProvider("k", "m").generate("s", "u")
    assert "safety" in str(e.value).lower()


def test_truncated_json_is_reported_as_cut_off():
    with pytest.raises(p.AIInvalidResponse) as e:
        p.extract_json('{"answers": [{"id": 1, "answer": "A"')
    assert "cut off" in str(e.value)


# ---------------- OCR / parsing with realistic bilingual MCQs
def _q(text):
    return parse_pages([(1, text, 0.8)]).questions


def test_hindi_and_english_in_one_option_cell_are_separated():
    q = _q("1. Largest district of Rajasthan by area? राजस्थान का सबसे बड़ा जिला?\n(A) जैसलमेर Jaisalmer (B) बीकानेर Bikaner (C) बाड़मेर Barmer (D) जोधपुर Jodhpur")[0]
    assert [(o.label, o.text_en, o.text_hi) for o in q.options] == [("A", "Jaisalmer", "जैसलमेर"), ("B", "Bikaner", "बीकानेर"), ("C", "Barmer", "बाड़मेर"), ("D", "Jodhpur", "जोधपुर")]
    assert q.text_en.startswith("Largest district") and q.text_hi.startswith("राजस्थान")


def test_inline_options_without_brackets_and_numeric_options_keep_every_question():
    qs = _q("4. चम्बल नदी का उद्गम स्थल है\nA. जानापाव B. अरावली C. सिरोही D. आबू\n5. Who wrote Arthashastra?\n1) Kautilya 2) Kalidas 3) Banabhatta 4) Vishakhadatta")
    assert [q.number for q in qs] == [4, 5]
    assert [o.label for o in qs[0].options] == list("ABCD") and [o.text_hi for o in qs[0].options][0] == "जानापाव"
    assert [o.text_en for o in qs[1].options] == ["Kautilya", "Kalidas", "Banabhatta", "Vishakhadatta"]


def test_numbers_and_tangled_text_are_not_split_or_lost():
    assert split_script_runs("1949 जयपुर") is None or "1949" in " ".join(split_script_runs("1949 जयपुर"))
    assert split_script_runs("उत्तर प्रदेश (UP) की राजधानी") is None


def test_search_evidence_matches_an_option_even_when_ocr_left_both_languages_in_one_cell(paper):
    q = paper.questions.get(question_number=1)
    q.options.filter(label="A").update(text_en="Jaipur जयपुर", text_hi="")
    q.options.exclude(label="A").update(text_en="other")
    docs = [{"url": "https://en.wikipedia.org/wiki/Rajasthan", "title": "Rajasthan", "text": "Jaipur is the capital of Rajasthan state.", "full": "Jaipur is the capital of Rajasthan state."}]
    assert search.find_support(q, "A", docs)
