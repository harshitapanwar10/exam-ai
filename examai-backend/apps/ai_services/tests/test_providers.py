import json

import pytest
import requests

from apps.ai_services import providers as p


class Resp:
    def __init__(self, status=200, body=None, text=""):
        self.status_code, self._b, self.text = status, body, text or json.dumps(body or {})

    def json(self):
        if self._b is None: raise ValueError
        return self._b


def patch_post(monkeypatch, *responses):
    calls = []
    it = iter(responses)

    def post(url, headers=None, json=None, timeout=None):
        calls.append({"url": url, "headers": headers, "json": json})
        r = next(it)
        if isinstance(r, Exception): raise r
        return r
    monkeypatch.setattr(p.requests, "post", post)
    return calls


def test_extract_json_variants():
    assert p.extract_json('{"a":1}') == {"a": 1}
    assert p.extract_json('```json\n{"a":1}\n```') == {"a": 1}
    assert p.extract_json('Here you go: {"a": {"b": 2}} thanks') == {"a": {"b": 2}}
    for bad in ("", "no json", "{broken", None):
        with pytest.raises(p.AIInvalidResponse):
            p.extract_json(bad)


@pytest.mark.django_db
def test_get_provider_config_errors(settings):
    settings.FREE_ONLY_MODE = False                      # this test is about the paid classes themselves; free-only has its own tests
    from apps.ai_services.models import AIEngineConfig
    AIEngineConfig.objects.update_or_create(pk=1, defaults={"free_only": False})
    settings.AI_API_KEY = ""
    with pytest.raises(p.AIConfigurationError):
        p.get_provider()
    settings.AI_API_KEY, settings.AI_PROVIDER = "k", "nope"
    with pytest.raises(p.AIConfigurationError):
        p.get_provider()
    settings.AI_PROVIDER = "anthropic"
    assert isinstance(p.get_provider(), p.AnthropicProvider)


def test_gemini_parses_text_and_grounding_sources(monkeypatch):
    body = {"candidates": [{"content": {"parts": [{"text": '{"answers":[]}'}]},
                            "groundingMetadata": {"groundingChunks": [
                                {"web": {"uri": "https://vertexaisearch.example/redirect/1", "title": "rpsc.rajasthan.gov.in"}},
                                {"web": {}}]}}]}
    calls = patch_post(monkeypatch, Resp(body=body))
    r = p.GeminiProvider("KEY", "").generate("sys", "hi", search=True)
    assert r.text == '{"answers":[]}' and r.sources == [{"title": "rpsc.rajasthan.gov.in", "url": "https://vertexaisearch.example/redirect/1"}]
    c = calls[0]
    assert c["headers"]["x-goog-api-key"] == "KEY" and "KEY" not in c["url"]          # key never in the URL
    assert c["json"]["tools"] == [{"google_search": {}}] and "responseMimeType" not in c["json"]["generationConfig"]


def test_gemini_without_search_requests_json_mime(monkeypatch):
    calls = patch_post(monkeypatch, Resp(body={"candidates": [{"content": {"parts": [{"text": "{}"}]}}]}))
    p.GeminiProvider("k").generate("s", "u")
    assert calls[0]["json"]["generationConfig"]["responseMimeType"] == "application/json" and "tools" not in calls[0]["json"]


def test_gemini_blocked_response(monkeypatch):
    patch_post(monkeypatch, Resp(body={"promptFeedback": {"blockReason": "SAFETY"}}))
    with pytest.raises(p.AIProviderError, match="SAFETY"):
        p.GeminiProvider("k").generate("s", "u")


def test_anthropic_parses_text_citations_and_search_results(monkeypatch):
    body = {"model": "claude-x", "content": [
        {"type": "web_search_tool_result", "content": [{"url": "https://ncert.nic.in/a", "title": "NCERT"}]},
        {"type": "text", "text": '{"answers":[]}', "citations": [{"url": "https://rpsc.rajasthan.gov.in/k", "title": "RPSC"},
                                                                  {"url": "https://ncert.nic.in/a", "title": "NCERT"}]}]}
    calls = patch_post(monkeypatch, Resp(body=body))
    r = p.AnthropicProvider("K").generate("s", "u", search=True)
    assert [s["url"] for s in r.sources] == ["https://ncert.nic.in/a", "https://rpsc.rajasthan.gov.in/k"]
    assert calls[0]["headers"]["x-api-key"] == "K" and calls[0]["json"]["tools"][0]["name"] == "web_search"


def test_openai_compatible_custom_base_url(monkeypatch):
    calls = patch_post(monkeypatch, Resp(body={"choices": [{"message": {"content": '{"x":1}'}}], "model": "m"}))
    r = p.OpenAICompatibleProvider("K", "m", "https://llm.example/v1/").generate("s", "u", search=True)
    assert calls[0]["url"] == "https://llm.example/v1/chat/completions" and r.sources == []       # no sources -> never source_supported
    assert calls[0]["headers"]["Authorization"] == "Bearer K"


def test_http_errors_retry_once_then_fail(monkeypatch):
    calls = patch_post(monkeypatch, Resp(503, text="busy"), Resp(200, {"choices": [{"message": {"content": "{}"}}]}))
    assert p.OpenAICompatibleProvider("k").generate("s", "u").text == "{}" and len(calls) == 2
    patch_post(monkeypatch, Resp(401, text="bad key"))
    with pytest.raises(p.AIProviderError, match="API key"):
        p.OpenAICompatibleProvider("k").generate("s", "u")                                          # 401 is not retried
    patch_post(monkeypatch, requests.ConnectionError("x"), requests.Timeout("y"))
    with pytest.raises(p.AIProviderError, match="Could not reach"):
        p.OpenAICompatibleProvider("k").generate("s", "u")
    patch_post(monkeypatch, Resp(200, None, text="<html>"))
    with pytest.raises(p.AIProviderError, match="non-JSON"):
        p.OpenAICompatibleProvider("k").generate("s", "u")
