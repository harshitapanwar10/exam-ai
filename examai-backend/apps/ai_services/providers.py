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
    """The provider call failed (network, quota, HTTP error). `status` is the HTTP status when there was one."""

    def __init__(self, message="", status=None):
        super().__init__(message)
        self.status = status


class AIKeyError(AIProviderError):
    """The provider rejected the API key (wrong, expired, disabled)."""


class AIModelError(AIProviderError):
    """The configured model name does not exist / is not available."""


class AIRateLimitError(AIProviderError):
    """Quota or rate limit reached (typical on free plans)."""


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

    max_tries = 3                       # call_json lowers this to 1 for the optional search attempt
    quick = False                       # search attempt: do not wait out a 429, fall back instead
    search_disabled = False             # set when the provider refused web search (e.g. not on the free plan)

    @staticmethod
    def _classify(status, body_text):
        """Turn an HTTP error into a typed, beginner-readable error (the raw body is cut short, never the key)."""
        low = (body_text or "").lower()
        short = (body_text or "")[:200].replace("\n", " ")
        if status == 401 or "api key not valid" in low or "api_key_invalid" in low or "invalid api key" in low or "incorrect api key" in low:
            return AIKeyError(status=status, message="The AI provider rejected the API key. Check that AI_API_KEY in Render is the exact key from your provider and is not expired.")
        if status == 404 or ("model" in low and ("not found" in low or "is not supported" in low)):
            return AIModelError(status=status, message="The AI model name was not found. Remove AI_MODEL in Render to use the default, or set it to a model your key can use.")
        if status == 429:
            return AIRateLimitError(status=status, message="The AI provider's usage limit was reached (free plans allow only a few requests per minute and per day). Wait a while, then press 'Retry missing / failed'.")
        return AIProviderError(f"AI provider error {status}: {short}", status=status)

    @staticmethod
    def _retry_delay(body_text):
        m = re.search(r'retry(?:Delay"?:\s*"|\s+in\s+)(\d+(?:\.\d+)?)s', body_text or "", flags=re.IGNORECASE)
        return min(float(m.group(1)) + 1, 30) if m else None

    def _post(self, url, *, headers, payload):
        testing = getattr(settings, "TESTING", False)
        last = None
        for attempt in range(self.max_tries):
            delay = 0.5 * (attempt + 1)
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
                last = self._classify(r.status_code, r.text)
                if r.status_code not in (429, 500, 502, 503, 504) or (r.status_code == 429 and self.quick):
                    break
                if r.status_code == 429:
                    delay = self._retry_delay(r.text) or 8 * (attempt + 1)
            if attempt < self.max_tries - 1 and (attempt == 0 or isinstance(last, AIRateLimitError)):   # 2 tries; 3 only for rate limits
                time.sleep(0 if testing else delay)
            else:
                break
        raise last

    def check(self):
        """Cheap connection test used by the admin 'Test AI connection' button. Returns a dict, raises AIError."""
        old = self.max_tries
        self.max_tries = 1
        try:
            res = self.generate("Reply with JSON only.", 'Return exactly {"ok": true}.', search=False)
        finally:
            self.max_tries = old
        return {"model": res.model or self.model, "latency_ms": res.latency_ms, "model_listed": None}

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


    def check(self):
        t0 = time.monotonic()
        try:
            r = requests.get("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200",
                             headers={"x-goog-api-key": self.api_key}, timeout=settings.AI_TIMEOUT_SECONDS)
        except requests.RequestException as e:
            raise AIProviderError(f"Could not reach Google: {e.__class__.__name__}")
        if r.status_code >= 400:
            raise self._classify(r.status_code, r.text)
        names = {m.get("name", "").removeprefix("models/") for m in (r.json().get("models") or [])
                 if "generateContent" in (m.get("supportedGenerationMethods") or [])}
        if names and self.model not in names:
            raise AIModelError(f"Your key works, but the model '{self.model}' is not available to it. Remove AI_MODEL in Render, "
                               f"or set it to one of: {', '.join(sorted(n for n in names if 'flash' in n)[:6]) or 'see Google AI Studio'}.")
        return {"model": self.model, "latency_ms": int((time.monotonic() - t0) * 1000), "model_listed": bool(names)}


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
