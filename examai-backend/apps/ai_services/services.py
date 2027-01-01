from django.conf import settings
from django.utils import timezone
from django.db import IntegrityError, transaction

from apps.core.exceptions import Conflict, DomainError, Forbidden
from apps.core.jobs import dispatch
from apps.questions.services import can_edit_question

from . import providers, quota
from .models import AIJob
from .tasks import generate_answers_task


def start_answer_job(paper, user, *, force=False, question_ids=None, only_missing=False, only_uncertain=False, mode="") -> AIJob:
    from apps.question_papers.models import UploadedPaper
    from apps.core.permissions import has_perm, REVIEW_PAPERS, VERIFY_ANSWERS
    if not (paper.uploaded_by_id == user.pk or has_perm(user, REVIEW_PAPERS) or has_perm(user, VERIFY_ANSWERS)):
        raise Forbidden("You cannot run AI on this paper.")
    if paper.status not in (UploadedPaper.Status.AWAITING_VERIFICATION, UploadedPaper.Status.APPROVED,
                            UploadedPaper.Status.PUBLISHED):
        raise Conflict("The paper must finish text extraction before answers can be generated.", "paper_not_ready")
    if not paper.questions.exists():
        raise DomainError("This paper has no questions.", "no_questions")
    try:                                                   # fail fast and clearly when AI is not configured
        providers.get_provider()
    except providers.AIConfigurationError:
        from apps.references.lookup import library_has_content
        if not library_has_content():                      # with a reference library the job can still answer known questions
            from apps.core.exceptions import ServiceUnavailable
            raise ServiceUnavailable("AI features are not configured on this server.", "ai_not_configured")
    quota.check_paper_job_quota(user)
    reap_stale_jobs(paper)
    try:
        with transaction.atomic():
            ids = [str(i) for i in (question_ids or [])]
            if ids and paper.questions.filter(pk__in=ids).count() != len(set(ids)):
                raise DomainError("Some selected questions do not belong to this paper.", "bad_question_selection")
            job = AIJob.objects.create(paper=paper, requested_by=user, force=force or bool(ids), question_ids=ids, only_missing=only_missing, only_uncertain=only_uncertain, mode=mode if mode in ("fast", "research", "multi") else "")
    except IntegrityError:
        raise Conflict("Answer generation is already running for this paper.", "ai_job_active")
    def fail_job():
        AIJob.objects.filter(pk=job.pk, status__in=["queued", "running"]).update(status="failed", error="Could not start answer generation. Try again.")
    transaction.on_commit(lambda: dispatch(generate_answers_task, str(job.pk), on_error=fail_job))
    return job


def reap_stale_jobs(paper=None):
    """A job whose server restarted mid-run stays 'running' forever and would block this paper. Mark it interrupted so the
    student can simply press Retry / Resume (finished answers are kept)."""
    from datetime import timedelta
    from django.utils import timezone
    qs = AIJob.objects.filter(status__in=["queued", "running"], updated_at__lt=timezone.now() - timedelta(minutes=10))
    if paper is not None:
        qs = qs.filter(paper=paper)
    return qs.update(status="failed", error="Generation was interrupted (the server restarted or stopped). Answers already made were kept. Press Retry to continue.")


def cancel_job(job, user):
    from apps.core.permissions import has_perm, REVIEW_PAPERS
    if not (job.requested_by_id == user.pk or job.paper.uploaded_by_id == user.pk or has_perm(user, REVIEW_PAPERS)):
        raise Forbidden("You cannot cancel this job.")
    if job.status not in ("queued", "running"):
        raise Conflict("This job has already finished.", "ai_job_finished")
    AIJob.objects.filter(pk=job.pk, status__in=["queued", "running"]).update(status="cancelled", error="Cancelled. Answers already made were kept.",
                                                                              finished_at=timezone.now())
    job.refresh_from_db()
    return job


def search_info(p=None) -> dict:
    """Which online-evidence method is active (no key, no network)."""
    from django.conf import settings
    from .engine import search_strategy
    strategy = search_strategy(p) if p is not None else "none"
    sources = []
    if strategy == "retrieval":
        if settings.AI_SEARCH_WIKIPEDIA:
            sources.append("Wikipedia")
        if settings.TAVILY_API_KEY:
            sources.append("Tavily web search")
    elif strategy == "grounding":
        sources.append(f"{p.name} web search")
    return {"strategy": strategy, "sources": sources}


def _library_ready() -> bool:
    try:
        from apps.references.lookup import library_has_content
        return library_has_content()
    except Exception:                                      # noqa: BLE001
        return False


def ai_status() -> dict:
    """What the website may know about the AI set-up (never the key)."""
    try:
        p = providers.get_provider()
        info = search_info(p)
        from . import decision
        return {"configured": True, "provider": p.name, "model": providers.model_label(p),
                "internet_research": bool(info["sources"]), "search": info,
                "providers": decision.enabled_names(), "multi_ready": len(decision.enabled_names()) >= 2,
                "default_mode": decision.AIEngineConfig.get().default_mode, "library_ready": _library_ready()}
    except providers.AIConfigurationError:
        return {"configured": False, "library_ready": _library_ready(), "provider": None, "model": None, "internet_research": False,
                "search": {"strategy": "none", "sources": []}}


_COST_NOTE = {"freeai": "Counted as FREE because you configured it as a free/open-source service. Check that service's own free-tier terms and limits.",
              "gemini": "Free tier: no charge while you stay inside Google's free limits.",
              "openai": "Paid per use. A ChatGPT subscription does NOT include API use; only add billing if you decide to.",
              "anthropic": "Paid per use. A Claude subscription does NOT include API use; only add billing if you decide to."}


def engine_overview() -> dict:
    """Everything the admin 'AI Decision Engine' section shows. Never contains an API key."""
    from datetime import timedelta
    from django.db.models import Count, Q, Sum
    from django.utils import timezone
    from apps.questions.models import CorrectAnswer
    from . import decision
    from .models import AIEngineConfig, AIProcessingLog
    cfg = AIEngineConfig.get()
    have, on = providers.configured_names(), decision.enabled_names(cfg)
    fo = providers.free_only()
    since = timezone.now() - timedelta(days=30)
    rows = []
    for n in providers.PROVIDERS:
        agg = AIProcessingLog.objects.filter(provider=n, created_at__gte=since).aggregate(
            calls=Count("id"), failed=Count("id", filter=~Q(status="success")), chars=Sum("prompt_chars") + Sum("response_chars"))
        chars = agg["chars"] or 0
        price = (cfg.price_per_million_tokens or {}).get(n)
        try:
            label = providers.model_label(providers.build_provider(n)) if n in have else None
        except providers.AIError:
            label = None
        rows.append({"name": n, "label": providers.LABELS[n], "configured": n in have, "enabled": n in on, "model": label,
                     "free": not providers.PROVIDERS[n].paid, "blocked_by_free_only": fo and providers.PROVIDERS[n].paid and n in have,
                     "quota_paused": decision.exhausted(n),
                     "is_primary": bool(on) and on[0] == n, "is_backup": cfg.backup_provider == n,
                     "requests_today": decision.used_today(n), "daily_limit": (cfg.daily_request_limits or {}).get(n),
                     "requests_30d": agg["calls"] or 0, "failed_30d": agg["failed"] or 0, "estimated_tokens_30d": chars // 4,
                     "estimated_cost_usd_30d": round(chars // 4 / 1e6 * float(price), 4) if price else None,
                     "cost_note": _COST_NOTE[n]})
    st = CorrectAnswer.objects.aggregate(
        answered=Count("id", filter=Q(correct_option__isnull=False)), total=Count("id"),
        verified=Count("id", filter=Q(verification_status="source_supported")), agreement=Count("id", filter=Q(verification_status="ai_agreement")),
        disagreement=Count("id", filter=Q(verification_status="ai_disagreement")), conflicting=Count("id", filter=Q(verification_status="conflicting_sources")),
        uncertain=Count("id", filter=Q(verification_status__in=["ai_suggested", "needs_manual_verification", "unreadable_question"])))
    return {"resources": resource_overview(), "providers": rows, "multi_ready": len(on) >= 2,
            "free_only": {"on": fo, "locked_by_server": bool(settings.FREE_ONLY_MODE)},
            "config": {"free_only": cfg.free_only, "primary_provider": cfg.primary_provider, "backup_provider": cfg.backup_provider, "enabled_providers": cfg.enabled_providers,
                       "default_mode": cfg.default_mode, "max_research_attempts": cfg.max_research_attempts,
                       "daily_request_limits": cfg.daily_request_limits, "price_per_million_tokens": cfg.price_per_million_tokens},
            "stats": {"questions_with_ai_data": st["total"], "answered": st["answered"], "verified_with_sources": st["verified"], "ai_agreement": st["agreement"],
                      "provider_disagreements": st["disagreement"], "conflicting_sources": st["conflicting"], "uncertain": st["uncertain"],
                      "failed_requests_30d": sum(r["failed_30d"] for r in rows)},
            "search": search_info(providers.get_provider()) if have else {"strategy": "none", "sources": []},
            "youtube": {"configured": bool(settings.YOUTUBE_API_KEY)}}


def resource_overview() -> dict:
    """Admin 'resource management' numbers: cache, failed jobs, OCR, quota pauses, storage. No secrets, no personal data."""
    from datetime import timedelta
    from django.db.models import Count, Q, Sum
    from django.utils import timezone
    from apps.question_papers.models import UploadedPaper
    from apps.questions.models import CorrectAnswer
    from . import decision, search
    from .models import AIJob, AIProcessingLog
    now = timezone.now()
    since = now - timedelta(days=30)
    jobs = AIJob.objects.filter(created_at__gte=since)
    by_status = {r["status"]: r["n"] for r in jobs.values("status").annotate(n=Count("id"))}
    failed = [{"id": str(j.pk), "paper": j.paper.title, "provider": j.provider, "error": (j.error or "")[:240], "failed_batches": j.failed_batches,
               "processed": j.processed, "total": j.total, "at": (j.finished_at or j.updated_at).isoformat()}
              for j in AIJob.objects.filter(Q(status="failed") | Q(failed_batches__gt=0), created_at__gte=since).select_related("paper").order_by("-created_at")[:10]]
    vote_cached = search_cached = search_requests = ai_asked = 0
    for ds, ss in jobs.values_list("decision_stats", "search_stats"):
        for v in ((ds or {}).get("providers") or {}).values():
            vote_cached += v.get("cached", 0) or 0
            ai_asked += v.get("asked", 0) or 0
        for v in ((ss or {}).get("by_source") or {}).values():
            search_cached += v.get("cached", 0) or 0
            search_requests += v.get("requests", 0) or 0
    answers = CorrectAnswer.objects.aggregate(total=Count("id"), with_option=Count("id", filter=Q(correct_option__isnull=False)),
                                              trusted=Count("id", filter=Q(verification_status__in=["source_supported", "officially_verified", "corrected", "calculated"])),
                                              failed=Count("id", filter=Q(verification_status="generation_failed")))
    papers = UploadedPaper.objects.filter(created_at__gte=since)
    ocr = {"papers_30d": papers.count(), "by_status": {r["status"]: r["n"] for r in papers.values("status").annotate(n=Count("id"))},
           "pages_30d": papers.aggregate(s=Sum("page_count"))["s"] or 0,
           "by_method": {(r["extraction_method"] or "unknown"): r["n"] for r in papers.values("extraction_method").annotate(n=Count("id"))},
           "recent_errors": list(papers.filter(status="failed").exclude(error_message="").order_by("-created_at").values_list("error_message", flat=True)[:5])}
    tavily_used = AIProcessingLog.objects.filter(feature="search_tavily", created_at__gte=now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)).count()
    return {"jobs_30d": by_status, "failed_jobs": failed,
            "cache": {"ai_answers_reused_30d": vote_cached, "ai_answers_asked_30d": ai_asked, "search_cache_hits_30d": search_cached,
                      "search_requests_30d": search_requests, "search_cache_days": settings.AI_SEARCH_CACHE_DAYS,
                      "answers_stored": answers["total"], "answers_with_option": answers["with_option"], "answers_trusted": answers["trusted"],
                      "answers_generation_failed": answers["failed"]},
            "ocr": ocr,
            "storage": {"uploaded_bytes": UploadedPaper.objects.aggregate(s=Sum("file_size"))["s"] or 0, "supabase_free_limit_bytes": 10 ** 9},
            "quota": {"paused": {n: decision.paused_minutes_left(n) for n in providers.PROVIDERS if decision.paused_minutes_left(n)},
                      "cooldown_minutes": decision.COOLDOWN_MINUTES,
                      "tavily": {"enabled": bool(settings.TAVILY_API_KEY), "used_this_month": tavily_used, "monthly_budget": settings.AI_TAVILY_MONTHLY_BUDGET},
                      "wikipedia_enabled": settings.AI_SEARCH_WIKIPEDIA}}


def paper_answer_summary(paper) -> dict:
    """Counts for the answer-key page header."""
    from apps.questions.models import CorrectAnswer
    S = CorrectAnswer.Status
    qs = paper.questions.filter(is_duplicate=False).select_related("answer")
    out = {"total": 0, "with_answer": 0, "ai_suggested": 0, "source_supported": 0, "verified_or_corrected": 0, "needs_manual": 0, "no_answer": 0,
           "conflicting": 0, "unreadable": 0, "ai_agreement": 0, "ai_disagreement": 0, "failed": 0, "calculated": 0}
    for q in qs:
        out["total"] += 1
        a = getattr(q, "answer", None)
        if a is None:
            out["no_answer"] += 1
        elif a.verification_status == S.UNREADABLE:
            out["unreadable"] += 1
        elif a.verification_status == S.GENERATION_FAILED:
            out["failed"] += 1
        elif a.verification_status == S.AI_DISAGREEMENT:
            out["ai_disagreement"] += 1
        elif not a.correct_option:
            out["needs_manual"] += 1
        else:
            out["with_answer"] += 1
            if a.verification_status == S.AI_SUGGESTED:
                out["ai_suggested"] += 1
            elif a.verification_status == S.AI_AGREEMENT:
                out["ai_agreement"] += 1
            elif a.verification_status == S.CALCULATED:
                out["calculated"] += 1
            elif a.verification_status == S.SOURCE_SUPPORTED:
                out["source_supported"] += 1
            elif a.verification_status == S.CONFLICTING:
                out["conflicting"] += 1
            else:
                out["verified_or_corrected"] += 1
    return out


def _test_connection_ai() -> dict:
    """Admin 'Test AI connection': never returns the key. Gemini's check does not use the answer quota."""
    try:
        p = providers.get_provider()
    except providers.AIConfigurationError as e:
        return {"ok": False, "code": "ai_not_configured", "message": str(e)}
    try:
        info = p.check()
    except providers.AIKeyError as e:
        return {"ok": False, "code": "ai_key_invalid", "provider": p.name, "model": providers.model_label(p), "message": str(e)}
    except providers.AIModelError as e:
        return {"ok": False, "code": "ai_model_invalid", "provider": p.name, "model": providers.model_label(p), "message": str(e)}
    except providers.AIRateLimitError as e:
        return {"ok": False, "code": "ai_rate_limited", "provider": p.name, "model": providers.model_label(p), "message": str(e)}
    except providers.AIError as e:
        return {"ok": False, "code": "ai_unavailable", "provider": p.name, "model": providers.model_label(p), "message": str(e)}
    return {"ok": True, "provider": p.name, "model": info["model"], "latency_ms": info["latency_ms"],
            "message": "The AI key works and the model is available."}


def test_connection() -> dict:
    """AI check + a live check of the free online search from THIS server (so Render networking problems are visible)."""
    from . import search
    out = _test_connection_ai()
    try:                                       # does THIS key accept Google Search grounding? (free keys on Gemini 3.x: usually not)
        p = providers.get_provider()
        if hasattr(p, "grounding_available") and out.get("ok"):
            ok = bool(p.grounding_available())
            out["google_search"] = {"available": ok, "message": "Google Search grounding works with this key, so Gemini can use it too." if ok else
                                    "Google Search grounding is NOT available for this key/plan (normal on the free tier). EXAMAI uses its own free search instead."}
    except providers.AIError:
        pass
    try:
        out["search"] = search.test_search()
    except Exception as e:                       # never let the diagnostics break the button
        out["search"] = {"error": e.__class__.__name__}
    return out
