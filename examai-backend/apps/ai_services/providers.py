"""AI provider adapters. Only the response parsing and request shape live here; no business rules.

Providers return the model text plus the *sources the provider itself reports* (search grounding). Those sources are
the only thing that may lift an answer above 'AI Suggested'.
"""
import json
import logging
import re
import time
from dataclasses import dataclass, field

import requests
from django.conf import settings

log = logging.getLogger(__name__)


class AIError(Exception):
    pass


class AIConfigurationError(AIError):
    """No usable provider/key configured."""


class AIProviderError(AIError):
    """The provider call failed (network, quota, HTTP error)."""


class AIInvalidResponse(AIError):
    """The provider answered, but not with the JSON we required."""


@dataclass
class AIResult:
    text: str
    sources: list = field(default_factory=list)       # [{"title","url"}]
    model: str = ""
    latency_ms: int = 0


def extract_json(text: str):
    """Parse a JSON object from model output (tolerates code fences and surrounding prose)."""
    if not text or not text.strip():
        raise AIInvalidResponse("Empty response from the AI provider.")
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.IGNORECASE)
    try:
        return json.loads(cleaned)
    except ValueError:
        pass
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(cleaned[start:end + 1])
        except ValueError:
            pass
    raise AIInvalidResponse("The AI response was not valid JSON.")


class BaseProvider:
    name = ""
    default_model = ""
    supports_sources = False

    def __init__(self, api_key, model="", base_url=""):
        self.api_key, self.model, self.base_url = api_key, model or self.default_model, base_url

    def _post(self, url, *, headers, payload):
        last = None
        for attempt in range(2):                         # one retry on transient failures
            try:
                r = requests.post(url, headers=headers, json=payload, timeout=settings.AI_TIMEOUT_SECONDS)
            except requests.RequestException as e:
                last = AIProviderError(f"Could not reach the AI provider: {e.__class__.__name__}")
            else:
                if r.status_code < 400:
                    try:
                        return r.json()
                    except ValueError:
                        raise AIProviderError("The AI provider returned a non-JSON body.")
                last = AIProviderError(f"AI provider error {r.status_code}: {r.text[:300]}")
                if r.status_code not in (429, 500, 502, 503, 504):
                    break
            time.sleep(0.5 * (attempt + 1) if not getattr(settings, "TESTING", False) else 0)
        raise last

    def generate(self, system: str, prompt: str, *, search: bool = False) -> AIResult:
        raise NotImplementedError


class GeminiProvider(BaseProvider):
    name = "gemini"
    default_model = "gemini-2.5-flash"
    supports_sources = True

    def generate(self, system, prompt, *, search=False):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        payload = {"systemInstruction": {"parts": [{"text": system}]},
                   "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                   "generationConfig": {"temperature": 0.1}}
        if search:
            payload["tools"] = [{"google_search": {}}]          # JSON mime type is not allowed together with tools
        else:
            payload["generationConfig"]["responseMimeType"] = "application/json"
        t0 = time.monotonic()
        data = self._post(url, headers={"x-goog-api-key": self.api_key, "Content-Type": "application/json"}, payload=payload)
        cands = data.get("candidates") or []
        if not cands:
            raise AIProviderError(f"Gemini returned no candidates ({(data.get('promptFeedback') or {}).get('blockReason', 'unknown')}).")
        parts = (cands[0].get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts)
        chunks = ((cands[0].get("groundingMetadata") or {}).get("groundingChunks")) or []
        sources = [{"title": (c.get("web") or {}).get("title", ""), "url": (c.get("web") or {}).get("uri", "")}
                   for c in chunks if (c.get("web") or {}).get("uri")]
        return AIResult(text, sources, self.model, int((time.monotonic() - t0) * 1000))


class AnthropicProvider(BaseProvider):
    name = "anthropic"
    default_model = "claude-sonnet-4-5"
    supports_sources = True

    def generate(self, system, prompt, *, search=False):
        payload = {"model": self.model, "max_tokens": 4096, "temperature": 0.1, "system": system,
                   "messages": [{"role": "user", "content": prompt}]}
        if search:
            payload["tools"] = [{"type": "web_search_20250305", "name": "web_search", "max_uses": 3}]
        t0 = time.monotonic()
        data = self._post("https://api.anthropic.com/v1/messages",
                          headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01",
                                   "content-type": "application/json"}, payload=payload)
        text, sources, seen = "", [], set()
        for block in data.get("content") or []:
            if block.get("type") == "text":
                text += block.get("text", "")
                for c in block.get("citations") or []:
                    if c.get("url") and c["url"] not in seen:
                        seen.add(c["url"]); sources.append({"title": c.get("title", ""), "url": c["url"]})
            elif block.get("type") == "web_search_tool_result" and isinstance(block.get("content"), list):
                for r in block["content"]:
                    if r.get("url") and r["url"] not in seen:
                        seen.add(r["url"]); sources.append({"title": r.get("title", ""), "url": r["url"]})
        return AIResult(text, sources, data.get("model", self.model), int((time.monotonic() - t0) * 1000))


class OpenAICompatibleProvider(BaseProvider):
    """Any OpenAI-style /chat/completions endpoint. No search sources, so answers stay 'AI Suggested'."""
    name = "openai"
    default_model = "gpt-4o-mini"

    def generate(self, system, prompt, *, search=False):
        base = (self.base_url or "https://api.openai.com/v1").rstrip("/")
        payload = {"model": self.model, "temperature": 0.1, "response_format": {"type": "json_object"},
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
        t0 = time.monotonic()
        data = self._post(f"{base}/chat/completions",
                          headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}, payload=payload)
        choices = data.get("choices") or []
        if not choices:
            raise AIProviderError("The AI provider returned no choices.")
        return AIResult((choices[0].get("message") or {}).get("content") or "", [], data.get("model", self.model),
                        int((time.monotonic() - t0) * 1000))


PROVIDERS = {"gemini": GeminiProvider, "anthropic": AnthropicProvider, "openai": OpenAICompatibleProvider}


def get_provider() -> BaseProvider:
    name = (settings.AI_PROVIDER or "").lower()
    cls = PROVIDERS.get(name)
    if cls is None:
        raise AIConfigurationError(f"Unknown AI_PROVIDER '{settings.AI_PROVIDER}'. Use one of: {', '.join(PROVIDERS)}.")
    if not settings.AI_API_KEY:
        raise AIConfigurationError("AI_API_KEY is not configured on the server.")
    return cls(settings.AI_API_KEY, settings.AI_MODEL, settings.AI_BASE_URL)
