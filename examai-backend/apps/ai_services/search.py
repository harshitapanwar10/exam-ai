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
    # keep letters, digits AND combining marks (Devanagari vowel signs are marks; \w would split Hindi words apart)
    s = "".join(c if (c.isalnum() or unicodedata.category(c).startswith("M")) else " " for c in s)
    return " ".join(s.split())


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


# ------------------------------------------------------------------ does a retrieved page REALLY support the chosen option?
def _tokens(text):
    return norm(text).split()


def question_keywords(question):
    """Significant words of the question stem (EN and HI), stop-words removed."""
    words = []
    for stem in (question.text_en or "", question.text_hi or ""):
        stop = _HI_STOP if is_devanagari(stem) else _EN_STOP
        words += [w for w in _tokens(stem) if len(w) >= 3 and w not in stop and not w.isdigit()]
    return list(dict.fromkeys(words))


def _option_forms(question):
    forms = {}
    from apps.questions.parsing import split_script_runs
    for o in question.options.all():
        texts = [o.text_en, o.text_hi]
        for t in list(texts):
            two = split_script_runs(t or "") if t else None       # OCR left both languages in one cell: each block is a form too
            if two:
                texts += list(two)
        forms[o.label] = list(dict.fromkeys(n for n in (norm(t) for t in texts) if len(n) >= 2))
    return forms


def _split_sentences(text):
    return [x.strip() for x in re.split(r"(?<=[.!?\u0964])\s+|\n+", text or "") if len(x.strip()) >= 15]


def find_support(question, label, docs, quote=""):
    """Return [{url,title,sentence}] for pages that contain a SENTENCE that
       (1) contains the chosen option's text,  (2) contains none of the other options' text (otherwise it proves nothing),
       (3) shares >= 2 significant words with the question (1 if the question has only 1-2).
    A quote written by the AI is only a hint: it counts only if it literally occurs in a page and passes the same tests
    (without the shared-words rule). Deterministic; no AI involved, so it cannot be talked into a false 'source'."""
    forms = _option_forms(question)
    chosen = forms.get(label) or []
    if not chosen or not docs:
        return []
    others = [t for l, ts in forms.items() if l != label for t in ts if t not in chosen]
    kws = question_keywords(question)
    need = 1 if len(kws) <= 2 else 2
    qn = norm(quote)
    out = []
    for d in docs:
        if any(o["url"] == d["url"] for o in out):
            continue                                              # same page found by two searches
        for sent in _split_sentences(d.get("full") or d.get("text", "")):
            padded = f" {norm(sent)} "
            if not any(f" {c} " in padded for c in chosen) or any(f" {o} " in padded for o in others):
                continue
            prefixes = {w[:5] for w in _tokens(sent)}
            hits = sum(1 for k in kws if k[:5] in prefixes)
            if hits >= need or (len(qn) >= 15 and qn in norm(d.get("full") or d["text"]) and qn in padded):
                out.append({"url": d["url"], "title": d["title"], "sentence": sent[:300], **({"meta": d["meta"]} if d.get("meta") else {})})
                break
    return out[:2]


def find_conflicts(question, chosen, docs):
    """{label: support} for OTHER options that the retrieved pages support (so sources disagree with the AI's choice)."""
    out = {}
    for opt in question.options.all():
        if opt.label != chosen:
            hit = find_support(question, opt.label, docs)
            if hit:
                out[opt.label] = hit
    return out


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
def best_passages(full, keywords, extra="", n=4, limit=900):
    """The few sentences of a long article most related to the question (and to the option being checked)."""
    kw = [k[:5] for k in keywords]
    ex = norm(extra)
    scored = []
    for i, sent in enumerate(_split_sentences(full)):
        prefixes = {w[:5] for w in _tokens(sent)}
        score = sum(1 for k in kw if k in prefixes) + (2 if ex and f" {ex} " in f" {norm(sent)} " else 0)
        if score >= 2:
            scored.append((-score, i, sent))
    top = sorted(sorted(scored)[:n], key=lambda t: t[1])
    out, used = [], 0
    for _, _, sent in top:
        if used + len(sent) > limit:
            break
        out.append(sent)
        used += len(sent) + 1
    return " ".join(out)


def reshape(doc, keywords=None, extra=""):
    """Evidence text for the AI = best passages of the whole article + its intro. Verification still reads the whole article."""
    if not doc.get("full"):
        return doc
    passages = best_passages(doc["full"], keywords or [], extra)
    return {**doc, "text": clean_text(f"{passages} {doc.get('intro', '')}")[:1400]}


def wikipedia_search(query, lang="en", limit=3):
    """-> [{title,url,text,intro,full,provider}]. Free, keyless. `full` = whole article text of the best hit (<=40k chars)."""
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
    top = next(iter(snippets))
    try:                                                          # the whole article of the best hit: facts are rarely in the intro
        fullp = _get_json("GET", base, headers=hdr, params={"action": "query", "prop": "extracts", "explaintext": 1, "titles": top,
                                                             "redirects": 1, "format": "json", "formatversion": 2})
        pages = (fullp.get("query") or {}).get("pages") or []
        full = re.sub(r"\n*=+ [^=\n]+ =+\n*", "\n", (pages[0].get("extract") or "") if pages else "")[:40000]
    except SearchUnavailable:
        full = ""
    out = []
    for title, snip in snippets.items():
        intro = extracts.get(title, "")
        text = clean_text(f"{intro} {snip}")
        if text:
            d = {"title": f"{title} - Wikipedia", "url": f"https://{lang}.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}",
                 "text": text[:1400], "intro": intro, "provider": "wikipedia"}
            if title == top and full:
                d["full"] = full
            out.append(d)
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
                        "provider": "tavily", "date": str(r.get("published_date") or "")[:10]})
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

    def __init__(self, job=None, web=True):
        self.web, self.library_hits = web, 0                      # web=False: only the administrator's reference library is used
        self.job, self.requests, self.failures, self.disabled_reason = job, 0, 0, ""
        self.found, self.asked = 0, 0
        self.supported, self.verify_searches, self.conflicts, self.grounding = 0, 0, 0, False
        self.stats = {}                                          # {"wikipedia": {"requests","cached","failed","errors":{}} , "tavily": {...}}
        self.use_tavily = bool(settings.TAVILY_API_KEY)
        self.use_wiki = settings.AI_SEARCH_WIKIPEDIA

    @property
    def enabled(self):
        return self.web and (self.use_tavily or self.use_wiki) and not self.disabled_reason

    def _stat(self, kind):
        return self.stats.setdefault(kind.split("-")[0].replace("wiki", "wikipedia"),
                                     {"requests": 0, "cached": 0, "failed": 0, "errors": {}})

    def _call(self, kind, query, fn):
        st = self._stat(kind)
        if self.requests >= settings.AI_SEARCH_MAX_QUERIES_PER_JOB:
            self.disabled_reason = "search request limit for one job reached"
            raise SearchUnavailable(self.disabled_reason)
        try:
            value, was_cached = _cached(kind, query, fn)
        except SearchUnavailable as e:
            st["failed"] += 1
            st["errors"][str(e)] = st["errors"].get(str(e), 0) + 1
            self.failures += 1
            if self.failures >= 4:
                self.disabled_reason = "the search service kept failing"
            raise
        st["cached" if was_cached else "requests"] += 1
        if not was_cached:
            self.requests += 1
            if not getattr(settings, "TESTING", False):
                time.sleep(0.15)                                 # be polite to free services
        self.failures = 0
        return value

    def evidence_for(self, question):
        """-> up to 5 docs [{id,title,url,text,provider,official}] for one Question. Never raises."""
        self.asked += 1
        lib = []
        try:                                                     # 1) the administrator's reference library (books, papers, official keys)
            from apps.references.lookup import library_docs
            lib = library_docs(question)
        except Exception:                                        # noqa: BLE001 - the library must never break answer generation
            log.exception("reference library lookup failed")
        self.library_hits += bool(lib)
        if not self.enabled or len(lib) >= 2:                    # two good library passages are enough: save the free web quota
            self.found += bool(lib)
            return lib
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
        kws = question_keywords(question)
        for d in docs:
            if d["url"] in seen:
                continue
            seen.add(d["url"])
            out.append({**reshape(d, kws), "official": is_official(d["url"])})
        out.sort(key=lambda d: not d["official"])
        out = out[:4]
        for n, d in enumerate(out, 1):
            d["id"] = f"E{n}"
            d["text"] = d["text"][:1000]
        out = lib + out[:max(1, 5 - len(lib))]                   # library evidence always comes first (source priority)
        self.found += bool(out)
        return out

    def verification_docs(self, question, option_text):
        """Second, answer-specific search AFTER the AI chose an option: question keywords + the chosen option's words.
        Free Wikipedia only (never spends Tavily credits). Returns [] on any problem."""
        if not (self.enabled and self.use_wiki) or not (option_text or "").strip():
            return []
        stem = (question.text_en or question.text_hi or "").strip()
        kws = keyword_queries(stem)
        base = kws[-1] if kws else ""
        query = " ".join((base + " " + option_text.strip()).split()[:9])
        lang = "hi" if is_devanagari(option_text) or (not (question.text_en or "").strip() and is_devanagari(stem)) else "en"
        self.verify_searches += 1
        try:
            kws = question_keywords(question)
            return [{**reshape(d, kws, option_text), "official": is_official(d["url"]), "id": f"V{n}"}
                    for n, d in enumerate(self._call(f"wiki-{lang}", query, lambda: wikipedia_search(query, lang)), 1)]
        except SearchUnavailable as e:
            log.info("verification search skipped: %s", e)
            return []

    def summary(self):
        """Stored on the job so the website can say what happened (no secrets)."""
        sources = [n for n, on in (("wikipedia", self.use_wiki), ("tavily", self.use_tavily)) if on]
        if self.library_hits or not self.web:
            sources = ["reference library"] + sources
        return {"mode": "retrieval" if self.web else "library", "library_hits": self.library_hits, "sources": sources, "requests": self.requests, "questions": self.asked, "with_evidence": self.found,
                "verify_searches": self.verify_searches, "supported": self.supported, "conflicts": self.conflicts,
                "google_grounding": self.grounding, "paused": self.disabled_reason, "by_source": self.stats}


def test_search():
    """Live check used by the admin 'Test' button: can THIS server reach the free search service? Never raises."""
    out = {"wikipedia": {"enabled": settings.AI_SEARCH_WIKIPEDIA}, "tavily": {"enabled": bool(settings.TAVILY_API_KEY)}}
    if settings.AI_SEARCH_WIKIPEDIA:
        t0 = time.monotonic()
        try:
            docs = wikipedia_search("Jaipur Rajasthan capital", "en", limit=2)
            out["wikipedia"].update(ok=bool(docs), results=len(docs), ms=int((time.monotonic() - t0) * 1000),
                                    message=f"Wikipedia search works ({len(docs)} pages found)." if docs else "Wikipedia answered but returned no pages.")
        except SearchUnavailable as e:
            out["wikipedia"].update(ok=False, message=f"This server could not use Wikipedia search ({e}).")
    return out
