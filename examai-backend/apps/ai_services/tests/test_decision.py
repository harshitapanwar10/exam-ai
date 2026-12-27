"""Multi-AI decision engine. Providers are scripted fakes (SIMULATED); the real OpenAI/Claude/Gemini calls are not tested here."""
import pytest

from apps.ai_services import decision, providers
from apps.ai_services.models import AIEngineConfig, AIJob
from apps.ai_services.providers import AIRateLimitError, AIResult
from apps.test_series.grading import usable_answer

from .conftest import FakeProvider, answers_json
from .test_answer_key_flow import item, post
from .test_search import CITIES, JAIPUR, Web, q_with, retrieval  # noqa: F401  (fixture re-export)

pytestmark = pytest.mark.django_db


class Named(FakeProvider):
    def __init__(self, name, script):
        super().__init__(script)
        self.name = name


def setup_providers(monkeypatch, scripts):
    """scripts: {name: callable(prompt, search)->AIResult}. First one is the primary."""
    ps = [Named(n, s) for n, s in scripts.items()]
    monkeypatch.setattr(providers, "get_provider", lambda: ps[0])
    monkeypatch.setattr(decision, "pick_providers", lambda mode, config=None: (ps[0], ps[1:] if mode == "multi" else []))
    return ps


def votes(**by_q):
    """-> script answering {question id: option} for every batch (ids are 1..n in the batch)."""
    def script(prompt, search):
        if "Judge this question" in prompt:
            return AIResult(answers_json([item(1, by_q.get("judge", "A"), evidence_quote=by_q.get("quote", ""))]), [], "m-judge")
        return AIResult(answers_json([item(i, by_q.get(str(i), "A")) for i in (1, 2, 3)]), [], "m-1")
    return script


def open_paid_locks(settings):
    """These tests are about provider selection with OpenAI/Claude keys, so both free-only locks are opened (free-only has its own tests)."""
    settings.FREE_ONLY_MODE = False
    AIEngineConfig.objects.update_or_create(pk=1, defaults={"free_only": False})


def answer(paper, n):
    return paper.questions.get(question_number=n).answer


def test_agreement_without_a_source_is_labelled_agreement_never_verified(auth, student, paper, monkeypatch, django_capture_on_commit_callbacks):
    setup_providers(monkeypatch, {"gemini": votes(), "openai": votes(), "anthropic": votes()})
    r = post(auth(student), paper, django_capture_on_commit_callbacks, mode="multi")
    assert r.status_code == 202
    a = answer(paper, 1)
    assert a.verification_status == "ai_agreement" and a.correct_option == "A" and not a.is_trusted
    assert a.decision["agreement"] == "agree" and set(a.decision["providers"]) == {"gemini", "openai", "anthropic"}
    assert a.generated_by.startswith("multi:")
    job = AIJob.objects.get()
    assert job.mode == "multi" and job.decision_stats["agreed"] == 3 and job.ai_suggested == 3
    assert usable_answer(paper.questions.get(question_number=1), False) is None      # not trusted for scoring ...
    assert usable_answer(paper.questions.get(question_number=1), True) is not None   # ... unless the test allows unverified answers


def test_agreement_plus_a_supporting_page_is_verified_with_sources(auth, student, paper, monkeypatch, retrieval, django_capture_on_commit_callbacks):
    Web(monkeypatch, wiki={"Jaipur": JAIPUR})
    q_with(paper, 1, CITIES)
    setup_providers(monkeypatch, {"gemini": votes(), "openai": votes()})
    post(auth(student), paper, django_capture_on_commit_callbacks, mode="multi")
    a = answer(paper, 1)
    assert a.verification_status == "source_supported" and a.is_trusted
    assert a.question.references.get().source_url.endswith("/wiki/Jaipur")


def test_disagreement_without_evidence_is_left_for_manual_review(auth, student, paper, monkeypatch, django_capture_on_commit_callbacks):
    setup_providers(monkeypatch, {"gemini": votes(**{"1": "A"}), "openai": votes(**{"1": "B"}), "anthropic": votes(**{"1": "A"})})
    post(auth(student), paper, django_capture_on_commit_callbacks, mode="multi")
    a = answer(paper, 1)
    assert a.verification_status == "ai_disagreement" and a.correct_option is None        # 2-vs-1 is NOT decided by majority
    assert {n: v["answer"] for n, v in a.decision["providers"].items()} == {"gemini": "A", "openai": "B", "anthropic": "A"}
    assert "disagree" in a.short_explanation.lower() and not a.is_trusted
    assert usable_answer(paper.questions.get(question_number=1), True) is None            # never scored
    assert AIJob.objects.get().decision_stats["unsettled"] == 1


def test_disagreement_is_settled_only_when_a_source_supports_the_judges_choice(auth, student, paper, monkeypatch, retrieval, django_capture_on_commit_callbacks):
    Web(monkeypatch, wiki={"Jaipur": JAIPUR})
    q_with(paper, 1, CITIES)
    setup_providers(monkeypatch, {"gemini": votes(**{"1": "B", "judge": "A"}), "openai": votes(**{"1": "A", "judge": "A"})})
    post(auth(student), paper, django_capture_on_commit_callbacks, mode="multi")
    a = answer(paper, 1)
    assert a.verification_status == "source_supported" and a.correct_option == "A"
    assert a.decision["agreement"] == "disagree" and a.decision["judge"]["answer"] == "A"
    assert AIJob.objects.get().decision_stats["settled_by_sources"] >= 1


def test_the_judge_cannot_choose_an_option_that_no_source_supports(auth, student, paper, monkeypatch, retrieval, django_capture_on_commit_callbacks):
    Web(monkeypatch, wiki={"Jaipur": JAIPUR})                       # the page supports A only
    q_with(paper, 1, CITIES)
    setup_providers(monkeypatch, {"gemini": votes(**{"1": "B", "judge": "B"}), "openai": votes(**{"1": "A", "judge": "B"})})
    post(auth(student), paper, django_capture_on_commit_callbacks, mode="multi")
    a = answer(paper, 1)
    assert a.correct_option == "A" and a.verification_status == "source_supported"      # sources, not the judge, decided
    assert any("sources (not votes)" in n for n in a.decision["notes"])


def test_a_provider_that_hits_its_limit_is_skipped_and_recorded(auth, student, paper, monkeypatch, django_capture_on_commit_callbacks):
    def limited(prompt, search):
        raise AIRateLimitError("limit", status=429)
    setup_providers(monkeypatch, {"gemini": votes(), "openai": limited})
    post(auth(student), paper, django_capture_on_commit_callbacks, mode="multi")
    a = answer(paper, 1)
    assert a.verification_status == "ai_suggested" and a.correct_option == "A"              # one provider answered: plain suggestion
    st = AIJob.objects.get().decision_stats["providers"]["openai"]
    assert st["failed"] == 1 and st["answered"] == 0 and st["error"]


def test_fast_mode_asks_one_provider_and_does_not_search(auth, student, paper, monkeypatch, retrieval, django_capture_on_commit_callbacks):
    web = Web(monkeypatch, wiki={"Jaipur": JAIPUR})
    ps = setup_providers(monkeypatch, {"gemini": votes(), "openai": votes()})
    post(auth(student), paper, django_capture_on_commit_callbacks, mode="fast")
    assert web.calls == [] and answer(paper, 1).verification_status == "ai_suggested"
    assert AIJob.objects.get().mode == "fast" and ps[1].calls is FakeProvider.calls


def test_repeated_questions_are_served_from_the_cache(auth, student, paper, monkeypatch, django_capture_on_commit_callbacks):
    n = {"openai": 0}

    def counting(prompt, search):
        n["openai"] += 1
        return votes()(prompt, search)
    setup_providers(monkeypatch, {"gemini": votes(), "openai": counting})
    c = auth(student)
    post(c, paper, django_capture_on_commit_callbacks, mode="multi")
    first = n["openai"]
    post(c, paper, django_capture_on_commit_callbacks, mode="multi", force=True)         # force=True asks again ...
    assert n["openai"] > first
    again = n["openai"]
    from apps.ai_services.models import AIJob as J
    J.objects.all().update(status="completed")
    post(c, paper, django_capture_on_commit_callbacks, mode="multi", only_uncertain=True)  # ... otherwise the cached vote is reused
    assert n["openai"] == again


# ---------------------------------------------------------------- settings / admin API
def test_default_mode_comes_from_the_admin_settings(paper):
    assert decision.resolve_mode("") == "research"
    cfg = AIEngineConfig.get()
    cfg.default_mode = "multi"
    cfg.save()
    assert decision.resolve_mode("") == "multi" and decision.resolve_mode("fast") == "fast" and decision.resolve_mode("bogus") == "multi"


def test_enabled_providers_respect_keys_primary_backup_and_limits(settings):
    open_paid_locks(settings)
    settings.AI_API_KEY, settings.AI_PROVIDER, settings.OPENAI_API_KEY, settings.ANTHROPIC_API_KEY = "g" * 12, "gemini", "o" * 12, ""
    assert providers.configured_names() == ["gemini", "openai"]
    cfg = AIEngineConfig.get()
    cfg.primary_provider, cfg.backup_provider = "openai", "gemini"
    cfg.save()
    assert decision.enabled_names() == ["openai", "gemini"]
    cfg.enabled_providers = ["gemini"]
    cfg.save()
    assert decision.enabled_names() == ["gemini"]                     # a provider the admin switched off is never asked
    cfg.enabled_providers, cfg.daily_request_limits = [], {"openai": 1}
    cfg.save()
    from apps.ai_services.models import AIProcessingLog
    AIProcessingLog.objects.create(feature="paper_answers", provider="openai", status="success")
    p, others = decision.pick_providers("multi")
    assert p.name == "gemini" and others == []                         # openai reached its daily limit


def test_legacy_ai_provider_and_key_still_work(settings):
    open_paid_locks(settings)
    settings.AI_PROVIDER, settings.AI_API_KEY, settings.GEMINI_API_KEY, settings.OPENAI_API_KEY = "openai", "k" * 12, "", ""
    assert providers.configured_names() == ["openai"] and providers.get_provider().name == "openai"


def test_engine_admin_api_is_admin_only_and_never_leaks_keys(auth, student, admin_user, settings):
    open_paid_locks(settings)
    settings.AI_API_KEY, settings.AI_PROVIDER, settings.OPENAI_API_KEY = "SECRET-GEMINI-KEY", "gemini", "SECRET-OPENAI-KEY"
    assert auth(student).get("/api/v1/ai/engine/").status_code == 403
    c = auth(admin_user)
    r = c.get("/api/v1/ai/engine/")
    assert r.status_code == 200 and "SECRET" not in r.content.decode()
    by = {p["name"]: p for p in r.json()["providers"]}
    assert by["gemini"]["configured"] and by["openai"]["configured"] and not by["anthropic"]["configured"] and r.json()["multi_ready"]
    assert "Free tier" in by["gemini"]["cost_note"] and "does NOT include API" in by["openai"]["cost_note"]
    r = c.patch("/api/v1/ai/engine/", {"default_mode": "multi", "primary_provider": "openai", "max_research_attempts": 3,
                                       "daily_request_limits": {"openai": 50}, "price_per_million_tokens": {"openai": 0.4}}, format="json")
    assert r.status_code == 200 and r.json()["config"]["default_mode"] == "multi" and r.json()["config"]["primary_provider"] == "openai"
    assert c.patch("/api/v1/ai/engine/", {"default_mode": "nope"}, format="json").status_code == 400
    assert c.patch("/api/v1/ai/engine/", {"daily_request_limits": {"evil": 5}}, format="json").status_code == 400
    assert c.patch("/api/v1/ai/engine/", {"max_research_attempts": 9}, format="json").status_code == 400


def test_test_one_provider_reports_a_missing_key_plainly(auth, admin_user, student, settings):
    settings.ANTHROPIC_API_KEY, settings.AI_API_KEY, settings.AI_PROVIDER = "", "", "gemini"
    assert auth(student).post("/api/v1/ai/engine/test/openai/").status_code == 403
    r = auth(admin_user).post("/api/v1/ai/engine/test/anthropic/")
    assert r.status_code == 200 and r.json()["ok"] is False and r.json()["code"] == "not_configured"


# ---------------------------------------------------------------- model discovery for the other providers
def test_claude_and_openai_models_are_discovered_not_hardcoded(monkeypatch):
    assert providers.rank_claude_models(["claude-opus-9", "claude-sonnet-9", "claude-haiku-8", "claude-haiku-9"])[0] == "claude-haiku-9"
    ranked = providers.rank_openai_models(["text-embedding-3", "gpt-9", "gpt-9-mini", "gpt-9-mini-2025-01-01", "whisper-1", "gpt-image-1", "o9"])
    assert ranked[0] == "gpt-9-mini" and "text-embedding-3" not in ranked and "gpt-image-1" not in ranked and "gpt-9-mini-2025-01-01" not in ranked

    class Resp:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return {"data": [{"id": "gpt-9"}, {"id": "gpt-9-mini"}]}
    monkeypatch.setattr(providers.requests, "get", lambda *a, **k: Resp())
    p = providers.OpenAICompatibleProvider("k" * 12)
    assert p.resolved_model == "gpt-9-mini"
    monkeypatch.setattr(providers.requests, "get", lambda *a, **k: (_ for _ in ()).throw(providers.requests.ConnectionError()))
    p2 = providers.OpenAICompatibleProvider("other-key-123")
    assert p2.resolved_model == "gpt-4o-mini"                          # only when the list cannot be read
    assert providers.OpenAICompatibleProvider("k" * 12, "my-model").resolved_model == "my-model"
