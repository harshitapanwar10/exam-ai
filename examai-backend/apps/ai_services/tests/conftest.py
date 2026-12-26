import json

import pytest

from apps.ai_services import providers
from apps.question_papers.models import UploadedPaper
from apps.questions.models import Question, QuestionOption


class FakeProvider(providers.BaseProvider):
    """Scripted provider: `script` is a callable(prompt, search) -> AIResult or raises."""
    name, default_model, supports_sources = "fake", "fake-1", True
    calls = []

    def __init__(self, script):
        super().__init__("k"); self.script = script

    def generate(self, system, prompt, *, search=False):
        FakeProvider.calls.append({"system": system, "prompt": prompt, "search": search})
        return self.script(prompt, search)


def answers_json(items):
    return json.dumps({"answers": items})


@pytest.fixture(autouse=True)
def _no_real_network_and_fresh_model_cache(monkeypatch):
    """Tests must never reach Google: model-list GETs fail unless a test installs its own fake."""
    import requests
    providers.clear_model_cache()
    from django.conf import settings as dj
    from apps.ai_services import search
    monkeypatch.setattr(dj, "AI_SEARCH_MODE", "grounding", raising=False)      # legacy behaviour for older tests; new tests opt in to "retrieval"

    def refuse_search(*a, **k):
        raise requests.ConnectionError("network disabled in tests")
    monkeypatch.setattr(search.requests, "request", refuse_search)

    def refuse(*a, **k):
        raise requests.ConnectionError("network disabled in tests")
    monkeypatch.setattr(providers.requests, "get", refuse)
    yield
    providers.clear_model_cache()


@pytest.fixture
def fake_ai(monkeypatch):
    FakeProvider.calls = []
    holder = {}

    def install(script):
        holder["p"] = FakeProvider(script)
        monkeypatch.setattr(providers, "get_provider", lambda: holder["p"])
        return FakeProvider
    return install


@pytest.fixture
def paper(student):
    p = UploadedPaper.objects.create(uploaded_by=student, title="P", original_filename="a.pdf", storage_location="x",
                                     file_format="pdf", file_size=1, content_hash="a" * 64, status="awaiting_verification")
    for n, txt in enumerate(["Capital of Rajasthan?", "Largest district?", "National bird?"], 1):
        q = Question.objects.create(paper=p, question_number=n, text_en=txt)
        for l, t in zip("ABCD", ["w", "x", "y", "z"]):
            QuestionOption.objects.create(question=q, label=l, text_en=t)
    return p
