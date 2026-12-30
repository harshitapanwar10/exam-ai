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
    finish: str = ""                                    # why the model stopped (Gemini finishReason), for clear error messages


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
    raise AIInvalidResponse("The AI response was not valid JSON" + (" (the reply looks cut off in the middle)." if text.count("{") > text.count("}") else "."))


class BaseProvider:
    name = ""
    default_model = ""
    supports_sources = False
    paid = False                        # True = pay-per-use API: blocked while FREE_ONLY_MODE is on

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


_GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
# Used ONLY if Google's model list cannot be read. Google retires/limits model names over time (e.g. 2.5 models are served only to
# older projects), so the normal path asks Google which models THIS key can use instead of trusting a fixed name.
_GEMINI_FALLBACK_MODELS = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.8-flash", "gemini-3.6-flash",
                           "gemini-2.5-flash-lite", "gemini-2.5-flash"]
_GEMINI_SKIP = ("embedding", "tts", "image", "live", "audio", "native", "robotics", "computer", "imagen", "veo", "learnlm",
                "-exp", "customtools", "gemma", "aqa", "nano", "banana")
_MODEL_CACHE = {}                                 # sha256(api key)[:16] -> {"ts", "ranked": [...], "good": name, "bad": set()}
_MODEL_CACHE_TTL = 3600


def clear_model_cache():
    _MODEL_CACHE.clear()


def rank_gemini_models(names):
    """Order usable text models best-first for answering MCQs on a FREE key: newest Flash-Lite (large free quota), then newest
    Flash, then anything else; stable before preview; Pro last. Pure function (unit tested)."""
    def key(n):
        m = re.search(r"gemini-(\d+(?:\.\d+)?)", n)
        version = float(m.group(1)) if m else 0.0
        tier = 0 if "flash-lite" in n else 1 if "flash" in n else 2
        return (tier, 1 if "preview" in n else 0, -version, n)
    usable = [n for n in names if n.startswith("gemini-") and not any(x in n for x in _GEMINI_SKIP)]
    return sorted(set(usable), key=key)


class GeminiProvider(BaseProvider):
    name = "gemini"
    default_model = ""                            # empty = automatic (see _candidates)
    supports_sources = True

    def __init__(self, api_key, model="", base_url=""):
        self.api_key, self.base_url = api_key, base_url
        self.explicit_model = (model or "").strip()

    # --- model selection -------------------------------------------------------------------------------------------------
    def _entry(self):
        import hashlib
        k = hashlib.sha256(self.api_key.encode()).hexdigest()[:16]
        e = _MODEL_CACHE.get(k)
        if e and time.monotonic() - e["ts"] > _MODEL_CACHE_TTL:
            e = None
        if e is None:
            e = _MODEL_CACHE[k] = {"ts": time.monotonic(), "ranked": None, "good": "", "bad": set()}
        return e

    def list_models(self):
        """All model names this key can call for generateContent. Raises typed errors (bad key, network)."""
        names, token = [], ""
        for _ in range(5):
            try:
                r = requests.get(f"{_GEMINI_BASE}/models?pageSize=200" + (f"&pageToken={token}" if token else ""),
                                 headers={"x-goog-api-key": self.api_key}, timeout=settings.AI_TIMEOUT_SECONDS)
            except requests.RequestException as e:
                raise AIProviderError(f"Could not reach Google: {e.__class__.__name__}")
            if r.status_code >= 400:
                raise self._classify(r.status_code, r.text)
            try:
                data = r.json()
            except ValueError:
                raise AIProviderError("Google returned an unreadable model list.")
            names += [m.get("name", "").removeprefix("models/") for m in (data.get("models") or [])
                      if "generateContent" in (m.get("supportedGenerationMethods") or [])]
            token = data.get("nextPageToken") or ""
            if not token:
                break
        return names

    def _candidates(self):
        """Models to try, best first. A configured AI_MODEL is used as-is (no guessing)."""
        if self.explicit_model:
            return [self.explicit_model]
        e = self._entry()
        if e["ranked"] is None:
            try:
                e["ranked"] = rank_gemini_models(self.list_models()) or list(_GEMINI_FALLBACK_MODELS)
            except (AIKeyError, AIRateLimitError):
                raise
            except AIProviderError:
                e["ranked"] = list(_GEMINI_FALLBACK_MODELS)
        order = ([e["good"]] if e["good"] else []) + [m for m in e["ranked"] if m != e["good"] and m not in e["bad"]]
        return order[:4]

    @property
    def model(self):
        return self._candidates()[0]

    @property
    def model_label(self):
        """For the status API: never makes a network call."""
        if self.explicit_model:
            return self.explicit_model
        e = self._entry()
        return e["good"] or (e["ranked"][0] if e["ranked"] else "automatic")

    def grounding_available(self):
        """Does THIS key/model accept Google Search grounding? One tiny probe per key per hour (cached). Free keys on Gemini 3.x
        usually say no; paid keys / older projects say yes. Never raises."""
        e = self._entry()
        if "grounding" in e:
            return e["grounding"]
        old = self.max_tries
        self.max_tries = 1
        try:
            self._generate_with(self._candidates()[0], "Reply with OK.", "Say OK.", True)
            e["grounding"] = True
        except AIProviderError as ex:
            if not isinstance(ex, (AIKeyError, AIModelError, AIRateLimitError)) and (ex.status is None or ex.status >= 500):
                return False                                     # transient network/server problem: do not remember it
            e["grounding"] = False                               # refused (400/403/404/429...): this key/plan has no search tool
        finally:
            self.max_tries = old
        return e["grounding"]

    # --- requests ---------------------------------------------------------------------------------------------------------
    def generate(self, system, prompt, *, search=False):
        last = None
        for m in self._candidates():
            try:
                res = self._generate_with(m, system, prompt, search)
            except AIModelError as e:
                last = e
                if not self.explicit_model:
                    self._entry()["bad"].add(m)
                    self._entry()["good"] = "" if self._entry()["good"] == m else self._entry()["good"]
                continue
            if not self.explicit_model:
                self._entry()["good"] = m
            return res
        if self.explicit_model:
            raise AIModelError(f"The AI model '{self.explicit_model}' (set as AI_MODEL in Render) was not found for your key. "
                               f"Delete AI_MODEL in Render so EXAMAI picks a working model automatically.")
        raise AIModelError("EXAMAI could not find a Gemini model that your API key can use. Press 'Test AI connection' to see "
                           "which models Google offers your key.") from last

    def _generate_with(self, model, system, prompt, search):
        url = f"{_GEMINI_BASE}/models/{model}:generateContent"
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
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        chunks = ((cands[0].get("groundingMetadata") or {}).get("groundingChunks")) or []
        sources = [{"title": (c.get("web") or {}).get("title", ""), "url": (c.get("web") or {}).get("uri", "")}
                   for c in chunks if (c.get("web") or {}).get("uri")]
        finish = str(cands[0].get("finishReason") or "")
        if not text.strip():
            why = {"SAFETY": "Google blocked the reply for safety reasons", "MAX_TOKENS": "the reply was cut off before any answer",
                   "RECITATION": "Google blocked the reply (recitation)", "PROHIBITED_CONTENT": "Google blocked the content"}.get(finish, f"finish reason: {finish or 'none'}")
            raise AIInvalidResponse(f"Gemini sent an empty reply ({why}).")
        return AIResult(text, sources, model, int((time.monotonic() - t0) * 1000), finish)

    def check(self):
        """Real connection test: (1) ask Google for the key's model list, (2) send one small real generateContent request."""
        t0 = time.monotonic()
        names = self.list_models()                                   # AIKeyError here = wrong key
        if not names:
            raise AIModelError("Your key works, but Google lists no text models for it. Check that the Gemini API is enabled "
                               "for the project in Google AI Studio.")
        if self.explicit_model and self.explicit_model not in names:
            raise AIModelError(f"Your key works, but the model '{self.explicit_model}' (AI_MODEL) is not available to it. Delete AI_MODEL in "
                               f"Render to use an automatic choice, or use one of: {', '.join(rank_gemini_models(names)[:5]) or 'see AI Studio'}.")
        entry = self._entry()
        entry["ranked"] = rank_gemini_models(names) or entry["ranked"]
        old = self.max_tries
        self.max_tries = 1
        try:
            res = self.generate("Reply with JSON only.", 'Return exactly {"ok": true}.', search=False)
        finally:
            self.max_tries = old
        return {"model": res.model, "latency_ms": int((time.monotonic() - t0) * 1000), "model_listed": True,
                "models_available": len(names)}



_LISTED = {}                                      # (provider, sha256(key)[:16], base) -> (timestamp, [model ids])


def _listed(provider, ids_fn):
    """Model ids this key can use, cached for an hour. [] when the list cannot be read (the caller then uses its fallback)."""
    import hashlib
    k = (provider.name, hashlib.sha256(provider.api_key.encode()).hexdigest()[:16], provider.base_url)
    hit = _LISTED.get(k)
    if hit and time.monotonic() - hit[0] < _MODEL_CACHE_TTL:
        return hit[1]
    try:
        ids = ids_fn()
    except (requests.RequestException, ValueError, KeyError, TypeError):
        ids = []
    if ids:
        _LISTED[k] = (time.monotonic(), ids)
    return ids


def rank_claude_models(ids):
    """Cheapest sensible first: newest Haiku, then newest Sonnet, then the rest (Opus last - it is the most expensive)."""
    def key(n):
        low = n.lower()
        return (0 if "haiku" in low else 1 if "sonnet" in low else 3 if "opus" in low else 2, tuple(-ord(c) for c in n))
    return sorted(ids, key=key)


_OPENAI_SKIP = ("embedding", "whisper", "tts", "dall-e", "image", "audio", "realtime", "transcribe", "moderation", "search",
                "codex", "instruct", "davinci", "babbage", "computer", "-vision", "sora", "omni-moderation", "deep-research")


def rank_openai_models(ids):
    """Chat models only; small/cheap ones (mini, nano) first, newest first within a group."""
    good = [n for n in ids if n.lower().startswith(("gpt-", "o")) and not any(w in n.lower() for w in _OPENAI_SKIP)
            and not re.search(r"-\d{4}-\d{2}-\d{2}$", n)]                 # dated snapshots are skipped, the plain alias is kept
    return sorted(good, key=lambda n: (0 if ("mini" in n.lower() or "nano" in n.lower()) else 1, tuple(-ord(c) for c in n)))


class AnthropicProvider(BaseProvider):
    name = "anthropic"
    paid = True
    default_model = ""                         # empty = ask Anthropic which models this key can use
    supports_sources = True
    _FALLBACK = "claude-haiku-4-5"             # only if the model list cannot be read

    def _ids(self):
        r = requests.get("https://api.anthropic.com/v1/models?limit=100", headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01"},
                         timeout=min(30, settings.AI_TIMEOUT_SECONDS))
        if r.status_code in (401, 403):
            raise ValueError("key")
        r.raise_for_status()
        return [m["id"] for m in r.json().get("data", []) if isinstance(m.get("id"), str)]

    @property
    def resolved_model(self):
        if self.model:
            return self.model
        ranked = rank_claude_models(_listed(self, self._ids))
        return ranked[0] if ranked else self._FALLBACK

    @property
    def model_label(self):
        return self.model or "automatic (newest Claude Haiku available to your key)"

    def generate(self, system, prompt, *, search=False):
        payload = {"model": self.resolved_model, "max_tokens": 4096, "temperature": 0.1, "system": system,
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
        return AIResult(text, sources, data.get("model", self.resolved_model), int((time.monotonic() - t0) * 1000))


class OpenAICompatibleProvider(BaseProvider):
    """Any OpenAI-style /chat/completions endpoint. No search sources, so answers stay 'AI Suggested'."""
    name = "openai"
    paid = True
    default_model = ""                         # empty = ask the provider which models this key can use
    _FALLBACK = "gpt-4o-mini"                  # only if the model list cannot be read (e.g. a custom server without /models)

    def _ids(self):
        base = (self.base_url or "https://api.openai.com/v1").rstrip("/")
        r = requests.get(f"{base}/models", headers={"Authorization": f"Bearer {self.api_key}"}, timeout=min(30, settings.AI_TIMEOUT_SECONDS))
        r.raise_for_status()
        return [m["id"] for m in r.json().get("data", []) if isinstance(m.get("id"), str)]

    @property
    def resolved_model(self):
        if self.model:
            return self.model
        ranked = rank_openai_models(_listed(self, self._ids))
        return ranked[0] if ranked else self._FALLBACK

    @property
    def model_label(self):
        return self.model or "automatic (small OpenAI model available to your key)"

    def generate(self, system, prompt, *, search=False):
        base = (self.base_url or "https://api.openai.com/v1").rstrip("/")
        payload = {"model": self.resolved_model, "temperature": 0.1, "response_format": {"type": "json_object"},
                   "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
        t0 = time.monotonic()
        data = self._post(f"{base}/chat/completions",
                          headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}, payload=payload)
        choices = data.get("choices") or []
        if not choices:
            raise AIProviderError("The AI provider returned no choices.")
        return AIResult((choices[0].get("message") or {}).get("content") or "", [], data.get("model", self.resolved_model),
                        int((time.monotonic() - t0) * 1000))


class FreeAIProvider(OpenAICompatibleProvider):
    """An OpenAI-compatible service with a FREE tier / open-source model (Groq, OpenRouter ':free' models, Ollama...). Counted as free
    because the owner configured it as such; the model must be named explicitly so a paid model is never picked by accident."""
    name = "freeai"
    paid = False

    @property
    def resolved_model(self):
        if not self.model:
            raise AIConfigurationError("FREEAI_MODEL is not set. Name the free/open-source model your service offers (see RENDER-FIX.md).")
        return self.model

    @property
    def model_label(self):
        return self.model or "not set (FREEAI_MODEL)"


def model_label(provider):
    """Model name for display/logging WITHOUT any network call (Gemini resolves its model lazily)."""
    return getattr(provider, "model_label", None) or provider.model


PROVIDERS = {"gemini": GeminiProvider, "freeai": FreeAIProvider, "openai": OpenAICompatibleProvider, "anthropic": AnthropicProvider}
LABELS = {"gemini": "Google Gemini", "freeai": "Free open-source model (OpenAI-compatible service)", "openai": "OpenAI (ChatGPT models)", "anthropic": "Anthropic Claude"}


def provider_settings(name):
    """(api_key, model, base_url) for one provider from the server settings. The old AI_PROVIDER/AI_API_KEY pair still works:
    AI_API_KEY is the key of whichever provider AI_PROVIDER names. Nothing here ever reaches the browser."""
    if name == "freeai":
        return (settings.FREEAI_API_KEY if settings.FREEAI_BASE_URL else ""), settings.FREEAI_MODEL, settings.FREEAI_BASE_URL
    legacy = (settings.AI_PROVIDER or "gemini").lower() == name
    key = getattr(settings, f"{name.upper()}_API_KEY", "") or (settings.AI_API_KEY if legacy else "")
    model = getattr(settings, f"{name.upper()}_MODEL", "") or (settings.AI_MODEL if legacy else "")
    base = (settings.OPENAI_BASE_URL or (settings.AI_BASE_URL if legacy else "")) if name == "openai" else (settings.AI_BASE_URL if legacy and name != "gemini" else "")
    return key, model, base


def configured_names():
    """Providers that have an API key on the server (a key being present does not prove that it works)."""
    return [n for n in PROVIDERS if provider_settings(n)[0]]


class AIFreeOnlyBlocked(AIConfigurationError):
    """A paid provider was requested while FREE_ONLY_MODE is on. Nothing was sent."""


def free_only() -> bool:
    """True when paid providers must not be used. The environment lock (default ON) wins over the admin switch."""
    if settings.FREE_ONLY_MODE:
        return True
    from .models import AIEngineConfig
    return AIEngineConfig.get().free_only


def usable_names():
    """Configured providers that may actually be called right now (paid ones are dropped in free-only mode)."""
    off = free_only()
    return [n for n in configured_names() if not (off and PROVIDERS[n].paid)]


def build_provider(name) -> BaseProvider:
    cls = PROVIDERS.get((name or "").lower())
    if cls is None:
        raise AIConfigurationError(f"Unknown AI provider '{name}'. Use one of: {', '.join(PROVIDERS)}.")
    if cls.paid and free_only():
        raise AIFreeOnlyBlocked(f"{LABELS[name]} is a paid service and EXAMAI is in free-only mode, so no request was sent.")
    key, model, base = provider_settings(name)
    if not key:
        raise AIConfigurationError(f"No API key for {LABELS[name]} is configured on the server.")
    return cls(key, model, base)


def get_provider() -> BaseProvider:
    """The default provider for single-provider work (assistant, fast mode): the admin's primary if configured, else AI_PROVIDER."""
    name = (settings.AI_PROVIDER or "").lower()
    if name not in PROVIDERS:
        raise AIConfigurationError(f"Unknown AI_PROVIDER '{settings.AI_PROVIDER}'. Use one of: {', '.join(PROVIDERS)}.")
    if not provider_settings(name)[0] or (PROVIDERS[name].paid and free_only()):
        others = usable_names()
        if others:
            return build_provider(others[0])
        if provider_settings(name)[0]:
            raise AIFreeOnlyBlocked(f"{LABELS[name]} is a paid service and EXAMAI is in free-only mode. Add a free provider (Gemini key in AI_API_KEY) or "
                                    "ask the owner to allow paid providers.")
        raise AIConfigurationError("AI_API_KEY is not configured on the server.")
    return build_provider(name)
