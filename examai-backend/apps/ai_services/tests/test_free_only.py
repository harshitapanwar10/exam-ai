"""FREE_ONLY_MODE: paid providers never receive a request. Providers are SIMULATED; a recorder replaces the network door (requests.post)."""
import pytest
from django.core.cache import cache

from apps.ai_services import decision, providers
from apps.ai_services.models import AIEngineConfig, AIJob
from apps.ai_services.providers import AIRateLimitError, AIResult

from .conftest import FakeProvider, answers_json
from .test_answer_key_flow import item, post

pytestmark = pytest.mark.django_db


class Net:
    """Records every POST. Replies like OpenAI so a leaked paid call would 'succeed' visibly."""
    def __init__(self, monkeypatch):
        self.hosts = []
        monkeypatch.setattr(providers.requests, "post", self)

    def __call__(self, url, **kw):
        self.hosts.append(url.split("/")[2])
        payload = kw["json"]

        class R:
            status_code, text = 200, ""
            def json(_):
                return {"model": "m", "choices": [{"message": {"content": answers_json([item(i, "A") for i in (1, 2, 3)])}}]}
        return R()


def gemini_script(prompt, search):
    return AIResult(answers_json([item(i, "A") for i in (1, 2, 3)]), [], "gem-1")


@pytest.fixture
def two_keys(settings, monkeypatch):
    """Gemini (free, simulated) + OpenAI key present."""
    class FakeGemini(FakeProvider):
        name, paid = "gemini", False
        def __init__(self, key, model="", base=""):
            super().__init__(gemini_script)
    monkeypatch.setitem(providers.PROVIDERS, "gemini", FakeGemini)
    settings.AI_PROVIDER, settings.AI_API_KEY, settings.GEMINI_API_KEY = "gemini", "g" * 12, ""
    settings.OPENAI_API_KEY, settings.ANTHROPIC_API_KEY, settings.FREEAI_API_KEY = "o" * 12, "a" * 12, ""
    cache.clear()


def test_free_only_is_the_default_and_blocks_paid_providers_everywhere(settings, two_keys):
    assert settings.FREE_ONLY_MODE is True and providers.free_only()
    assert providers.configured_names() == ["gemini", "openai", "anthropic"] and providers.usable_names() == ["gemini"]
    for n in ("openai", "anthropic"):
        with pytest.raises(providers.AIFreeOnlyBlocked):
            providers.build_provider(n)
    assert decision.enabled_names() == ["gemini"]
    from apps.ai_services.client import call_json
    paid = providers.OpenAICompatibleProvider("k" * 12)
    with pytest.raises(providers.AIFreeOnlyBlocked):                       # second gate: even a directly built paid provider is refused
        call_json(feature="x", system="s", prompt="p", provider=paid)


def test_no_paid_provider_receives_a_request_in_a_whole_multi_ai_job(auth, student, paper, monkeypatch, two_keys, django_capture_on_commit_callbacks):
    net = Net(monkeypatch)
    cfg = AIEngineConfig.get()
    cfg.primary_provider, cfg.enabled_providers = "openai", ["openai", "anthropic", "gemini"]      # the admin even tries to select them
    cfg.save()
    r = post(auth(student), paper, django_capture_on_commit_callbacks, mode="multi")
    assert r.status_code == 202
    assert net.hosts == []                                                                          # not one request left the server
    job = AIJob.objects.get()
    assert job.provider == "gemini" and list(job.decision_stats["providers"]) == ["gemini"] and job.processed == 3


def test_paid_providers_work_only_after_both_locks_are_opened(settings, monkeypatch, two_keys, auth, student, paper, django_capture_on_commit_callbacks):
    net = Net(monkeypatch)
    cfg = AIEngineConfig.get()
    cfg.free_only = False
    cfg.save()
    assert providers.free_only()                                                                    # the server lock (env default ON) still wins
    settings.FREE_ONLY_MODE = False
    assert not providers.free_only() and providers.usable_names() == ["gemini", "openai", "anthropic"]
    cfg.primary_provider, cfg.enabled_providers = "openai", ["openai"]
    cfg.save()
    post(auth(student), paper, django_capture_on_commit_callbacks, mode="fast")
    assert net.hosts == ["api.openai.com"]                                                          # only now does the paid provider get a request


def test_only_paid_keys_means_nothing_is_sent_and_the_message_says_why(settings, monkeypatch, auth, student, paper, django_capture_on_commit_callbacks):
    net = Net(monkeypatch)
    settings.AI_PROVIDER, settings.AI_API_KEY, settings.GEMINI_API_KEY = "openai", "o" * 12, ""
    settings.OPENAI_API_KEY, settings.ANTHROPIC_API_KEY, settings.FREEAI_API_KEY = "", "", ""
    r = post(auth(student), paper, django_capture_on_commit_callbacks, mode="research")
    assert r.status_code == 503 and net.hosts == []


def test_admin_cannot_unlock_paid_while_the_server_lock_is_on(auth, admin_user, settings, two_keys):
    c = auth(admin_user)
    r = c.get("/api/v1/ai/engine/").json()
    assert r["free_only"] == {"on": True, "locked_by_server": True}
    by = {p["name"]: p for p in r["providers"]}
    assert by["gemini"]["free"] and not by["gemini"]["blocked_by_free_only"]
    assert not by["openai"]["free"] and by["openai"]["blocked_by_free_only"] and by["anthropic"]["blocked_by_free_only"]
    assert not by["openai"]["enabled"]
    bad = c.patch("/api/v1/ai/engine/", {"free_only": False}, format="json")
    assert bad.status_code == 400 and "FREE_ONLY_MODE" in bad.content.decode()
    settings.FREE_ONLY_MODE = False
    assert c.patch("/api/v1/ai/engine/", {"free_only": False}, format="json").json()["free_only"]["on"] is False


def test_free_quota_exhaustion_pauses_the_provider_keeps_answers_and_resumes(auth, student, paper, monkeypatch, settings, two_keys, django_capture_on_commit_callbacks):
    settings.AI_ANSWER_BATCH_SIZE = 1
    state = {"n": 0, "limit": True}

    def script(prompt, search):
        state["n"] += 1
        if state["n"] > 1 and state["limit"]:
            raise AIRateLimitError("free limit", status=429)
        n = int(prompt.split('"id": ')[1].split(",")[0])
        return AIResult(answers_json([item(n, "A")]), [], "gem-1")
    monkeypatch.setitem(providers.PROVIDERS, "gemini", type("G", (FakeProvider,), {"name": "gemini", "paid": False, "__init__": lambda self, k, m="", b="": FakeProvider.__init__(self, script)}))
    net = Net(monkeypatch)
    c = auth(student)
    post(c, paper, django_capture_on_commit_callbacks, mode="research")
    job = AIJob.objects.get()
    assert job.processed == 1 and "did NOT switch to a paid service" in job.error                  # finished answer kept, clear message
    assert paper.questions.filter(answer__correct_option="A").count() == 1
    assert decision.exhausted("gemini")
    calls_after_first_run = state["n"]
    r = post(c, paper, django_capture_on_commit_callbacks, mode="research", only_missing=True)      # a new run while paused: no request at all
    assert r.status_code == 202 and AIJob.objects.latest("created_at").status == "failed" and "free AI quota is used up" in AIJob.objects.latest("created_at").error
    assert net.hosts == [] and state["n"] == calls_after_first_run                                                      # never fell back to OpenAI, never hammered Gemini
    state["limit"] = False
    decision.clear_exhausted()                                                                      # the free window has reset
    post(c, paper, django_capture_on_commit_callbacks, mode="research", only_missing=True)
    assert paper.questions.filter(answer__correct_option="A").count() == 3                          # resumed: only the missing ones were asked


def test_freeai_needs_an_explicit_model_and_counts_as_free(settings):
    settings.FREEAI_API_KEY, settings.FREEAI_BASE_URL, settings.FREEAI_MODEL = "k" * 12, "https://api.example-free.test/v1", ""
    assert "freeai" in providers.usable_names()
    p = providers.build_provider("freeai")
    assert p.paid is False
    with pytest.raises(providers.AIConfigurationError):
        p.resolved_model
    settings.FREEAI_MODEL = "llama-free-8b"
    assert providers.build_provider("freeai").resolved_model == "llama-free-8b"
    settings.FREEAI_BASE_URL = ""
    assert "freeai" not in providers.configured_names()                                             # a key without an endpoint is not usable
