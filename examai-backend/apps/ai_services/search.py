"""Free online evidence for answering MCQs ("retrieve, then answer").

Why this exists: Gemini's own Google-Search grounding is not included in the free tier of current (3.x) models, so EXAMAI
searches by itself and hands the snippets to the model as *evidence*.

Sources (both genuinely free to use):
  * Wikipedia / Wikimedia public API  - no key, no account, no card; text is CC BY-SA, so every answer shows its URL.
  * Tavily (OPTIONAL)                  - free plan of 1,000 credits/month, no credit card; needs TAVILY_API_KEY. Official
                                         government / NCERT results are ranked first. Monthly budget is enforced here.
Nothing in this module can fail an answer job: any problem simply means "no evidence", and the answer is then honestly
labelled "AI suggestion - unverified". URLs come only from what the services returned; nothing is ever made up.
"""
import hashlib
import html
import logging
import re
import time
import unicodedata
from datetime import timedelta
from urllib.parse import quote, urlparse

import requests
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

log = logging.getLogger(__name__)
USER_AGENT = "EXAMAI/1.0 (student project; https://github.com/harshitapanwar10/exam-ai) python-requests"
OFFICIAL_SUFFIXES = ("gov.in", "nic.in", "ncert.gov.in", "rajasthan.gov.in", "india.gov.in", "edu.in", "ac.in")
_EN_STOP = set("""a an the of in on at to for from by with and or is are was were be been which what who whom whose where when how why
following below above given following correct incorrect true false statement statements among following following not is
these those this that it its as into than then there their they he she his her under during about after before between
choose select identify consider following following following following which one only both neither none all any
""".split())
_HI_STOP = set("""का की के है हैं था थे थी में से को पर और या एवं तथा कौन कौनसा कौनसी कौनसे क्या किस किसने किसका किसकी निम्न निम्नलिखित
में-से इनमें इनमें से सही गलत असत्य सत्य कथन दिए दिये गए गये गई कहाँ कब कितने कितना कितनी है। ।""".split())


class SearchUnavailable(Exception):
    """Search is switched off, over budget or failing: callers continue without evidence."""


def clean_text(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def norm(s):
    """Normalisation used when checking that a quote really occurs in a document."""
    s = unicodedata.normalize("NFC", s or "").casefold()
    return re.sub(r"[\W_]+", " ", s).strip()


def is_devanagari(text):
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum("\u0900" <= c <= "\u097f" for c in letters) / len(letters) > 0.4


def keyword_queries(text):
    """Turn a question stem into short keyword queries (Wikipedia search needs few, specific words)."""
    text = re.sub(r"^\s*(?:Q\.?\s*)?\d+\s*[.)-]\s*", "", text or "")
    words = [w for w in re.findall(r"[\w\u0900-\u097f]+", text) if len(w) > 1 or w.isdigit()]
    stop = _HI_STOP if is_devanagari(text) else _EN_STOP
    kept = [w for w in words if w.casefold() not in stop]
    if not kept:
        return []
    caps = [w for w in kept if w[:1].isupper() or w.isdigit()]
    others = sorted((w for w in kept if w not in caps), key=len, reverse=True)
    first = (caps + others)[:7]
    order = {w: i for i, w in enumerate(kept)}
    q1 = " ".join(sorted(first, key=lambda w: order[w]))
    q2 = " ".join(sorted((caps + others)[:3], key=lambda w: order[w]))
    return [q1] if q1 == q2 else [q1, q2]


def is_official(url):
    host = (urlparse(url).hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in OFFICIAL_SUFFIXES)


# ------------------------------------------------------------------ small HTTP helper (retries + politeness)
def _get_json(method, url, *, tries=2, **kw):
    testing = getattr(settings, "TESTING", False)
    last = "unknown error"
    for attempt in range(tries):
        try:
            r = requests.request(method, url, timeout=min(20, getattr(settings, "AI_TIMEOUT_SECONDS", 20)), **kw)
        except requests.RequestException as e:
            last = e.__class__.__name__
        else:
            if r.status_code < 400:
                try:
                    return r.json()
                except ValueError:
                    last = "unreadable response"
            else:
                last = f"HTTP {r.status_code}"
                if r.status_code not in (429, 500, 502, 503, 504):
                    break
                wait = min(10, float(r.headers.get("Retry-After", 2)) if str(r.headers.get("Retry-After", "")).isdigit() else 2)
                if attempt < tries - 1 and not testing:
                    time.sleep(wait)
                continue
        if attempt < tries - 1 and not testing:
            time.sleep(1)
    raise SearchUnavailable(last)


# ------------------------------------------------------------------ Wikipedia
def wikipedia_search(query, lang="en", limit=3):
    """-> [{title,url,text,provider}]  (text = article intro + matching snippet). Free, keyless."""
    base = f"https://{lang}.wikipedia.org/w/api.php"
    hdr = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    data = _get_json("GET", base, headers=hdr, params={"action": "query", "list": "search", "srsearch": query, "srlimit": limit,
                                                         "srprop": "snippet", "format": "json", "formatversion": 2})
    hits = (data.get("query") or {}).get("search") or []
    if not hits:
        return []
    snippets = {h["title"]: clean_text(h.get("snippet", "")) for h in hits if h.get("title")}
    ext = _get_json("GET", base, headers=hdr, params={"action": "query", "prop": "extracts", "exintro": 1, "explaintext": 1,
                                                        "exchars": 1000, "exlimit": limit, "titles": "|".join(snippets), "redirects": 1,
                                                        "format": "json", "formatversion": 2})
    extracts = {p.get("title"): clean_text(p.get("extract", "")) for p in (ext.get("query") or {}).get("pages") or []}
    out = []
    for title, snip in snippets.items():
        text = clean_text(f"{extracts.get(title, '')} {snip}")
        if text:
            out.append({"title": f"{title} - Wikipedia", "url": f"https://{lang}.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}",
                        "text": text[:1400], "provider": "wikipedia"})
    return out


# ------------------------------------------------------------------ Tavily (optional, free plan)
def _tavily_budget_left():
    from .models import AIProcessingLog
    start = timezone.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    used = AIProcessingLog.objects.filter(feature="search_tavily", created_at__gte=start).count()
    return settings.AI_TAVILY_MONTHLY_BUDGET - used


def tavily_search(query, limit=5, job=None):
    if _tavily_budget_left() <= 0:
        raise SearchUnavailable("monthly Tavily budget used up")
    from .models import AIProcessingLog
    t0 = time.monotonic()
    log_row = AIProcessingLog(feature="search_tavily", provider="tavily", job=job, prompt_chars=len(query))
    try:
        data = _get_json("POST", "https://api.tavily.com/search", headers={"Authorization": f"Bearer {settings.TAVILY_API_KEY}",
                         "Content-Type": "application/json", "User-Agent": USER_AGENT},
                         json={"query": query[:380], "search_depth": "basic", "max_results": limit, "include_answer": False})
        log_row.status = AIProcessingLog.Status.SUCCESS
    except SearchUnavailable as e:
        log_row.status, log_row.error = AIProcessingLog.Status.FAILED, str(e)
        raise
    finally:
        log_row.latency_ms = int((time.monotonic() - t0) * 1000)
        log_row.save()
    out = []
    for r in data.get("results") or []:
        url, text = r.get("url") or "", clean_text(r.get("content") or "")
        if url.startswith(("http://", "https://")) and text:
            out.append({"title": clean_text(r.get("title") or urlparse(url).hostname or url)[:200], "url": url, "text": text[:1400],
                        "provider": "tavily"})
    out.sort(key=lambda d: not is_official(d["url"]))          # official / NCERT / government first (stable)
    return out


# ------------------------------------------------------------------ orchestration
def _cached(kind, query, fn):
    key = "aisearch:v1:" + kind + ":" + hashlib.sha1(query.encode("utf-8")).hexdigest()
    hit = cache.get(key)
    if hit is not None:
        return hit, True
    value = fn()
    cache.set(key, value, settings.AI_SEARCH_CACHE_DAYS * 86400 if value else 6 * 3600)     # empty results: retry sooner
    return value, False


class Retriever:
    """One per answer job. Counts requests, trips a breaker after repeated failures, never raises."""

    def __init__(self, job=None):
        self.job, self.requests, self.failures, self.disabled_reason = job, 0, 0, ""
        self.found, self.asked = 0, 0
        self.use_tavily = bool(settings.TAVILY_API_KEY)
        self.use_wiki = settings.AI_SEARCH_WIKIPEDIA

    @property
    def enabled(self):
        return (self.use_tavily or self.use_wiki) and not self.disabled_reason

    def _call(self, kind, query, fn):
        if self.requests >= settings.AI_SEARCH_MAX_QUERIES_PER_JOB:
            self.disabled_reason = "search request limit for one job reached"
            raise SearchUnavailable(self.disabled_reason)
        try:
            value, was_cached = _cached(kind, query, fn)
        except SearchUnavailable:
            self.failures += 1
            if self.failures >= 4:
                self.disabled_reason = "the search service kept failing"
            raise
        if not was_cached:
            self.requests += 1
            if not getattr(settings, "TESTING", False):
                time.sleep(0.15)                                 # be polite to free services
        self.failures = 0
        return value

    def evidence_for(self, question):
        """-> up to 5 docs [{id,title,url,text,provider,official}] for one Question. Never raises."""
        self.asked += 1
        if not self.enabled:
            return []
        stem_en, stem_hi = (question.text_en or "").strip(), (question.text_hi or "").strip()
        stem = stem_en or stem_hi
        if not stem:
            return []
        docs = []
        if self.use_tavily:
            try:
                docs += self._call("tavily", stem[:300], lambda: tavily_search(stem[:300], job=self.job))
            except SearchUnavailable as e:
                log.info("tavily search skipped: %s", e)
        if self.use_wiki and len(docs) < 3:
            lang = "hi" if (not stem_en and is_devanagari(stem_hi)) else "en"
            for kw in keyword_queries(stem)[:2]:
                try:
                    found = self._call(f"wiki-{lang}", kw, lambda kw=kw: wikipedia_search(kw, lang))
                except SearchUnavailable as e:
                    log.info("wikipedia search skipped: %s", e)
                    break
                docs += found
                if found:
                    break
        seen, out = set(), []
        for d in docs:
            if d["url"] in seen:
                continue
            seen.add(d["url"])
            out.append({**d, "official": is_official(d["url"])})
        out.sort(key=lambda d: not d["official"])
        out = out[:5]
        for n, d in enumerate(out, 1):
            d["id"] = f"E{n}"
        self.found += bool(out)
        return out
