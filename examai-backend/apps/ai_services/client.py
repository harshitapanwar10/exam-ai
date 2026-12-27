"""Single entry point for calling a provider: logs every call and converts failures into API errors."""
from apps.core.exceptions import DomainError, ServiceUnavailable

from . import providers
from .models import AIProcessingLog


def call_json(*, feature, system, prompt, user=None, search=False, paper=None, job=None, counts_toward_quota=False, provider=None):
    """Returns (parsed_json, AIResult). Raises AIConfigurationError / AIProviderError / AIInvalidResponse."""
    provider = provider or providers.get_provider()          # raises AIConfigurationError (nothing is logged: no call was made)
    if getattr(provider, "paid", False) and providers.free_only():
        raise providers.AIFreeOnlyBlocked(f"{provider.name} is a paid service and EXAMAI is in free-only mode, so no request was sent.")
    log = AIProcessingLog(user=user, feature=feature, provider=provider.name, model=providers.model_label(provider), paper=paper, job=job,
                          prompt_chars=len(system) + len(prompt), counts_toward_quota=counts_toward_quota)
    try:
        result = _generate(provider, system, prompt, search)
        log.response_chars, log.source_count, log.latency_ms = len(result.text), len(result.sources), result.latency_ms
        log.model = result.model or log.model
        try:
            data = providers.extract_json(result.text)
        except providers.AIInvalidResponse as e:
            log.status, log.error = AIProcessingLog.Status.INVALID, str(e)
            raise
        log.status = AIProcessingLog.Status.SUCCESS
        return data, result
    except providers.AIProviderError as e:
        log.status, log.error = AIProcessingLog.Status.FAILED, str(e)[:1000]
        raise
    finally:
        if log.status:
            log.save()


def _generate(provider, system, prompt, search):
    """Try with internet search first. If the provider refuses search (often the case on free plans), fall back to a plain
    call and remember it, so the answers are honestly labelled 'AI suggestion' (no sources) instead of the job failing."""
    if search and not provider.search_disabled:
        old = (provider.max_tries, provider.quick)
        provider.max_tries, provider.quick = 2, True
        try:
            return provider.generate(system, prompt, search=True)
        except (providers.AIKeyError, providers.AIModelError):
            raise
        except providers.AIProviderError as e:
            if e.status is None or e.status >= 500:      # network/server hiccup: a real failure, not "search refused"
                raise
            provider.search_disabled = True               # 4xx (e.g. 400/403/429): this key/plan cannot use search
        finally:
            provider.max_tries, provider.quick = old
    return provider.generate(system, prompt, search=False)


def api_error(exc) -> DomainError:
    """Map provider exceptions to clean API errors (no provider internals leaked)."""
    if isinstance(exc, providers.AIConfigurationError):
        return ServiceUnavailable("AI features are not configured on this server.", "ai_not_configured")
    if isinstance(exc, providers.AIKeyError):
        return ServiceUnavailable(str(exc), "ai_key_invalid")
    if isinstance(exc, providers.AIModelError):
        return ServiceUnavailable(str(exc), "ai_model_invalid")
    if isinstance(exc, providers.AIRateLimitError):
        return ServiceUnavailable(str(exc), "ai_rate_limited")
    if isinstance(exc, providers.AIInvalidResponse):
        return ServiceUnavailable("The AI returned an unusable response. Please try again.", "ai_invalid_response")
    return ServiceUnavailable("The AI service is temporarily unavailable. Please try again.", "ai_unavailable")
