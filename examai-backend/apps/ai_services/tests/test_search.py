"""Free online evidence (Wikipedia / Tavily): parsing, caching, breaker, budget, and the retrieve-then-answer job."""
import pytest
import requests

from apps.ai_services import search
from apps.ai_services.models import AIJob, AIProcessingLog
from apps.ai_services.providers import AIResult
from apps.questions.models import CorrectAnswer

from .conftest import FakeProvider, answers_json
from .test_answer_key_flow import item, post

pytestmark = pytest.mark.django_db
JAIPUR = "Jaipur is the capital and largest city of the Indian state of Rajasthan."


class Web:
    """Scripted replacement for requests.request (the only door to the internet in search.py)."""
    def __init__(self, monkeypatch, wiki=None, tavily=None, status=200):
        self.calls, self.wiki, self.tavily, self.status = [], wiki or {}, tavily, status
        monkeypatch.setattr(search.requests, "request", self)

    def __call__(self, method, url, headers=None, params=None, json=None, timeout=None):
        self.calls.append({"method": method, "url": url, "params": params, "json": json, "headers": headers})
        if self.status != 200:
            return R(self.status, {})
        if "wikipedia.org" in url:
            if params.get("list") == "search":
                return R(200, {"query": {"search": [{"title": t, "snippet": f'<span class="searchmatch">{t}</span> &amp; more'} for t in self.wiki]}})
            return R(200, {"query": {"pages": [{"title": t, "extract": self.wiki[t]} for t in params["titles"].split("|")]}})
        if "tavily" in url:
            return R(200, {"results": self.tavily or []})
        raise AssertionError(url)


class R:
    def __init__(self, status, body):
        self.status_code, self._b, self.headers = status, body, {}

    def json(self):
        return self._b


@pytest.fixture
def retrieval(settings):
    settings.AI_SEARCH_MODE, settings.AI_SEARCH_WIKIPEDIA, settings.TAVILY_API_KEY = "retrieval", True, ""
    settings.AI_TAVILY_MONTHLY_BUDGET = 900


# ---------------------------------------------------------------- pure helpers
def test_keyword_queries_keep_the_specific_words():
    qs = search.keyword_queries("1. Which of the following is the capital of Rajasthan?")
    assert qs[0] == "capital Rajasthan" or "Rajasthan" in qs[0]
    assert "following" not in qs[0] and "Which" not in qs[0]
    hi = search.keyword_queries("राजस्थान की राजधानी कौन सी है?")
    assert hi and "राजस्थान" in hi[0] and "की" not in hi[0].split()
    assert search.keyword_queries("???") == []


def test_script_detection_and_norm():
    assert search.is_devanagari("राजस्थान") and not search.is_devanagari("Rajasthan")
    assert search.norm("  Jaipur,  the CAPITAL! ") == "jaipur the capital"


def test_official_ranking_helper():
    assert search.is_official("https://rpsc.rajasthan.gov.in/x") and search.is_official("https://ncert.nic.in/a")
    assert not search.is_official("https://en.wikipedia.org/wiki/Jaipur") and not search.is_official("https://evilgov.in.example.com/")


# ---------------------------------------------------------------- Wikipedia
def test_wikipedia_returns_real_urls_and_clean_text(monkeypatch):
    web = Web(monkeypatch, wiki={"Jaipur": JAIPUR})
    docs = search.wikipedia_search("Jaipur capital", "en")
    assert docs == [{"title": "Jaipur - Wikipedia", "url": "https://en.wikipedia.org/wiki/Jaipur", "text": docs[0]["text"], "provider": "wikipedia"}]
    assert JAIPUR in docs[0]["text"] and "<span" not in docs[0]["text"] and "&amp;" not in docs[0]["text"]
    assert "EXAMAI" in web.calls[0]["headers"]["User-Agent"]                      # Wikimedia asks for an identifying User-Agent


def test_wikipedia_no_hits_gives_empty_and_server_errors_raise_unavailable(monkeypatch):
    Web(monkeypatch, wiki={})
    assert search.wikipedia_search("zzzz", "en") == []
    Web(monkeypatch, status=503)
    with pytest.raises(search.SearchUnavailable):
        search.wikipedia_search("x", "en")


# ---------------------------------------------------------------- Tavily
def test_tavily_ranks_official_first_logs_the_call_and_sends_the_key_only_in_a_header(monkeypatch, settings):
    settings.TAVILY_API_KEY = "tvly-SECRET"
    web = Web(monkeypatch, tavily=[{"title": "Blog", "url": "https://blog.example.com/a", "content": "blog text"},
                                    {"title": "RPSC", "url": "https://rpsc.rajasthan.gov.in/n", "content": "official text"},
                                    {"title": "bad", "url": "javascript:alert(1)", "content": "x"}])
    docs = search.tavily_search("who is governor")
    assert [d["url"] for d in docs] == ["https://rpsc.rajasthan.gov.in/n", "https://blog.example.com/a"]
    assert web.calls[0]["headers"]["Authorization"] == "Bearer tvly-SECRET" and "tvly-SECRET" not in str(web.calls[0]["json"])
    assert AIProcessingLog.objects.filter(feature="search_tavily", status="success").count() == 1


def test_tavily_monthly_budget_stops_calls(monkeypatch, settings):
    settings.TAVILY_API_KEY, settings.AI_TAVILY_MONTHLY_BUDGET = "k", 1
    web = Web(monkeypatch, tavily=[{"title": "t", "url": "https://a.example/x", "content": "c"}])
    search.tavily_search("one")
    with pytest.raises(search.SearchUnavailable, match="budget"):
        search.tavily_search("two")
    assert len(web.calls) == 1                                                      # no request was sent over budget


# ---------------------------------------------------------------- Retriever
def test_retriever_caches_repeated_queries_and_never_raises(monkeypatch, retrieval, paper):
    web = Web(monkeypatch, wiki={"Jaipur": JAIPUR})
    r = search.Retriever()
    q1 = paper.questions.get(question_number=1)
    d1 = r.evidence_for(q1)
    n = len(web.calls)
    d2 = search.Retriever().evidence_for(q1)                                        # new job, same question -> served from cache
    assert d1 == d2 and len(web.calls) == n and d1[0]["id"] == "E1" and d1[0]["url"].endswith("/wiki/Jaipur")


def test_retriever_stops_after_repeated_failures_and_returns_no_evidence(monkeypatch, retrieval, paper):
    web = Web(monkeypatch, status=503)
    r = search.Retriever()
    for q in paper.questions.all():
        assert r.evidence_for(q) == []
    for _ in range(3):
        r.evidence_for(paper.questions.first())
    assert r.disabled_reason and not r.enabled
    n = len(web.calls)
    r.evidence_for(paper.questions.first())
    assert len(web.calls) == n                                                      # breaker open: no more requests


def test_retriever_off_when_nothing_is_enabled(settings, paper):
    settings.AI_SEARCH_WIKIPEDIA, settings.TAVILY_API_KEY = False, ""
    assert search.Retriever().evidence_for(paper.questions.first()) == []


# ---------------------------------------------------------------- the whole job
def run(c, paper, cap, **body):
    return post(c, paper, cap, **body)


def test_answer_backed_by_a_verbatim_quote_gets_a_real_link_and_source_supported(auth, student, paper, fake_ai, monkeypatch, retrieval, django_capture_on_commit_callbacks):
    Web(monkeypatch, wiki={"Jaipur": JAIPUR})
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "A", evidence_quote="capital and largest city of the Indian state of Rajasthan",
                                                      source_urls=["https://en.wikipedia.org/wiki/Jaipur"]), item(2), item(3)]), [], "fake-1"))
    run(auth(student), paper, django_capture_on_commit_callbacks)
    q1 = paper.questions.get(question_number=1)
    assert q1.answer.verification_status == CorrectAnswer.Status.SOURCE_SUPPORTED
    assert [r.source_url for r in q1.references.all()] == ["https://en.wikipedia.org/wiki/Jaipur"]
    assert paper.questions.get(question_number=2).answer.verification_status == CorrectAnswer.Status.AI_SUGGESTED
    assert not paper.questions.get(question_number=2).references.exists()
    first = FakeProvider.calls[0]
    assert first["search"] is False                                                  # no (unavailable) Gemini grounding attempt
    assert JAIPUR in first["prompt"] and "evidence_quote" in first["system"]        # evidence really reached the model


def test_invented_quote_or_invented_url_never_becomes_a_source(auth, student, paper, fake_ai, monkeypatch, retrieval, django_capture_on_commit_callbacks):
    Web(monkeypatch, wiki={"Jaipur": JAIPUR})
    fake_ai(lambda pr, s: AIResult(answers_json([
        item(1, "A", evidence_quote="Jaipur was founded by aliens in 1900", source_urls=["https://en.wikipedia.org/wiki/Jaipur"]),
        item(2, "B", evidence_quote="", source_urls=["https://made-up.example/page"]),
        item(3, "C", evidence_quote="short", source_urls=[])]), [], "fake-1"))
    run(auth(student), paper, django_capture_on_commit_callbacks)
    for q in paper.questions.all():
        assert q.answer.verification_status == CorrectAnswer.Status.AI_SUGGESTED and not q.references.exists()


def test_search_outage_still_gives_ai_suggestions_with_an_honest_note(auth, student, paper, fake_ai, monkeypatch, retrieval, django_capture_on_commit_callbacks):
    Web(monkeypatch, status=503)
    fake_ai(lambda pr, s: AIResult(answers_json([item(1), item(2), item(3)]), [], "fake-1"))
    run(auth(student), paper, django_capture_on_commit_callbacks)
    job = AIJob.objects.get()
    assert job.status == "completed" and job.processed == 3 and job.source_supported == 0
    assert "0 of 3 answers are backed by a source link" in job.error


def test_regenerating_replaces_old_ai_references_instead_of_duplicating(auth, student, paper, fake_ai, monkeypatch, retrieval, django_capture_on_commit_callbacks):
    Web(monkeypatch, wiki={"Jaipur": JAIPUR})
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "A", evidence_quote="capital and largest city of the Indian state", source_urls=[]), item(2), item(3)]), [], "fake-1"))
    c = auth(student)
    run(c, paper, django_capture_on_commit_callbacks)
    run(c, paper, django_capture_on_commit_callbacks, force=True)
    assert paper.questions.get(question_number=1).references.count() == 1


def test_gemini_grounding_path_is_kept_as_an_option(auth, student, paper, fake_ai, settings, django_capture_on_commit_callbacks):
    settings.AI_SEARCH_MODE = "grounding"
    fake_ai(lambda pr, s: AIResult(answers_json([item(1), item(2), item(3)]), [], "fake-1"))
    run(auth(student), paper, django_capture_on_commit_callbacks)
    assert FakeProvider.calls[0]["search"] is True and "evidence" not in FakeProvider.calls[0]["prompt"]


def test_status_endpoint_names_the_search_sources_without_calling_anything(auth, student, settings, fake_ai, retrieval):
    fake_ai(lambda pr, s: None)
    j = auth(student).get("/api/v1/ai/status/").json()
    assert j["internet_research"] is True and j["search"] == {"strategy": "retrieval", "sources": ["Wikipedia"]}
    settings.TAVILY_API_KEY = "k"
    assert auth(student).get("/api/v1/ai/status/").json()["search"]["sources"] == ["Wikipedia", "Tavily web search"]
    settings.AI_SEARCH_MODE = "off"
    j = auth(student).get("/api/v1/ai/status/").json()
    assert j["internet_research"] is False
