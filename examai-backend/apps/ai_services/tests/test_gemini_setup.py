"""Gemini/production behaviour: clear key/model/limit errors, search fallback for free keys, connection test, safe job stops."""
import pytest

from apps.ai_services import providers as p
from apps.ai_services.models import AIJob
from apps.ai_services.providers import AIResult
from apps.questions.models import CorrectAnswer

from .conftest import FakeProvider, answers_json
from .test_providers import Resp, patch_post
from .test_answer_key_flow import GEN, item, post

pytestmark = pytest.mark.django_db
GEMINI_OK = {"candidates": [{"content": {"parts": [{"text": '{"answers": []}'}]}}]}


# ---------------- error classification (the messages a beginner will actually see)
def test_wrong_api_key_is_reported_as_a_key_problem(monkeypatch):
    patch_post(monkeypatch, Resp(400, text='{"error":{"message":"API key not valid. Please pass a valid API key.","status":"INVALID_ARGUMENT"}}'))
    with pytest.raises(p.AIKeyError) as e:
        p.GeminiProvider("bad").generate("s", "u")
    assert "AI_API_KEY" in str(e.value) and "bad" not in str(e.value)


def test_unknown_model_is_reported_as_a_model_problem(monkeypatch):
    patch_post(monkeypatch, Resp(404, text='{"error":{"message":"models/nope is not found"}}'))
    with pytest.raises(p.AIModelError) as e:
        p.GeminiProvider("k", "nope").generate("s", "u")
    assert "AI_MODEL" in str(e.value)


def test_rate_limit_is_retried_then_reported_clearly(monkeypatch):
    calls = patch_post(monkeypatch, *[Resp(429, text='{"error":{"details":[{"retryDelay":"3s"}]}}')] * 3)
    with pytest.raises(p.AIRateLimitError):
        p.GeminiProvider("k").generate("s", "u")
    assert len(calls) == 3


def test_rate_limit_then_success_recovers(monkeypatch):
    patch_post(monkeypatch, Resp(429, text="slow down"), Resp(200, GEMINI_OK))
    assert p.GeminiProvider("k").generate("s", "u").text


def test_retry_delay_is_read_from_the_provider_message():
    assert p.BaseProvider._retry_delay('{"retryDelay": "12s"}') == 13
    assert p.BaseProvider._retry_delay("Please retry in 4.5s.") == 5.5
    assert p.BaseProvider._retry_delay("nothing") is None


# ---------------- search refused by the plan -> honest fallback, not a failed job
def test_search_refused_falls_back_to_plain_answers_labelled_unverified(auth, student, paper, fake_ai, django_capture_on_commit_callbacks):
    def script(prompt, search):
        if search:
            raise p.AIProviderError("AI provider error 403: grounding not available", status=403)
        return AIResult(answers_json([item(1, "A", source_urls=["https://example.org/x"]), item(2), item(3)]), [], "fake-1")
    fake_ai(script)
    r = post(auth(student), paper, django_capture_on_commit_callbacks)
    assert r.status_code == 202
    job = AIJob.objects.get()
    assert job.status == "completed" and job.processed == 3
    assert "Internet search was not available" in job.error
    for q in paper.questions.all():
        assert q.answer.verification_status == CorrectAnswer.Status.AI_SUGGESTED     # never "source supported"
        assert not q.references.exists()                                              # no invented links
    assert [c["search"] for c in FakeProvider.calls] == [True, False]                  # one search attempt only, then plain


def test_search_is_not_retried_for_every_batch(auth, student, paper, fake_ai, settings, django_capture_on_commit_callbacks):
    settings.AI_ANSWER_BATCH_SIZE = 1
    fake_ai(lambda pr, s: (_ for _ in ()).throw(p.AIProviderError("no search", status=400)) if s else AIResult(answers_json([item(1)]), [], "fake-1"))
    post(auth(student), paper, django_capture_on_commit_callbacks)
    assert sum(1 for c in FakeProvider.calls if c["search"]) == 1                      # saves the small free daily quota


# ---------------- failures stop the job sensibly
def test_invalid_key_fails_the_job_with_a_clear_message(auth, student, paper, fake_ai, django_capture_on_commit_callbacks):
    fake_ai(lambda pr, s: (_ for _ in ()).throw(p.AIKeyError("The AI provider rejected the API key.")))
    post(auth(student), paper, django_capture_on_commit_callbacks)
    job = AIJob.objects.get()
    assert job.status == "failed" and "API key" in job.error and len(FakeProvider.calls) == 1


def test_rate_limit_stops_the_job_keeps_finished_answers_and_retry_finishes_the_rest(auth, student, paper, fake_ai, settings, django_capture_on_commit_callbacks):
    settings.AI_ANSWER_BATCH_SIZE = 1
    state = {"n": 0}

    def script(prompt, search):
        state["n"] += 1
        if state["n"] == 1:
            return AIResult(answers_json([item(1, "B")]), [], "fake-1")
        raise p.AIRateLimitError("limit reached", status=429)
    fake_ai(script)
    c = auth(student)
    post(c, paper, django_capture_on_commit_callbacks)
    job = AIJob.objects.get()
    assert job.status == "completed" and job.processed == 1 and job.failed_batches == 1 and "limit" in job.error
    assert state["n"] == 3                                                              # batch 2 (search + plain) failed; batch 3 never tried
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "C"), item(2, "C")]), [], "fake-1"))
    post(c, paper, django_capture_on_commit_callbacks, only_missing=True)
    assert paper.questions.get(question_number=1).answer.correct_option == "B"          # kept
    assert paper.questions.get(question_number=3).answer is not None or paper.questions.get(question_number=2).answer is not None


def test_unsure_questions_are_marked_for_manual_check_not_guessed(auth, student, paper, fake_ai, django_capture_on_commit_callbacks):
    fake_ai(lambda pr, s: AIResult(answers_json([item(1), {"id": 2, "answer": None, "needs_manual": True}, item(3, "Z")]), [], "fake-1"))
    post(auth(student), paper, django_capture_on_commit_callbacks)
    q2, q3 = paper.questions.get(question_number=2), paper.questions.get(question_number=3)
    assert not q2.answer.correct_option and q2.answer.verification_status == CorrectAnswer.Status.NEEDS_MANUAL
    assert not q3.answer.correct_option                                                  # "Z" is not an option -> no answer invented


# ---------------- connection test
def _gemini_models(monkeypatch, status=200, names=("models/gemini-2.5-flash", "models/gemini-flash-lite-latest")):
    body = {"models": [{"name": n, "supportedGenerationMethods": ["generateContent"]} for n in names]}
    monkeypatch.setattr(p.requests, "get", lambda url, headers=None, timeout=None: Resp(status, body if status == 200 else None,
                                                                                         text="" if status == 200 else "API key not valid"))


def test_connection_test_ok_and_never_returns_the_key(auth, admin_user, settings, monkeypatch):
    adm = auth(admin_user)
    settings.AI_API_KEY, settings.AI_PROVIDER, settings.AI_MODEL = "SECRET-KEY-123", "gemini", "gemini-2.5-flash"
    _gemini_models(monkeypatch)
    r = adm.post("/api/v1/ai/test-connection/")
    assert r.status_code == 200 and r.json()["ok"] is True and "SECRET-KEY-123" not in r.content.decode()


def test_connection_test_wrong_key_and_wrong_model_and_missing_key(auth, admin_user, settings, monkeypatch):
    adm = auth(admin_user)
    settings.AI_API_KEY, settings.AI_PROVIDER, settings.AI_MODEL = "bad", "gemini", ""
    _gemini_models(monkeypatch, status=400)
    assert adm.post("/api/v1/ai/test-connection/").json()["code"] == "ai_key_invalid"
    settings.AI_MODEL = "gemini-9000"
    _gemini_models(monkeypatch)
    j = adm.post("/api/v1/ai/test-connection/").json()
    assert j["code"] == "ai_model_invalid" and "gemini-2.5-flash" in j["message"]
    settings.AI_API_KEY = ""
    assert adm.post("/api/v1/ai/test-connection/").json()["code"] == "ai_not_configured"


def test_connection_test_is_admin_only(auth, student):
    assert auth(student).post("/api/v1/ai/test-connection/").status_code == 403


def test_health_reports_whether_the_key_is_set_without_showing_it(client, settings):
    settings.AI_API_KEY = ""
    j = client.get("/api/v1/health/").json()
    assert j["optional_services"]["ai_answers"].startswith("not_configured")
    settings.AI_API_KEY = "x"
    assert client.get("/api/v1/health/").json()["optional_services"]["ai_answers"] == "configured"


def test_pasted_key_with_spaces_and_quotes_is_cleaned(monkeypatch):
    import importlib, os
    monkeypatch.setenv("AI_API_KEY", '  "AIzaSy abc\n"  ')
    monkeypatch.setenv("AI_MODEL", " models/gemini-2.5-flash ")
    monkeypatch.setenv("AI_PROVIDER", " Gemini ")
    import config.settings.base as base_mod
    m = importlib.reload(base_mod)
    try:
        assert (m.AI_API_KEY, m.AI_MODEL, m.AI_PROVIDER) == ("AIzaSyabc", "gemini-2.5-flash", "gemini")
    finally:
        monkeypatch.undo(); importlib.reload(base_mod)
