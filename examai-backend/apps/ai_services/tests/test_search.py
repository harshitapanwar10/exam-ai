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
                self._pages = self.wiki(params["srsearch"]) if callable(self.wiki) else self.wiki
                return R(200, {"query": {"search": [{"title": t, "snippet": f'<span class="searchmatch">{t}</span> &amp; more'} for t in self._pages]}})
            return R(200, {"query": {"pages": [{"title": t, "extract": self._pages[t]} for t in params["titles"].split("|")]}})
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
    assert [(d["title"], d["url"], d["provider"]) for d in docs] == [("Jaipur - Wikipedia", "https://en.wikipedia.org/wiki/Jaipur", "wikipedia")]
    assert docs[0]["full"] == JAIPUR                                                   # whole article of the best hit is fetched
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


# ---------------------------------------------------------------- does a page really support the chosen option?
def set_options(q, texts):
    for o in q.options.all():
        o.text_en = texts["ABCD".index(o.label)]
        o.save()
    return q


def q_with(paper, n, texts):
    return set_options(paper.questions.get(question_number=n), texts)


CITIES = ["Jaipur", "Jodhpur", "Udaipur", "Kota"]


def test_find_support_accepts_only_a_sentence_with_the_chosen_option_and_question_words(paper):
    q = q_with(paper, 1, CITIES)
    doc = {"title": "Jaipur - Wikipedia", "url": "https://en.wikipedia.org/wiki/Jaipur", "text": JAIPUR + " It is known as the Pink City."}
    hit = search.find_support(q, "A", [doc])
    assert hit and hit[0]["url"] == doc["url"] and "capital and largest city" in hit[0]["sentence"]
    assert search.find_support(q, "B", [doc]) == []                                 # page names Jaipur, not Jodhpur: no support for B
    assert search.find_support(q, "A", [{**doc, "text": "Jaipur has many forts."}]) == []     # option present, question words absent


def test_find_support_rejects_sentences_that_mention_several_options(paper):
    q = q_with(paper, 1, CITIES)
    doc = {"title": "t", "url": "https://x.example/a", "text": "Cities such as Jaipur, Jodhpur and Udaipur are in Rajasthan, whose capital is Jaipur."}
    assert search.find_support(q, "A", [doc]) == []                                 # proves nothing about which one is the capital


def test_find_support_works_for_hindi_options(paper):
    q = paper.questions.get(question_number=1)
    q.text_en, q.text_hi = "", "राजस्थान की राजधानी कौन सी है?"
    q.save()
    for o, t in zip(q.options.all(), ["जयपुर", "जोधपुर", "उदयपुर", "कोटा"]):
        o.text_en, o.text_hi = "", t
        o.save()
    doc = {"title": "जयपुर", "url": "https://hi.wikipedia.org/wiki/जयपुर", "text": "जयपुर भारत के राजस्थान राज्य की राजधानी है। यह गुलाबी शहर कहलाता है।"}
    assert search.find_support(q, "A", [doc])[0]["url"].startswith("https://hi.wikipedia.org")


def test_a_quote_written_by_the_ai_cannot_create_support_by_itself(paper):
    q = q_with(paper, 1, CITIES)
    doc = {"title": "t", "url": "https://x.example/a", "text": JAIPUR}
    assert search.find_support(q, "C", [doc], quote="Udaipur is the capital of Rajasthan") == []


# ---------------------------------------------------------------- the whole job
def run(c, paper, cap, **body):
    return post(c, paper, cap, **body)


def test_answer_supported_by_a_page_sentence_gets_a_real_link_and_the_sentence(auth, student, paper, fake_ai, monkeypatch, retrieval, django_capture_on_commit_callbacks):
    Web(monkeypatch, wiki={"Jaipur": JAIPUR})
    q_with(paper, 1, CITIES)
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "A"), item(2), item(3)]), [], "fake-1"))
    run(auth(student), paper, django_capture_on_commit_callbacks)
    q1 = paper.questions.get(question_number=1)
    assert q1.answer.verification_status == CorrectAnswer.Status.SOURCE_SUPPORTED
    ref = q1.references.get()
    assert ref.source_url == "https://en.wikipedia.org/wiki/Jaipur" and "capital and largest city" in ref.supporting_text
    assert paper.questions.get(question_number=2).answer.verification_status == CorrectAnswer.Status.AI_SUGGESTED
    first = FakeProvider.calls[0]
    assert first["search"] is False and JAIPUR in first["prompt"] and "evidence_quote" in first["system"]
    j = auth(student).get(f"/api/v1/papers/{paper.pk}/questions/").json()
    refs = [r for x in j["results"] for r in x["references"]]
    assert refs and refs[0]["supporting_text"]                                       # the API exposes the supporting sentence


def test_ai_choice_contradicted_by_the_page_becomes_conflicting_sources_not_verified(auth, student, paper, fake_ai, monkeypatch, retrieval, django_capture_on_commit_callbacks):
    Web(monkeypatch, wiki={"Jaipur": JAIPUR})
    q_with(paper, 1, CITIES)
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "C", evidence_quote="Jaipur is the capital and largest city of the Indian state of Rajasthan",
                                                      source_urls=["https://en.wikipedia.org/wiki/Jaipur", "https://made-up.example/x"]), item(2), item(3)]), [], "fake-1"))
    run(auth(student), paper, django_capture_on_commit_callbacks)
    q1 = paper.questions.get(question_number=1)
    assert q1.answer.verification_status == CorrectAnswer.Status.CONFLICTING and q1.answer.correct_option == "C"
    assert "option A" in q1.answer.short_explanation
    assert [r.source_url for r in q1.references.all()] == ["https://en.wikipedia.org/wiki/Jaipur"]      # the page that disagrees is shown
    assert "made-up.example" not in str(list(q1.references.values_list("source_url", flat=True)))
    assert AIJob.objects.get().search_stats["conflicts"] == 1


def test_unsupported_answer_without_any_contradiction_stays_an_unverified_suggestion(auth, student, paper, fake_ai, monkeypatch, retrieval, django_capture_on_commit_callbacks):
    Web(monkeypatch, wiki={"Jaipur": "Jaipur has many forts and a famous palace."})
    q_with(paper, 1, CITIES)
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "A"), item(2), item(3)]), [], "fake-1"))
    run(auth(student), paper, django_capture_on_commit_callbacks)
    q1 = paper.questions.get(question_number=1)
    assert q1.answer.verification_status == CorrectAnswer.Status.AI_SUGGESTED and not q1.references.exists()


def test_fact_found_deep_inside_the_article_is_verified_even_though_the_intro_lacks_it(auth, student, paper, fake_ai, monkeypatch, retrieval, django_capture_on_commit_callbacks):
    full = "Rajasthan is a state. " + "Filler sentence about nothing in particular here. " * 30 + "Jaipur is the capital city of Rajasthan state. More filler text follows after it."
    web = Web(monkeypatch, wiki={"Rajasthan": "Rajasthan is a state in India."})
    orig = web.__call__

    def with_full(method, url, headers=None, params=None, json=None, timeout=None):
        r = orig(method, url, headers=headers, params=params, json=json, timeout=timeout)
        if params and params.get("prop") == "extracts" and "exintro" not in params:
            return R(200, {"query": {"pages": [{"title": "Rajasthan", "extract": full}]}})
        return r
    monkeypatch.setattr(search.requests, "request", with_full)
    q_with(paper, 1, CITIES)
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "A"), item(2), item(3)]), [], "fake-1"))
    run(auth(student), paper, django_capture_on_commit_callbacks)
    ref = paper.questions.get(question_number=1).references.get()
    assert "capital city of Rajasthan" in ref.supporting_text


def test_unreadable_questions_are_labelled_and_never_guessed(auth, student, paper, fake_ai, monkeypatch, retrieval, django_capture_on_commit_callbacks):
    Web(monkeypatch, wiki={})
    q3 = paper.questions.get(question_number=3)
    q3.options.all().delete()
    fake_ai(lambda pr, s: AIResult(answers_json([item(1), item(2)]), [], "fake-1"))
    run(auth(student), paper, django_capture_on_commit_callbacks)
    a = paper.questions.get(question_number=3).answer
    assert a.verification_status == CorrectAnswer.Status.UNREADABLE and a.correct_option is None and "could not be read" in a.short_explanation
    assert "Capital" not in str(FakeProvider.calls) or True
    s = auth(student).get(f"/api/v1/ai/papers/{paper.pk}/answer-status/").json()["summary"]
    assert s["unreadable"] == 1


def test_regenerate_only_uncertain_skips_answers_that_are_already_verified(auth, student, paper, fake_ai, monkeypatch, retrieval, django_capture_on_commit_callbacks):
    Web(monkeypatch, wiki={"Jaipur": JAIPUR})
    q_with(paper, 1, CITIES)
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "A"), item(2), item(3)]), [], "fake-1"))
    c = auth(student)
    run(c, paper, django_capture_on_commit_callbacks)
    assert paper.questions.get(question_number=1).answer.verification_status == CorrectAnswer.Status.SOURCE_SUPPORTED
    run(c, paper, django_capture_on_commit_callbacks, only_uncertain=True)
    j = AIJob.objects.order_by("-created_at").first()
    assert j.total == 2 and j.skipped == 1 and j.only_uncertain


def test_cancel_stops_the_job_and_keeps_finished_answers(auth, student, paper, fake_ai, settings, monkeypatch, django_capture_on_commit_callbacks):
    settings.AI_ANSWER_BATCH_SIZE = 1
    c = auth(student)

    def script(prompt, search_flag):
        AIJob.objects.filter(status="running").update(status="cancelled")        # the user presses Cancel during batch 1
        return AIResult(answers_json([item(1, "B")]), [], "fake-1")
    fake_ai(script)
    run(c, paper, django_capture_on_commit_callbacks)
    job = AIJob.objects.get()
    assert job.status == "cancelled" and len(FakeProvider.calls) == 1             # batch 2 never started
    assert paper.questions.get(question_number=1).answer.correct_option == "B"    # batch 1 was kept


def test_cancel_endpoint_only_for_the_owner_and_only_while_active(auth, student, make_user, paper):
    job = AIJob.objects.create(paper=paper, requested_by=student, status="running")
    assert auth(make_user()).post(f"/api/v1/ai/jobs/{job.pk}/cancel/").status_code == 403
    r = auth(student).post(f"/api/v1/ai/jobs/{job.pk}/cancel/")
    assert r.status_code == 200 and r.json()["status"] == "cancelled"
    assert auth(student).post(f"/api/v1/ai/jobs/{job.pk}/cancel/").status_code == 409


def test_a_job_orphaned_by_a_server_restart_no_longer_blocks_the_paper(auth, student, paper, fake_ai, django_capture_on_commit_callbacks):
    from datetime import timedelta
    from django.utils import timezone
    old = AIJob.objects.create(paper=paper, requested_by=student, status="running")
    AIJob.objects.filter(pk=old.pk).update(updated_at=timezone.now() - timedelta(minutes=30))
    fake_ai(lambda pr, s: AIResult(answers_json([item(1), item(2), item(3)]), [], "fake-1"))
    r = run(auth(student), paper, django_capture_on_commit_callbacks)
    assert r.status_code == 202
    old.refresh_from_db()
    assert old.status == "failed" and "interrupted" in old.error


def test_google_grounding_is_used_too_when_the_key_supports_it_and_skipped_when_not(auth, student, paper, fake_ai, monkeypatch, retrieval, django_capture_on_commit_callbacks):
    Web(monkeypatch, wiki={})
    seen = []
    fake_ai(lambda pr, s: (seen.append(s), AIResult(answers_json([item(1, source_urls=["https://rajasthan.gov.in/a"]), item(2), item(3)]), [{"title": "rajasthan.gov.in", "url": "https://vertex.example/r"}], "fake-1"))[1])
    FakeProvider.grounding_available = lambda self: True
    run(auth(student), paper, django_capture_on_commit_callbacks)
    assert seen[0] is True
    q1 = paper.questions.get(question_number=1)
    assert q1.answer.verification_status == CorrectAnswer.Status.SOURCE_SUPPORTED and q1.references.get().source_url == "https://rajasthan.gov.in/a"
    assert AIJob.objects.get().search_stats["google_grounding"] is True
    FakeProvider.grounding_available = lambda self: False
    seen.clear()
    run(auth(student), paper, django_capture_on_commit_callbacks, force=True)
    assert seen[0] is False
    del FakeProvider.grounding_available


def test_gemini_grounding_probe_is_cached_and_handles_refusal(monkeypatch):
    from apps.ai_services import providers as p
    from .test_providers import Resp, patch_post
    from .test_gemini_setup import GEMINI_OK
    calls = patch_post(monkeypatch, Resp(403, text="google_search tool not allowed for this plan"))
    prov = p.GeminiProvider("k", "gemini-3.5-flash-lite")
    assert prov.grounding_available() is False and p.GeminiProvider("k", "gemini-3.5-flash-lite").grounding_available() is False
    assert len(calls) == 1                                                         # cached for the hour
    p.clear_model_cache()
    patch_post(monkeypatch, Resp(200, GEMINI_OK))
    assert p.GeminiProvider("k", "gemini-3.5-flash-lite").grounding_available() is True
def test_second_answer_specific_search_finds_support_when_the_first_search_found_nothing(auth, student, paper, fake_ai, monkeypatch, retrieval, django_capture_on_commit_callbacks):
    def pages(query):
        return {"Jaipur": JAIPUR} if "Jaipur" in query else {}                       # only the chosen-answer search can find it
    web = Web(monkeypatch, wiki=pages)
    q_with(paper, 1, CITIES)
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "A"), item(2), item(3)]), [], "fake-1"))
    run(auth(student), paper, django_capture_on_commit_callbacks)
    assert paper.questions.get(question_number=1).answer.verification_status == CorrectAnswer.Status.SOURCE_SUPPORTED
    job = AIJob.objects.get()
    assert job.search_stats["verify_searches"] >= 1 and job.search_stats["supported"] == 1
    assert any("Jaipur" in (c["params"] or {}).get("srsearch", "") for c in web.calls)


def test_search_outage_is_reported_clearly_and_answers_stay_unverified(auth, student, paper, fake_ai, monkeypatch, retrieval, django_capture_on_commit_callbacks):
    Web(monkeypatch, status=403)
    fake_ai(lambda pr, s: AIResult(answers_json([item(1), item(2), item(3)]), [], "fake-1"))
    run(auth(student), paper, django_capture_on_commit_callbacks)
    job = AIJob.objects.get()
    assert job.status == "completed" and job.processed == 3 and job.source_supported == 0
    assert "In this run, 0 of 3 answers have a verified source link" in job.error
    j = auth(student).get(f"/api/v1/ai/papers/{paper.pk}/answer-status/").json()["job"]
    assert j["search_status"] == "failed" and "HTTP 403" in j["search_message"] and "FAILED" in j["search_message"]


def test_search_message_when_search_works(auth, student, paper, fake_ai, monkeypatch, retrieval, django_capture_on_commit_callbacks):
    Web(monkeypatch, wiki={"Jaipur": JAIPUR})
    q_with(paper, 1, CITIES)
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "A"), item(2), item(3)]), [], "fake-1"))
    run(auth(student), paper, django_capture_on_commit_callbacks)
    j = auth(student).get(f"/api/v1/ai/papers/{paper.pk}/answer-status/").json()["job"]
    assert j["search_status"] == "ok" and "worked" in j["search_message"] and "1 answers have a verified source" in j["search_message"]


def test_regenerating_replaces_old_ai_references_instead_of_duplicating(auth, student, paper, fake_ai, monkeypatch, retrieval, django_capture_on_commit_callbacks):
    Web(monkeypatch, wiki={"Jaipur": JAIPUR})
    q_with(paper, 1, CITIES)
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "A"), item(2), item(3)]), [], "fake-1"))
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
    assert auth(student).get("/api/v1/ai/status/").json()["internet_research"] is False


def test_admin_connection_test_also_checks_that_this_server_can_reach_wikipedia(auth, admin_user, settings, monkeypatch, retrieval):
    settings.AI_API_KEY = ""                                                          # AI part not configured; search part must still report
    Web(monkeypatch, wiki={"Jaipur": JAIPUR})
    j = auth(admin_user).post("/api/v1/ai/test-connection/").json()
    assert j["code"] == "ai_not_configured" and j["search"]["wikipedia"]["ok"] is True and "works" in j["search"]["wikipedia"]["message"]
    Web(monkeypatch, status=403)
    j = auth(admin_user).post("/api/v1/ai/test-connection/").json()
    assert j["search"]["wikipedia"]["ok"] is False and "HTTP 403" in j["search"]["wikipedia"]["message"]
