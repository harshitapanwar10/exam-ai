"""Gemini/production behaviour: clear key/model/limit errors, search fallback for free keys, connection test, safe job stops."""
import pytest
import requests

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


# ---------------- connection test (now does a REAL generateContent request after listing the key's models)
def _gemini_models(monkeypatch, status=200, names=("models/gemini-3.8-flash", "models/gemini-3.5-flash-lite")):
    body = {"models": [{"name": n, "supportedGenerationMethods": ["generateContent"]} for n in names]}
    monkeypatch.setattr(p.requests, "get", lambda url, headers=None, timeout=None: Resp(status, body if status == 200 else None,
                                                                                         text="" if status == 200 else "API key not valid"))


def test_connection_test_ok_sends_a_real_request_and_never_returns_the_key(auth, admin_user, settings, monkeypatch):
    adm = auth(admin_user)
    settings.AI_API_KEY, settings.AI_PROVIDER, settings.AI_MODEL = "SECRET-KEY-123", "gemini", ""
    _gemini_models(monkeypatch)
    calls = patch_post(monkeypatch, Resp(200, GEMINI_OK), Resp(200, GEMINI_OK))
    r = adm.post("/api/v1/ai/test-connection/")
    j = r.json()
    assert r.status_code == 200 and j["ok"] is True and "SECRET-KEY-123" not in r.content.decode()
    assert calls[0]["url"].endswith("/models/gemini-3.5-flash-lite:generateContent") and "tools" not in calls[0]["json"]   # a real request was made
    assert "tools" in calls[1]["json"] and j["google_search"]["available"] is True                            # then the Google Search probe
    assert j["model"] == "gemini-3.5-flash-lite"


def test_connection_test_wrong_key_and_wrong_model_and_missing_key(auth, admin_user, settings, monkeypatch):
    adm = auth(admin_user)
    settings.AI_API_KEY, settings.AI_PROVIDER, settings.AI_MODEL = "bad", "gemini", ""
    _gemini_models(monkeypatch, status=400)
    assert adm.post("/api/v1/ai/test-connection/").json()["code"] == "ai_key_invalid"
    settings.AI_MODEL = "gemini-9000"
    _gemini_models(monkeypatch)
    j = adm.post("/api/v1/ai/test-connection/").json()
    assert j["code"] == "ai_model_invalid" and "gemini-3.5-flash-lite" in j["message"] and "Delete AI_MODEL" in j["message"]
    settings.AI_API_KEY = ""
    assert adm.post("/api/v1/ai/test-connection/").json()["code"] == "ai_not_configured"


def test_connection_test_reports_quota_and_network_problems_clearly(auth, admin_user, settings, monkeypatch):
    adm = auth(admin_user)
    settings.AI_API_KEY, settings.AI_PROVIDER, settings.AI_MODEL = "k", "gemini", ""
    _gemini_models(monkeypatch)
    patch_post(monkeypatch, Resp(429, text="quota"))
    assert adm.post("/api/v1/ai/test-connection/").json()["code"] == "ai_rate_limited"
    patch_post(monkeypatch, requests.ConnectionError("x"), requests.ConnectionError("x"))
    assert adm.post("/api/v1/ai/test-connection/").json()["code"] == "ai_unavailable"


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


# ---------------- automatic model choice (works with AI_MODEL / AI_PROVIDER unset)
def test_ranking_prefers_newest_flash_lite_then_flash_and_skips_non_text_models():
    names = ["gemini-2.5-flash", "gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.8-flash-image",
             "gemini-embedding-001", "gemini-3.9-pro", "gemini-3-flash-preview", "gemini-3.5-flash-live", "gemma-3-27b", "gemini-2.0-flash-exp"]
    r = p.rank_gemini_models(names)
    assert r[:4] == ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.8-flash", "gemini-2.5-flash"]
    assert r[-1] == "gemini-3.9-pro" and "gemini-3-flash-preview" in r[4:-1]
    assert not any(x in r for x in ("gemini-3.8-flash-image", "gemini-embedding-001", "gemma-3-27b", "gemini-3.5-flash-live", "gemini-2.0-flash-exp"))


def test_no_ai_model_configured_uses_a_model_from_the_keys_own_list(monkeypatch, settings):
    settings.AI_API_KEY, settings.AI_PROVIDER, settings.AI_MODEL = "k", "gemini", ""
    _gemini_models(monkeypatch, names=("models/gemini-3.8-flash",))
    calls = patch_post(monkeypatch, Resp(200, GEMINI_OK))
    prov = p.get_provider()
    assert prov.generate("s", "u").model == "gemini-3.8-flash" and calls[0]["url"].endswith("/models/gemini-3.8-flash:generateContent")


def test_model_not_found_moves_on_to_the_next_model_and_remembers_the_working_one(monkeypatch):
    _gemini_models(monkeypatch, names=("models/gemini-3.5-flash-lite", "models/gemini-3.1-flash-lite"))
    calls = patch_post(monkeypatch, Resp(404, text="models/gemini-3.5-flash-lite is not found"), Resp(200, GEMINI_OK), Resp(200, GEMINI_OK))
    prov = p.GeminiProvider("k")
    assert prov.generate("s", "u").model == "gemini-3.1-flash-lite"
    assert [c["url"].split("/models/")[1] for c in calls] == ["gemini-3.5-flash-lite:generateContent", "gemini-3.1-flash-lite:generateContent"]
    p.GeminiProvider("k").generate("s", "u")                                          # a new instance goes straight to the good one
    assert calls[2]["url"].endswith("gemini-3.1-flash-lite:generateContent")


def test_if_google_model_list_is_unreachable_a_built_in_fallback_list_is_used(monkeypatch):
    calls = patch_post(monkeypatch, Resp(200, GEMINI_OK))                             # conftest already makes GET fail
    p.GeminiProvider("k").generate("s", "u")
    assert calls[0]["url"].split("/models/")[1].split(":")[0] == p._GEMINI_FALLBACK_MODELS[0]


def test_wrong_key_while_listing_models_is_a_key_error(monkeypatch):
    _gemini_models(monkeypatch, status=400)
    with pytest.raises(p.AIKeyError):
        p.GeminiProvider("bad").generate("s", "u")


def test_all_models_missing_gives_a_clear_message_that_does_not_blame_an_unset_variable(monkeypatch):
    _gemini_models(monkeypatch, names=("models/gemini-3.5-flash-lite",))
    patch_post(monkeypatch, *[Resp(404, text="not found")] * 3)
    with pytest.raises(p.AIModelError) as e:
        p.GeminiProvider("k").generate("s", "u")
    assert "Test AI connection" in str(e.value) and "AI_MODEL" not in str(e.value)


def test_a_wrongly_set_ai_model_is_named_in_the_message(monkeypatch):
    patch_post(monkeypatch, Resp(404, text="not found"))
    with pytest.raises(p.AIModelError) as e:
        p.GeminiProvider("k", "gemini-1.0-old").generate("s", "u")
    assert "AI_MODEL" in str(e.value) and "Delete AI_MODEL" in str(e.value)


def test_status_endpoint_never_calls_google(auth, student, settings):
    settings.AI_API_KEY, settings.AI_PROVIDER, settings.AI_MODEL = "k", "gemini", ""      # GET is disabled by conftest: would raise
    j = auth(student).get("/api/v1/ai/status/").json()
    assert j["configured"] is True and j["provider"] == "gemini" and j["model"] == "automatic"


def test_full_job_with_real_gemini_request_shape_stores_answers_explanations_confidence_and_checked_links(auth, student, paper, settings, monkeypatch, django_capture_on_commit_callbacks):
    """Everything real except the HTTP calls: AI_PROVIDER/AI_MODEL unset, Gemini REST format in and out."""
    import json
    settings.AI_API_KEY, settings.AI_PROVIDER, settings.AI_MODEL, settings.AI_WEB_SEARCH = "k", "gemini", "", True
    _gemini_models(monkeypatch, names=("models/gemini-3.5-flash-lite",))
    text = json.dumps({"answers": [
        {"id": 1, "answer": "A", "confidence": 0.95, "needs_manual": False, "explanation_en": "Jaipur is the capital.", "explanation_hi": "",
         "short_explanation": "Jaipur is the capital.", "source_urls": ["https://rajasthan.gov.in/about", "https://made-up.example/x"]},
        {"id": 2, "answer": "B", "confidence": 0.6, "needs_manual": False, "explanation_en": "e", "explanation_hi": "", "short_explanation": "s", "source_urls": []},
        {"id": 3, "answer": None, "confidence": 0.1, "needs_manual": True}]})
    body = {"candidates": [{"content": {"parts": [{"text": text}]}, "groundingMetadata": {"groundingChunks": [
        {"web": {"uri": "https://vertexaisearch.cloud.google.com/grounding-api-redirect/abc", "title": "rajasthan.gov.in"}}]}}]}
    calls = patch_post(monkeypatch, Resp(200, body))
    r = post(auth(student), paper, django_capture_on_commit_callbacks)
    assert r.status_code == 202
    job = AIJob.objects.get()
    assert job.status == "completed" and job.model == "gemini-3.5-flash-lite" and job.processed == 3
    assert calls[0]["json"]["tools"] == [{"google_search": {}}] and calls[0]["headers"]["x-goog-api-key"] == "k"
    q1, q2, q3 = (paper.questions.get(question_number=n) for n in (1, 2, 3))
    assert q1.answer.correct_option == "A" and q1.answer.short_explanation and q1.answer.ai_confidence_score == 0.95
    assert q1.answer.verification_status == CorrectAnswer.Status.SOURCE_SUPPORTED
    assert [x.source_domain for x in q1.references.all()] == ["rajasthan.gov.in"]            # the made-up domain was dropped
    assert q2.answer.correct_option == "B" and q2.answer.verification_status == CorrectAnswer.Status.AI_SUGGESTED
    assert not q3.answer.correct_option and q3.answer.verification_status == CorrectAnswer.Status.NEEDS_MANUAL
