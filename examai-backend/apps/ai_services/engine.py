"""Answer generation for extracted questions.

Honesty rules enforced here (not in the prompt alone):
  * the model may answer null / needs_manual - that is stored as Needs Manual Verification, never guessed;
  * an answer is 'Source Supported' only if (a) the provider REPORTED search sources and the model cited a URL whose
    domain is among them, or (b) EXAMAI's own search retrieved a document and the model's quote REALLY occurs in that
    document's text (checked here, character-normalised); otherwise it is 'AI Suggested';
  * nothing produced here can become 'Officially Verified' (humans only);
  * model confidence is stored but never used to upgrade a status;
  * human-verified / corrected / disputed / key-supplied answers are not overwritten unless force=True.
"""
import json
import logging
from urllib.parse import urlparse

from django.db import transaction
from django.utils import timezone

from apps.notifications.models import Notification
from apps.notifications.services import notify
from apps.questions.models import AnswerHistory, CorrectAnswer, Question
from apps.questions.services import add_reference, apply_answer, domain_of
from apps.subjects.models import Subject, Topic

from . import datecheck, decision, mathcheck, providers, search
from .client import call_json
from .models import AIJob

log = logging.getLogger(__name__)
Status, Source = CorrectAnswer.Status, CorrectAnswer.Source

SYSTEM_PROMPT = """You are an exam-answer assistant for Indian government recruitment exams (RPSC, RSSB/RSMSSB, REET, \
Patwar, LDC, Rajasthan Police, CET). Questions may be in Hindi, English or both.
Rules you MUST follow:
- Pick the correct option ONLY if you are genuinely sure. If you are not sure, or the question is ambiguous, incomplete, \
depends on a missing figure, or the facts may have changed, set "answer" to null and "needs_manual" to true. Never guess.
- Prefer official sources (rpsc.rajasthan.gov.in, rssb.rajasthan.gov.in, official notifications, NCERT, Rajasthan government \
educational resources). When you used a source, list its full URL in "source_urls". Never invent URLs.
- When you set needs_manual, put the reason in "short_explanation" (for example "options unreadable", "needs current data").
- "confidence" is your own certainty from 0 to 1. It is not proof of correctness.
- Keep explanations short and factual. Provide explanation_en and, when the question has Hindi text, explanation_hi.
- For arithmetic/maths questions put ONE plain expression in "calculation" (numbers, + - * / ** ( ) and sqrt() only), else "". EXAMAI recomputes it with code.
- "subject"/"topic": a short name or null. "difficulty": easy|medium|hard|null.
Return ONLY a JSON object: {"answers":[{"id":<int>,"answer":"A"|null,"confidence":0.0,"needs_manual":false,\
"explanation_en":"","explanation_hi":"","short_explanation":"","other_options":{"B":"why B is wrong"},"calculation":"","source_urls":[],"subject":null,"topic":null,"difficulty":null}]}"""


# ------------------------------------------------------------------ prompt + validation
def question_payload(i: int, q: Question) -> dict:
    return {"id": i, "question_en": q.text_en, "question_hi": q.text_hi,
            "options": {o.label: {"en": o.text_en, "hi": o.text_hi} for o in q.options.all()}}


EVIDENCE_RULES = """
Some questions include "evidence": web-search snippets [{"id","title","url","text"}] retrieved for that question (Wikipedia, and \
official / NCERT pages when available). Evidence can be irrelevant or wrong. Rules:
- Use evidence only if it really answers the question. If you rely on it, set "evidence_quote" to ONE exact, verbatim sentence or \
phrase (15-300 characters, copied character for character) from an evidence "text" that supports your answer, and put that \
evidence "url" in "source_urls".
- NEVER write a quote that is not literally in the evidence and NEVER cite a url that is not in the evidence. If the evidence does \
not support your answer, leave "evidence_quote" empty and "source_urls" empty; the answer is then shown as an unverified AI suggestion.
- Missing or irrelevant evidence is NOT a reason for needs_manual: ignore it and answer from your own knowledge if you are sure.
- Evidence whose "id" starts with L comes from the administrator's reference library (books, official keys, previous-year papers). \
It has the HIGHEST priority: prefer it over web evidence and over your own memory, and quote it.
- If the evidence contradicts what you know, or facts may have changed (current affairs), set needs_manual to true.
- If a question has "reference_answer", that option is printed as the answer in a reference document. Explain simply why it is correct \
(in English and Hindi) and do not contradict it.
Add "evidence_quote":"" to every answer object."""


def question_payload_with_evidence(i, q, evidence):
    d = question_payload(i, q)
    if evidence:
        d["evidence"] = [{"id": e["id"], "title": e["title"], "url": e["url"], "text": e["text"]} for e in evidence]
        if getattr(q, "library_hint", None):
            d["reference_answer"] = q.library_hint
    return d


def build_prompt(batch, evidence=None) -> str:
    if evidence is None:
        return "Answer these questions.\n" + json.dumps([question_payload(i, q) for i, q in batch], ensure_ascii=False)
    return "Answer these questions.\n" + json.dumps([question_payload_with_evidence(i, q, evidence.get(i)) for i, q in batch], ensure_ascii=False)


def search_strategy(provider) -> str:
    """retrieval = EXAMAI searches and supplies evidence | grounding = the provider's own web search | none."""
    from django.conf import settings
    if not settings.AI_WEB_SEARCH or settings.AI_SEARCH_MODE == "off":
        return "none"
    if settings.AI_SEARCH_MODE == "grounding":
        return "grounding" if provider.supports_sources else "none"
    if settings.AI_SEARCH_MODE == "retrieval":
        return "retrieval"
    return "grounding" if provider.name == "anthropic" else "retrieval"      # auto


def validate_answers(data, batch) -> dict:
    """-> {id: cleaned dict}. Anything malformed or out-of-range is dropped (that question then needs manual review)."""
    if not isinstance(data, dict) or not isinstance(data.get("answers"), list):
        raise providers.AIInvalidResponse("Response is missing the 'answers' list.")
    labels = {i: {o.label for o in q.options.all()} for i, q in batch}
    out = {}
    for item in data["answers"]:
        if not isinstance(item, dict):
            continue
        i = item.get("id")
        if not isinstance(i, int) or isinstance(i, bool) or i not in labels or i in out:
            continue
        ans = item.get("answer")
        ans = ans.strip().upper() if isinstance(ans, str) else None
        invalid_letter = ans is not None and ans not in labels[i]
        if ans not in labels[i]:
            ans = None
        try:
            conf = float(item.get("confidence")) if item.get("confidence") is not None else None
            conf = None if conf is None else max(0.0, min(1.0, conf))
        except (TypeError, ValueError):
            conf = None
        diff = item.get("difficulty") if item.get("difficulty") in ("easy", "medium", "hard") else None
        out[i] = {
            "answer": None if item.get("needs_manual") is True else ans,
            "confidence": conf,
            "explanation_en": str(item.get("explanation_en") or "")[:4000],
            "explanation_hi": str(item.get("explanation_hi") or "")[:4000],
            "short": (str(item.get("short_explanation") or "")
                      or (f"The AI picked option {item.get('answer')}, which does not exist for this question, so no answer was trusted." if invalid_letter
                          else "The AI was not sure enough to pick an option, so nothing was guessed." if (ans is None) else ""))[:500],
            "urls": [u for u in (item.get("source_urls") or []) if isinstance(u, str)][:5],
            "quote": str(item.get("evidence_quote") or "")[:400],
            "calc": str(item.get("calculation") or "")[:200],
            "other": {str(k).strip().upper(): str(v)[:300] for k, v in (item.get("other_options") or {}).items()
                      if isinstance(item.get("other_options"), dict) and str(k).strip().upper() in labels[i]} if isinstance(item.get("other_options"), dict) else {},
            "subject": item.get("subject") if isinstance(item.get("subject"), str) else None,
            "topic": item.get("topic") if isinstance(item.get("topic"), str) else None,
            "difficulty": diff,
        }
    return out


def grounded_references(urls, provider_sources) -> list[dict]:
    """Keep only model-cited URLs that the provider's own search actually returned (matched by domain)."""
    allowed = set()
    for s in provider_sources:
        allowed.add(domain_of(s.get("url", "")))
        t = (s.get("title") or "").lower().strip()
        if "." in t and " " not in t:
            allowed.add(t)
    allowed.discard("")
    title_by_domain = {}
    for s in provider_sources:
        title_by_domain.setdefault(domain_of(s.get("url", "")), s.get("title", ""))
    refs = []
    for u in urls:
        p = urlparse(u)
        if p.scheme in ("http", "https") and p.hostname and p.hostname.lower() in allowed:
            refs.append({"url": u, "title": title_by_domain.get(p.hostname.lower()) or p.hostname})
    return refs


# ------------------------------------------------------------------ persistence of one batch
def _explanation(q, a) -> str:
    en, hi = a["explanation_en"].strip(), a["explanation_hi"].strip()
    if q.text_hi and not q.text_en:
        return hi or en
    return "\n\n".join(x for x in (en, hi) if x)


def _map_taxonomy(q, a, paper):
    """Only maps onto EXISTING subjects/topics; never creates taxonomy."""
    exam = q.examination or (paper.examination if paper else None)
    if q.subject_id is None and a["subject"]:
        qs = Subject.objects.filter(name__iexact=a["subject"].strip())
        if exam:
            qs = qs.filter(examination=exam)
        subj = qs.first() if qs.count() == 1 else None
        if subj:
            q.subject = subj
    if q.topic_id is None and a["topic"] and q.subject_id:
        topic = Topic.objects.filter(subject_id=q.subject_id, name__iexact=a["topic"].strip()).first()
        if topic:
            q.topic = topic
    if q.difficulty == Question.Difficulty.UNKNOWN and a["difficulty"]:
        q.difficulty = a["difficulty"]
    q.save(update_fields=["subject", "topic", "difficulty", "updated_at"])


@transaction.atomic
def store_answer(q, a, provider_name, model, sources, paper=None, support=None, conflict=None, decision=None, agreement=None, calculated=False, answer_source=None) -> str:
    """Returns the outcome bucket: source_supported | ai_suggested | needs_manual."""
    _map_taxonomy(q, a, paper)
    generated_by = f"{provider_name}:{model}"
    decision = {**(decision or {"mode": "single"}), "other_options": a.get("other") or {}}
    if a["answer"] is None:
        disagree = agreement == "disagree"
        apply_answer(q, option=None, status=Status.AI_DISAGREEMENT if disagree else Status.NEEDS_MANUAL, decision=decision, source=Source.AI, change_type=AnswerHistory.ChangeType.AI_GENERATED,
                     generated_by=generated_by, confidence=a["confidence"], reason="AI providers disagree" if disagree else "AI could not answer with certainty",
                     explanation=_explanation(q, a), short_explanation=a["short"])
        return "needs_manual"
    refs = support if support is not None else grounded_references(a["urls"], sources)
    q.references.filter(added_by__isnull=True).delete()        # a regenerated answer replaces the previous AI references
    status = Status.SOURCE_SUPPORTED if refs else (Status.AI_AGREEMENT if agreement == "agree" else Status.AI_SUGGESTED)
    if calculated and not conflict:
        status = Status.CALCULATED
    if conflict:                                                # sources disagree with the AI: show both, decide nothing
        labels = ", ".join(sorted(conflict))
        refs = [r for l in sorted(conflict) for r in conflict[l]][:2] + list(refs)[:1]
        status = Status.CONFLICTING
        a = {**a, "short": f"Sources found online point to option {labels}, but the AI chose {a['answer']}. Please check manually.",
             "explanation_en": f"Sources found online point to option {labels}, but the AI chose {a['answer']}.\n\n" + a["explanation_en"]}
    for r in refs:
        meta = r.get("meta") or {}
        add_reference(q, title=r["title"], url="" if (r["url"] or "").startswith("library://") else r["url"], supporting_text=r.get("sentence", ""),
                      meta=meta or None, source_type=meta.get("source_type"))        # web: classification/official flag computed from the domain
    apply_answer(q, option=a["answer"], status=status, source=answer_source or Source.AI, change_type=AnswerHistory.ChangeType.AI_GENERATED, decision=decision,
                 generated_by=generated_by, confidence=a["confidence"], reason="AI generated",
                 explanation=_explanation(q, a), short_explanation=a["short"])
    return {Status.SOURCE_SUPPORTED: "source_supported", Status.CALCULATED: "source_supported", Status.CONFLICTING: "needs_manual", Status.AI_DISAGREEMENT: "needs_manual"}.get(status, "ai_suggested")


UNCERTAIN = (Status.GENERATION_FAILED, Status.AI_SUGGESTED, Status.AI_AGREEMENT, Status.AI_DISAGREEMENT, Status.NEEDS_MANUAL, Status.CONFLICTING, Status.UNREADABLE)


def is_unreadable(q) -> bool:
    return len(q.options.all()) < 2 or len(((q.text_en or "") + (q.text_hi or "")).strip()) < 8


def mark_unreadable(q):
    apply_answer(q, option=None, status=Status.UNREADABLE, source=Source.AI, change_type=AnswerHistory.ChangeType.AI_GENERATED,
                 generated_by="examai:readability", confidence=None, reason="Question or options could not be read",
                 explanation="", short_explanation="The question text or its options could not be read, so no answer was guessed. "
                                                     "Check the extraction or enter the answer by hand.")


def is_protected(q, force: bool) -> bool:
    """True when an existing answer must not be overwritten by the AI."""
    if force:
        return False
    ans = getattr(q, "answer", None)
    if ans is None:
        return False
    return ans.verification_status in (Status.OFFICIALLY_VERIFIED, Status.CORRECTED, Status.DISPUTED) or \
        ans.answer_source in (Source.OFFICIAL_KEY, Source.UPLOADER_KEY, Source.MANUAL)


def mark_failed(questions, reason):
    """Questions whose AI call failed get the visible status 'Generation failed' (only if they have no usable answer yet)."""
    for q in questions:
        a = getattr(q, "answer", None)
        if a is not None and a.correct_option:
            continue
        apply_answer(q, option=None, status=Status.GENERATION_FAILED, source=Source.AI, change_type=AnswerHistory.ChangeType.AI_GENERATED,
                     reason=("Generation failed: " + reason)[:300], short_explanation="The AI request for this question failed. Press 'Retry missing / failed'.")


# ------------------------------------------------------------------ reference library (printed answers of known questions)
def library_note(lm):
    s = lm["top"]
    where = f"\"{s.title}\"" + (f", page {lm['page']}" if lm["page"] else "")
    return (f"The reference library prints option {lm['answer']} as the answer: {where}.",
            f"संदर्भ पुस्तकालय में उत्तर विकल्प {lm['answer']} छपा है: {where}।")


def apply_library_answers(todo, job, paper) -> dict:
    """Questions that already appear WITH a printed answer in a library paper / official key are answered from it first.
    -> {"matches": {question_pk: info}, "conflicts": {question_pk}}. Never raises."""
    out = {"matches": {}, "conflicts": set()}
    try:
        from apps.references import lookup
        if not lookup.library_has_content():
            return out
    except Exception:                                              # noqa: BLE001
        log.exception("reference library unavailable")
        return out
    for q in todo:
        try:
            m = lookup.library_answers(q)
            if not m:
                continue
            top = m["matches"][0]
            refs = lookup.support_refs(m["matches"])
            if m["answer"] is None:                                  # the most trusted sources disagree with each other: show all, decide nothing
                labels = ", ".join(sorted({x["answer"] for x in m["matches"]}))
                note = f"Reference documents disagree (options {labels}). All of them are listed; please check the originals."
                for r in refs:
                    add_reference(q, title=r["title"], supporting_text=r["sentence"], meta=r["meta"], source_type=r["meta"]["source_type"])
                apply_answer(q, option=None, status=Status.CONFLICTING, source=Source.AI, change_type=AnswerHistory.ChangeType.AI_GENERATED,
                             generated_by="library", reason="Reference documents disagree", explanation=note, short_explanation=note)
                job.needs_manual += 1; job.processed += 1
                out["conflicts"].add(q.pk)
                continue
            src = top["source"]
            info = {"answer": m["answer"], "top": src, "page": top["page"], "refs": refs,
                    "answer_source": Source.OFFICIAL_KEY if src.kind == "official_answer_key" else Source.AI,
                    "record": {"source": src.title, "kind": src.kind, "page": top["page"], "priority": src.priority, "sources_agreeing": len(m["matches"])}}
            note_en, note_hi = library_note(info)
            q.library_hint = m["answer"]
            store_answer(q, {"answer": m["answer"], "confidence": None, "explanation_en": note_en, "explanation_hi": note_hi, "short": note_en, "urls": [],
                             "quote": "", "calc": "", "other": {}, "subject": None, "topic": None, "difficulty": None},
                         "library", src.title[:60], [], paper, support=refs, decision={"mode": "library", "library": info["record"]},
                         answer_source=info["answer_source"])
            job.source_supported += 1; job.processed += 1
            out["matches"][q.pk] = info
        except Exception:                                          # noqa: BLE001 - one bad row must not stop the job
            log.exception("library answer failed for question %s", q.pk)
    return out


# ------------------------------------------------------------------ the job
def run_job(job_id) -> AIJob:
    from django.conf import settings
    job = AIJob.objects.select_related("paper", "requested_by").get(pk=job_id)
    if job.status not in (AIJob.Status.QUEUED, AIJob.Status.RUNNING):
        return job
    paper = job.paper
    job.status, job.started_at = AIJob.Status.RUNNING, timezone.now()
    job.save(update_fields=["status", "started_at", "updated_at"])
    mode = decision.resolve_mode(job.mode)
    no_ai = ""
    try:
        provider, others = decision.pick_providers(mode)
    except providers.AIConfigurationError as e:
        provider, others, no_ai = None, [], str(e)          # the reference library can still answer questions without any AI
    all_others = list(others)
    dstats = job.decision_stats = {"mode": mode, "providers": {provider.name: {"role": "primary"}} if provider else {},
                                   "agreed": 0, "disagreed": 0, "settled_by_sources": 0, "unsettled": 0}
    job.mode = mode
    job.provider, job.model = (provider.name, providers.model_label(provider)) if provider else ("", "")
    qs = list(paper.questions.filter(is_duplicate=False).prefetch_related("options").select_related("answer", "examination")
              .order_by("question_number"))
    todo, skipped = [], 0
    picked = set(job.question_ids or [])
    for q in qs:
        if picked and str(q.pk) not in picked:
            continue
        a = getattr(q, "answer", None)
        if job.only_missing and a is not None and a.correct_option:
            skipped += 1
        elif job.only_uncertain and a is not None and a.correct_option and a.verification_status not in UNCERTAIN:
            skipped += 1
        elif is_protected(q, job.force):
            skipped += 1
        elif is_unreadable(q):
            skipped += 1
            if a is None or a.verification_status != Status.UNREADABLE:
                mark_unreadable(q)
                job.needs_manual += 1
        else:
            todo.append(q)
    job.total, job.skipped = len(todo), skipped
    job.save(update_fields=["total", "skipped", "needs_manual", "provider", "model", "mode", "decision_stats", "updated_at"])
    lib = apply_library_answers(todo, job, paper)                  # 1) reference library first: printed answers of known questions
    todo = [q for q in todo if q.pk not in lib["conflicts"]]
    job.save(update_fields=["processed", "source_supported", "needs_manual", "updated_at"])
    if provider is None:                                            # no AI configured: whatever the library could answer is the result
        if job.processed:
            return _finish(job, AIJob.Status.COMPLETED, "The AI is not set up, so only questions found in your reference library were answered. " + no_ai)
        return _finish(job, AIJob.Status.FAILED, no_ai)
    size = max(1, settings.AI_ANSWER_BATCH_SIZE)
    last_error = ""
    strategy = "none" if mode == "fast" else search_strategy(provider)
    from apps.references.lookup import library_has_content
    retriever = (search.Retriever(job) if strategy == "retrieval" else search.Retriever(job, web=False) if library_has_content() else None)
    system_prompt = SYSTEM_PROMPT + (EVIDENCE_RULES if retriever else "")
    grounded = False                      # Google Search grounding too, but only where THIS key/model really supports it
    if retriever and retriever.web and settings.AI_GOOGLE_GROUNDING and hasattr(provider, "grounding_available"):
        try:
            grounded = bool(provider.grounding_available())
        except providers.AIError:
            grounded = False
        retriever.grounding = grounded
    SAVE = ["processed", "source_supported", "ai_suggested", "needs_manual", "skipped", "failed_batches", "total", "model",
            "search_stats", "decision_stats", "updated_at"]                                   # never "status": a cancel must not be overwritten
    for start in range(0, len(todo), size):
        if AIJob.objects.filter(pk=job.pk).values_list("status", flat=True).first() == AIJob.Status.CANCELLED:
            return AIJob.objects.get(pk=job.pk)                              # the student pressed Cancel
        chunk = todo[start:start + size]
        batch = list(enumerate(chunk, 1))
        evidence = {i: retriever.evidence_for(q) for i, q in batch} if retriever else None
        try:
            data, result = call_json(feature="paper_answers", system=system_prompt, prompt=build_prompt(batch, evidence),
                                     user=job.requested_by, search=((strategy == "grounding" and provider.supports_sources) or grounded),
                                     paper=paper, job=job, provider=provider)
            cleaned = validate_answers(data, batch)
            if result.model:
                job.model = result.model                    # record the model that really answered (Gemini picks automatically)
        except (providers.AIConfigurationError, providers.AIKeyError, providers.AIModelError) as e:
            return _finish(job, AIJob.Status.FAILED, str(e))
        except providers.AIRateLimitError as e:          # the next batches would hit the same limit: stop, keep what is done
            job.failed_batches += 1
            decision.mark_exhausted(provider.name)
            last_error = (str(e) + " EXAMAI stopped asking this provider and did NOT switch to a paid service. Finished answers are kept; "
                          "press 'Retry missing / failed' later to continue.")
            job.save(update_fields=["failed_batches", "updated_at"])
            break
        except (providers.AIProviderError, providers.AIInvalidResponse) as e:
            job.failed_batches += 1
            last_error = str(e)
            mark_failed([q for _, q in batch if q.pk not in lib["matches"]], str(e))
            job.save(update_fields=["failed_batches", "updated_at"])
            continue
        missing = [(i, q) for i, q in batch if i not in cleaned]
        if missing and len(batch) > 1:                    # the AI skipped some questions: ask for each of them on its own, once
            for i, q in missing:
                try:
                    d1, _ = call_json(feature="paper_answers", system=system_prompt, prompt=build_prompt([(1, q)], {1: (evidence or {}).get(i)} if evidence is not None else None),
                                      user=job.requested_by, search=False, paper=paper, job=job, provider=provider)
                    got = validate_answers(d1, [(1, q)])
                    if 1 in got:
                        cleaned[i] = got[1]
                except (providers.AIRateLimitError, providers.AIKeyError, providers.AIModelError, providers.AIConfigurationError):
                    break
                except (providers.AIProviderError, providers.AIInvalidResponse):
                    pass
        other_votes = {}
        if others:
            other_votes = decision.ask_others(others, batch, system_prompt, lambda todo: build_prompt(todo, evidence), validate_answers,
                                              job=job, paper=paper, user=job.requested_by, stats=dstats, evidence_on=bool(retriever), force=job.force)
        ctx = {"job": job, "paper": paper, "user": job.requested_by, "attempts": decision.AIEngineConfig.get().max_research_attempts,
               "validate": validate_answers, "payload": question_payload_with_evidence}
        for i, q in batch:
            if i not in cleaned and q.pk in lib["matches"]:
                continue                                  # already answered from the reference library (only the AI explanation is missing)
            if i not in cleaned:                          # never leave a silent blank: say what happened, keep it retryable
                last_error = "The AI did not return an answer for some questions."
                mark_failed([q], "the AI reply did not include this question")
                job.failed_batches += 1
                continue
            a = cleaned[i]
            support, conflict, agreement, record = None, None, None, {"mode": mode}
            docs = list(evidence.get(i) or []) if (retriever is not None and evidence) else []
            if retriever is not None:
                support = []
                if a["answer"]:
                    support = search.find_support(q, a["answer"], docs, a.get("quote", ""))
                    if not support:                       # second, answer-specific search (free Wikipedia only)
                        opt = next((o for o in q.options.all() if o.label == a["answer"]), None)
                        txt = ((opt.text_en or opt.text_hi) if (q.text_en or "").strip() else (opt.text_hi or opt.text_en)) if opt else ""
                        extra_docs = retriever.verification_docs(q, txt)
                        docs += extra_docs
                        support = search.find_support(q, a["answer"], extra_docs)
                    conflict = search.find_conflicts(q, a["answer"], docs) or None
                    if grounded and result.sources:       # Google's own grounding sources (domain-checked) also count
                        have = {r["url"] for r in support}
                        support += [r for r in grounded_references(a["urls"], result.sources) if r["url"] not in have][:2]
                    retriever.supported += bool(support) and not conflict
                    retriever.conflicts += bool(conflict)
            if support and conflict:                              # a higher-priority source beats a lower-priority one; the disagreement stays visible
                best = lambda refs: min(((r.get("meta") or {}).get("priority") or 6) for r in refs)
                worst_conflict = best([r for l in conflict for r in conflict[l]])
                if best(support) < worst_conflict:
                    a = {**a, "explanation_en": f"Note: a lower-priority source points to option {', '.join(sorted(conflict))}, but a higher-priority source supports "
                                                f"option {a['answer']}.\n\n" + (a.get("explanation_en") or "")}
                    conflict = None
            lm = lib["matches"].get(q.pk)
            if lm:                                                # the reference library decides the option; the AI only explains it
                note_en, note_hi = library_note(lm)
                ai_said = a["answer"]
                a = {**a, "answer": lm["answer"], "confidence": None, "short": note_en,
                     "explanation_en": note_en + (f" (The AI first chose option {ai_said}; the reference was used instead.)" if ai_said and ai_said != lm["answer"] else "")
                                       + "\n\n" + (a.get("explanation_en") or ""),
                     "explanation_hi": note_hi + "\n\n" + (a.get("explanation_hi") or "")}
                support, conflict, agreement = lm["refs"], None, None
                record = {**record, "library": lm["record"]}
            model_name = result.model or providers.model_label(provider)
            who = provider.name
            votes = {provider.name: {**a, "model": model_name}}
            votes.update({n: d[i] for n, d in other_votes.items() if i in d})
            if len(votes) > 1 and not lm:
                a, support, conflict, agreement, record = decision.resolve(q, i, votes, provider.name, docs, retriever, [provider] + all_others, ctx)
                who, model_name = "multi", "+".join(votes)
                if agreement == "agree":
                    dstats["agreed"] += 1
                elif agreement == "disagree":
                    dstats["disagreed"] += 1
                    dstats["settled_by_sources" if a["answer"] else "unsettled"] += 1
            record["mode"] = mode
            calculated = False
            m = mathcheck.check(q, a["answer"], a.get("calc", ""))
            if m:
                record["math"] = m
                if m["source"] == "question" and m["option"]:                    # EXAMAI's own calculation from the question text
                    calculated = True
                    note = f"Calculated by EXAMAI: {m['expression']} = {m['value']} (option {m['option']})."
                    if a["answer"] != m["option"]:
                        note = f"The AI chose {a['answer'] or 'nothing'}, but the calculation gives option {m['option']}. " + note
                        a = {**a, "answer": m["option"], "confidence": None, "short": note}
                    a = {**a, "explanation_en": note + "\n\n" + (a.get("explanation_en") or "")}
                    support, conflict = [], None
                elif m["source"] == "ai" and a["answer"] and m["option"] and m["option"] != a["answer"]:
                    note = "The AI's own calculation points to a different option than its answer, so no answer was trusted."
                    a = {**a, "answer": None, "short": note, "explanation_en": note + "\n\n" + (a.get("explanation_en") or "")}
                    support = []
            if not calculated and support and not lm:
                dc = datecheck.assess(q, support, docs)
                if dc:
                    record["date_check"] = dc
                    if not dc["ok"]:
                        support = []                                             # a time-sensitive fact without a recent dated source is not verified
            bucket = store_answer(q, a, who, model_name, result.sources, paper, support=support, conflict=conflict, decision=record, agreement=agreement,
                                  calculated=calculated and not lm, answer_source=lm["answer_source"] if lm else None)
            if not lm:                                            # library answers were already counted when they were stored
                setattr(job, bucket, getattr(job, bucket) + 1)
                job.processed += 1
        if retriever:
            job.search_stats = retriever.summary()               # live progress of the search diagnostics
        job.save(update_fields=SAVE)
    if retriever:
        job.search_stats = retriever.summary()
    if todo and job.processed == 0:
        return _finish(job, AIJob.Status.FAILED, last_error or "No batch could be processed.")
    note = last_error if job.failed_batches else ""
    extra = ""
    if retriever and job.processed:
        extra = (f"In this run, {job.source_supported} of {job.processed} answers have a verified source link; the others are AI "
                 f"suggestions without sources, so please double-check them.") if job.source_supported < job.processed else ""
    elif strategy == "grounding" and provider.search_disabled:
        extra = ("Internet search was not available with this AI key/plan, so these answers are AI suggestions "
                 "without source links. Please double-check them.")
    elif strategy == "none" and job.processed:
        extra = "Internet search is switched off, so these answers are AI suggestions without source links. Please double-check them."
    note = (note + " " if note and extra else note) + extra
    return _finish(job, AIJob.Status.COMPLETED, note)


def _finish(job, status, error=""):
    job.status, job.error, job.finished_at = status, error[:2000], timezone.now()
    job.save()
    if job.requested_by_id:
        ok = status == AIJob.Status.COMPLETED
        notify(job.requested_by, Notification.Type.ANSWERS_READY,
               "Answers generated" if ok else "Answer generation failed",
               (f"{job.processed} answered by AI, {job.needs_manual} need manual verification."
                if ok else job.error), {"paper": str(job.paper_id), "job": str(job.pk)})
    return job
