"""Answer generation for extracted questions.

Honesty rules enforced here (not in the prompt alone):
  * the model may answer null / needs_manual - that is stored as Needs Manual Verification, never guessed;
  * an answer is 'Source Supported' only if the provider REPORTED search sources and the model cited a URL whose
    domain is among them; otherwise it is 'AI Suggested';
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

from . import providers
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
- "confidence" is your own certainty from 0 to 1. It is not proof of correctness.
- Keep explanations short and factual. Provide explanation_en and, when the question has Hindi text, explanation_hi.
- "subject"/"topic": a short name or null. "difficulty": easy|medium|hard|null.
Return ONLY a JSON object: {"answers":[{"id":<int>,"answer":"A"|null,"confidence":0.0,"needs_manual":false,\
"explanation_en":"","explanation_hi":"","short_explanation":"","source_urls":[],"subject":null,"topic":null,"difficulty":null}]}"""


# ------------------------------------------------------------------ prompt + validation
def question_payload(i: int, q: Question) -> dict:
    return {"id": i, "question_en": q.text_en, "question_hi": q.text_hi,
            "options": {o.label: {"en": o.text_en, "hi": o.text_hi} for o in q.options.all()}}


def build_prompt(batch) -> str:
    return "Answer these questions.\n" + json.dumps([question_payload(i, q) for i, q in batch], ensure_ascii=False)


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
            "short": str(item.get("short_explanation") or "")[:500],
            "urls": [u for u in (item.get("source_urls") or []) if isinstance(u, str)][:5],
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
def store_answer(q, a, provider_name, model, sources, paper=None) -> str:
    """Returns the outcome bucket: source_supported | ai_suggested | needs_manual."""
    _map_taxonomy(q, a, paper)
    generated_by = f"{provider_name}:{model}"
    if a["answer"] is None:
        apply_answer(q, option=None, status=Status.NEEDS_MANUAL, source=Source.AI, change_type=AnswerHistory.ChangeType.AI_GENERATED,
                     generated_by=generated_by, confidence=a["confidence"], reason="AI could not answer with certainty",
                     explanation=_explanation(q, a), short_explanation=a["short"])
        return "needs_manual"
    refs = grounded_references(a["urls"], sources)
    status = Status.SOURCE_SUPPORTED if refs else Status.AI_SUGGESTED
    for r in refs:
        add_reference(q, title=r["title"], url=r["url"])        # classification/official flag computed from the domain
    apply_answer(q, option=a["answer"], status=status, source=Source.AI, change_type=AnswerHistory.ChangeType.AI_GENERATED,
                 generated_by=generated_by, confidence=a["confidence"], reason="AI generated",
                 explanation=_explanation(q, a), short_explanation=a["short"])
    return status.value if status == Status.SOURCE_SUPPORTED else "ai_suggested"


def is_protected(q, force: bool) -> bool:
    """True when an existing answer must not be overwritten by the AI."""
    if force:
        return False
    ans = getattr(q, "answer", None)
    if ans is None:
        return False
    return ans.verification_status in (Status.OFFICIALLY_VERIFIED, Status.CORRECTED, Status.DISPUTED) or \
        ans.answer_source in (Source.OFFICIAL_KEY, Source.UPLOADER_KEY, Source.MANUAL)


# ------------------------------------------------------------------ the job
def run_job(job_id) -> AIJob:
    from django.conf import settings
    job = AIJob.objects.select_related("paper", "requested_by").get(pk=job_id)
    if job.status not in (AIJob.Status.QUEUED, AIJob.Status.RUNNING):
        return job
    paper = job.paper
    job.status, job.started_at = AIJob.Status.RUNNING, timezone.now()
    job.save(update_fields=["status", "started_at", "updated_at"])
    try:
        provider = providers.get_provider()
    except providers.AIConfigurationError as e:
        return _finish(job, AIJob.Status.FAILED, str(e))
    job.provider, job.model = provider.name, providers.model_label(provider)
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
        elif len(q.options.all()) < 2:
            skipped += 1
        elif is_protected(q, job.force):
            skipped += 1
        else:
            todo.append(q)
    job.total, job.skipped = len(todo), skipped
    job.save(update_fields=["total", "skipped", "provider", "model", "updated_at"])
    size = max(1, settings.AI_ANSWER_BATCH_SIZE)
    last_error = ""
    for start in range(0, len(todo), size):
        chunk = todo[start:start + size]
        batch = list(enumerate(chunk, 1))
        try:
            data, result = call_json(feature="paper_answers", system=SYSTEM_PROMPT, prompt=build_prompt(batch),
                                     user=job.requested_by, search=settings.AI_WEB_SEARCH and provider.supports_sources,
                                     paper=paper, job=job, provider=provider)
            cleaned = validate_answers(data, batch)
            if result.model:
                job.model = result.model                    # record the model that really answered (Gemini picks automatically)
        except (providers.AIConfigurationError, providers.AIKeyError, providers.AIModelError) as e:
            return _finish(job, AIJob.Status.FAILED, str(e))
        except providers.AIRateLimitError as e:          # the next batches would hit the same limit: stop, keep what is done
            job.failed_batches += 1
            last_error = str(e)
            job.save(update_fields=["failed_batches", "updated_at"])
            break
        except (providers.AIProviderError, providers.AIInvalidResponse) as e:
            job.failed_batches += 1
            last_error = str(e)
            job.save(update_fields=["failed_batches", "updated_at"])
            continue
        for i, q in batch:
            a = cleaned.get(i) or {"answer": None, "confidence": None, "explanation_en": "", "explanation_hi": "",
                                   "short": "", "urls": [], "subject": None, "topic": None, "difficulty": None}
            bucket = store_answer(q, a, provider.name, result.model or providers.model_label(provider), result.sources, paper)
            setattr(job, bucket, getattr(job, bucket) + 1)
            job.processed += 1
        job.save()
    if todo and job.processed == 0:
        return _finish(job, AIJob.Status.FAILED, last_error or "No batch could be processed.")
    note = last_error if job.failed_batches else ""
    if provider.search_disabled and settings.AI_WEB_SEARCH:
        note = (note + " " if note else "") + ("Internet search was not available with this AI key/plan, so these answers are AI suggestions "
                                               "without source links. Please double-check them.")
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
