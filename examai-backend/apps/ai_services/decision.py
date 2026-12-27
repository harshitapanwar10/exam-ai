"""Multi-AI decision engine.

Principles (enforced in code, not only in prompts):
  * every configured provider answers on its own; none sees another provider's answer in the first round;
  * agreement between AIs is shown as "AI agreement" and is NEVER shown as verified - only a source page that really
    contains the chosen option (search.find_support) can make an answer "Verified with sources";
  * when the AIs disagree we do not count votes: we research every disputed option, ask a judge again with that evidence, and
    accept its choice only if a source page supports it; otherwise the question is marked "AI disagreement" for manual review;
  * a provider that fails or hits its limit is skipped and recorded, never faked.
"""
import hashlib
import json
import logging
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from . import providers, search
from .client import call_json
from .models import AIEngineConfig, AIProcessingLog

log = logging.getLogger(__name__)
MODES = ("fast", "research", "multi")


# ------------------------------------------------------------------ configuration
def resolve_mode(requested: str = "") -> str:
    m = (requested or "").lower()
    return m if m in MODES else AIEngineConfig.get().default_mode


def used_today(name: str) -> int:
    return AIProcessingLog.objects.filter(provider=name, created_at__gte=timezone.now() - timedelta(hours=24)).count()


def limit_reached(name: str, config=None) -> bool:
    lim = ((config or AIEngineConfig.get()).daily_request_limits or {}).get(name)
    return bool(lim) and used_today(name) >= int(lim)


COOLDOWN_MINUTES = 60


def mark_exhausted(name: str):
    """A free provider said 'limit reached': stop asking it for a while. We never move to a paid provider instead."""
    cache.set(f"exhausted:{name}", timezone.now().isoformat(), COOLDOWN_MINUTES * 60)


def exhausted(name: str) -> bool:
    return cache.get(f"exhausted:{name}") is not None


def paused_minutes_left(name: str) -> int:
    """Minutes until a paused provider is asked again (0 when it is not paused)."""
    from django.utils.dateparse import parse_datetime
    raw = cache.get(f"exhausted:{name}")
    t = parse_datetime(raw) if raw else None
    if not t:
        return 0
    return max(0, int(COOLDOWN_MINUTES - (timezone.now() - t).total_seconds() // 60))


def clear_exhausted(name: str = ""):
    for n in ([name] if name else list(providers.PROVIDERS)):
        cache.delete(f"exhausted:{n}")


def enabled_names(config=None) -> list[str]:
    """Providers that have a key, may be used (free-only), AND are switched on by the admin: primary first, then backup, then the rest."""
    config = config or AIEngineConfig.get()
    have = providers.usable_names()
    on = [n for n in (config.enabled_providers or have) if n in have]
    order = [n for n in (config.primary_provider, config.backup_provider) if n in on]
    return order + [n for n in on if n not in order]


def pick_providers(mode: str, config=None):
    """-> (primary, [others]). 'others' is only filled in multi mode. Raises AIConfigurationError if nothing can answer."""
    config = config or AIEngineConfig.get()
    names = [n for n in enabled_names(config) if not limit_reached(n, config) and not exhausted(n)]
    if not names:
        if any(exhausted(n) for n in enabled_names(config)):
            raise providers.AIConfigurationError("The free AI quota is used up for now. EXAMAI paused it and did NOT switch to a paid service. "
                                                 f"Your finished answers are kept; press 'Retry missing / failed' in about {COOLDOWN_MINUTES} minutes (free limits reset by the minute/day).")
        if providers.usable_names():
            raise providers.AIConfigurationError("Every AI provider is switched off or has reached the daily limit set in the admin "
                                                 "settings. Change the settings or try again tomorrow.")
        if providers.configured_names():
            raise providers.AIFreeOnlyBlocked("Only paid AI providers have keys, and EXAMAI is in free-only mode, so nothing was sent. Add a free "
                                              "provider (a Gemini key in AI_API_KEY).")
        return providers.get_provider(), []                  # raises the usual 'not configured' error
    primary = providers.build_provider(names[0])
    return primary, ([providers.build_provider(n) for n in names[1:]] if mode == "multi" else [])


# ------------------------------------------------------------------ asking providers
def fingerprint(q) -> str:
    raw = json.dumps([search.norm(q.text_en or ""), search.norm(q.text_hi or ""),
                      [[o.label, search.norm(o.text_en or ""), search.norm(o.text_hi or "")] for o in q.options.all()]], ensure_ascii=False)
    return hashlib.sha1(raw.encode()).hexdigest()


def cache_key(provider_name, q, evidence_on):
    return f"vote:{provider_name}:{int(bool(evidence_on))}:{fingerprint(q)}"


def ask_others(others, batch, system, prompt, validate, *, job, paper, user, stats, evidence_on, force):
    """Ask every extra provider the same batch. -> {provider_name: {i: cleaned}}  (a failed provider is simply missing)."""
    out = {}
    for p in list(others):
        s = stats.setdefault("providers", {}).setdefault(p.name, {"asked": 0, "answered": 0, "failed": 0, "cached": 0, "error": ""})
        cached, todo = {}, []
        for i, q in batch:
            hit = None if force else cache.get(cache_key(p.name, q, evidence_on))
            if hit is not None:
                cached[i] = hit
                s["cached"] += 1
            else:
                todo.append((i, q))
        got = dict(cached)
        if todo:
            if limit_reached(p.name):
                s["error"] = "daily limit set by the administrator reached"
                others.remove(p)
                continue
            try:
                data, result = call_json(feature="paper_answers", system=system, prompt=prompt(todo), user=user, search=False,
                                         paper=paper, job=job, provider=p)
                cleaned = validate(data, todo)
            except (providers.AIKeyError, providers.AIModelError, providers.AIRateLimitError) as e:
                if isinstance(e, providers.AIRateLimitError):
                    mark_exhausted(p.name)
                s["failed"] += 1
                s["error"] = str(e)[:200]
                others.remove(p)                       # the next batches would fail the same way: stop asking this provider
                continue
            except (providers.AIProviderError, providers.AIInvalidResponse) as e:
                s["failed"] += 1
                s["error"] = str(e)[:200]
                continue
            model = result.model or providers.model_label(p)
            for i, q in todo:
                item = cleaned.get(i) or {"answer": None, "confidence": None, "explanation_en": "", "short": "", "other": {}}
                item = {**item, "model": model}
                got[i] = item
                cache.set(cache_key(p.name, q, evidence_on), item, settings.AI_SEARCH_CACHE_DAYS * 86400)
        s["asked"] += len(batch)
        s["answered"] += sum(1 for v in got.values() if v.get("answer"))
        out[p.name] = got
    return out


# ------------------------------------------------------------------ deciding
def option_text(q, label):
    o = next((o for o in q.options.all() if o.label == label), None)
    if o is None:
        return ""
    return (o.text_en or o.text_hi) if (q.text_en or "").strip() else (o.text_hi or o.text_en)


def vote_record(v):
    return {"answer": v.get("answer"), "confidence": v.get("confidence"), "model": v.get("model", ""),
            "explanation": (v.get("explanation_en") or v.get("short") or "")[:600]}


JUDGE_RULES = """
Independent AI answers to this question DISAGREE. You are the judge. Re-read the question and every option carefully.
- Use the "evidence" and your own reliable knowledge. Do not pick an option just because several AIs chose it.
- The "disagreement" field lists each AI's choice and reasoning; they may all be wrong.
- If the question is ambiguous, or you cannot be sure which option is right, set "answer" to null and "needs_manual" to true.
- If you answer, "evidence_quote" must be ONE exact sentence copied from an evidence text that supports your option, else leave it empty."""


def judge(q, votes, docs, provider_list, *, job, paper, user, attempts, validate_fn, payload_fn):
    """Ask a judge again with the disputed facts. -> (cleaned item|None, provider name|None, calls made)."""
    calls = 0
    for p in provider_list[:max(1, attempts)]:
        disputed = {n: {"answer": v["answer"], "reasoning": (v.get("explanation_en") or v.get("short") or "")[:400]} for n, v in votes.items() if v}
        body = payload_fn(1, q, docs)
        body["disagreement"] = disputed
        try:
            calls += 1
            data, result = call_json(feature="paper_answers", system=JUDGE_RULES, prompt="Judge this question.\n" + json.dumps([body], ensure_ascii=False),
                                     user=user, search=False, paper=paper, job=job, provider=p)
            item = validate_fn(data, [(1, q)]).get(1)
        except providers.AIError as e:
            log.info("judge %s failed: %s", p.name, e)
            continue
        if item and item.get("answer"):
            item["model"] = result.model or providers.model_label(p)
            return item, p.name, calls
    return None, None, calls


def resolve(q, i, votes, primary_name, docs, retriever, judges, ctx):
    """Combine the providers' answers for one question.

    votes: {provider: cleaned item}.  Returns (item, support, conflict, agreement, record) where agreement is
    None | "agree" | "disagree", item["answer"] may be None (=> manual review) and support are verified source references.
    """
    record = {"mode": "multi", "providers": {n: vote_record(v) for n, v in votes.items()}, "agreement": "single", "notes": []}
    answered = {n: v for n, v in votes.items() if v and v.get("answer")}
    first = answered.get(primary_name) or next(iter(answered.values()), None)
    if first is None:
        record["agreement"] = "none"
        return (votes.get(primary_name) or next(iter(votes.values())), [], None, None, record)
    distinct = {v["answer"] for v in answered.values()}
    abstained = [n for n, v in votes.items() if not v.get("answer")]
    if abstained:
        record["notes"].append("These providers were not sure and gave no answer: " + ", ".join(abstained) + ".")

    def evaluate(item, pool):
        sup, con = (None if retriever is None else []), None
        if retriever is not None:
            sup = search.find_support(q, item["answer"], pool, item.get("quote", ""))
            con = search.find_conflicts(q, item["answer"], pool) or None
        return sup, con

    if len(answered) < 2:
        support, conflict = evaluate(first, docs)
        return first, support, conflict, None, record
    if len(distinct) == 1:
        record["agreement"] = "agree"
        support, conflict = evaluate(first, docs)
        record["notes"].append(f"{len(answered)} AI providers independently chose option {first['answer']}. "
                               + ("A source page supports it." if support else "No source page was found for it, so it is NOT verified."))
        return first, support, conflict, "agree", record

    # --- the providers disagree: research each disputed option, then judge with evidence
    record["agreement"] = "disagree"
    pool = list(docs)
    if retriever is not None:
        for label in sorted(distinct):
            pool += retriever.verification_docs(q, option_text(q, label))
    supported = {}
    for label in sorted(distinct):
        s = search.find_support(q, label, pool) if retriever is not None else []
        if s:
            supported[label] = s
    record["supported_options"] = sorted(supported)
    chosen, support, conflict = None, [], None
    if retriever is not None and pool:
        item, judge_name, calls = judge(q, votes, pool[:6], judges, attempts=ctx["attempts"], job=ctx["job"], paper=ctx["paper"],
                                        user=ctx["user"], validate_fn=ctx["validate"], payload_fn=ctx["payload"])
        record["judge"] = {"provider": judge_name, "answer": item["answer"] if item else None, "calls": calls}
        if item:
            s = search.find_support(q, item["answer"], pool, item.get("quote", ""))
            if s:
                chosen, support = item, s
                conflict = search.find_conflicts(q, item["answer"], pool) or None
    if chosen is None and len(supported) == 1:
        label = next(iter(supported))
        chosen = {**next(v for v in answered.values() if v["answer"] == label)}
        support = supported[label]
        conflict = search.find_conflicts(q, label, pool) or None
        record["notes"].append(f"Only option {label} is backed by a source page, so sources (not votes) decided.")
    if chosen is None:
        views = "; ".join(f"{n}: {v['answer']}" for n, v in answered.items())
        record["notes"].append("The AI providers disagreed and no source page settled it.")
        return ({"answer": None, "confidence": None, "short": f"AI providers disagree ({views}); no source settled it. Please check manually.",
                 "explanation_en": "The AI providers chose different options and the research found no source that supports one of them.\n\n"
                 + "\n".join(f"- {n} chose {v['answer']}: {(v.get('explanation_en') or v.get('short') or '')[:300]}" for n, v in answered.items()),
                 "explanation_hi": "", "urls": [], "quote": "", "subject": first.get("subject"), "topic": first.get("topic"),
                 "difficulty": first.get("difficulty"), "other": {}}, [], None, "disagree", record)
    record["notes"].append(f"Disagreement settled by evidence: option {chosen['answer']}.")
    return chosen, support, conflict, "disagree", record
