"""Single entry point for calling a provider: logs every call and converts failures into API errors."""
from apps.core.exceptions import DomainError, ServiceUnavailable

from . import providers
from .models import AIProcessingLog


def call_json(*, feature, system, prompt, user=None, search=False, paper=None, job=None, counts_toward_quota=False):
    """Returns (parsed_json, AIResult). Raises AIConfigurationError / AIProviderError / AIInvalidResponse."""
    provider = providers.get_provider()          # raises AIConfigurationError (nothing is logged: no call was made)
    log = AIProcessingLog(user=user, feature=feature, provider=provider.name, model=provider.model, paper=paper, job=job,
                          prompt_chars=len(system) + len(prompt), counts_toward_quota=counts_toward_quota)
    try:
        result = provider.generate(system, prompt, search=search)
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


def api_error(exc) -> DomainError:
    """Map provider exceptions to clean API errors (no provider internals leaked)."""
    if isinstance(exc, providers.AIConfigurationError):
        return ServiceUnavailable("AI features are not configured on this server.", "ai_not_configured")
    if isinstance(exc, providers.AIInvalidResponse):
        return ServiceUnavailable("The AI returned an unusable response. Please try again.", "ai_invalid_response")
    return ServiceUnavailable("The AI service is temporarily unavailable. Please try again.", "ai_unavailable")
