"""Search the reference library for one student question. Pure database + string matching: no AI, no network."""
from django.db.models import Q

from apps.ai_services.search import _option_forms, best_passages, norm, question_keywords
from apps.questions.models import AnswerReference

from .models import ReferenceChunk, ReferenceQuestion, ReferenceSource
from .text import score_chunk

SOURCE_TYPE = {"official_answer_key": AnswerReference.SourceType.OFFICIAL_KEY, "official_govt": AnswerReference.SourceType.OFFICIAL_GOVT,
               "ncert": AnswerReference.SourceType.NCERT, "admin_book": AnswerReference.SourceType.LIBRARY_BOOK,
               "previous_year_paper": AnswerReference.SourceType.LIBRARY_PYQ, "trusted_web": AnswerReference.SourceType.ACADEMIC}
KIND_LABEL = {k: v for k, v in ReferenceSource.Kind.choices}


def library_has_content() -> bool:
    return ReferenceSource.objects.filter(status="ready", is_active=True).exists()


def ref_meta(src, page=None, chapter=""):
    """The details shown to the student. Every value comes from the administrator's upload or from the page text itself."""
    return {"document_title": src.title, "chapter": chapter, "page_number": page, "priority": src.priority,
            "is_official": src.is_official, "source_type": SOURCE_TYPE.get(src.kind, "other")}


def _active():
    return {"source__status": "ready", "source__is_active": True}


def library_docs(question, limit=4):
    """Best matching chunks for the question -> docs in the same shape the web search returns (plus 'meta' with book/chapter/page)."""
    kws = question_keywords(question)
    if not kws:
        return []
    probe = sorted(kws, key=len, reverse=True)[:5]
    cond = Q()
    for k in probe:
        cond |= Q(search_text__contains=k)
    cands = list(ReferenceChunk.objects.filter(cond, **_active()).select_related("source")[:600])
    scored = []
    for c in cands:
        sc = score_chunk(c.search_text, kws)
        if sc > 0:
            scored.append((sc * (1 + (5 - c.source.priority) * 0.1), c))
    scored.sort(key=lambda t: -t[0])
    docs, seen = [], set()
    for sc, c in scored:
        if c.pk in seen:
            continue
        seen.add(c.pk)
        text = best_passages(c.text, kws) or c.text[:700]
        docs.append({"id": f"L{len(docs) + 1}", "title": c.source.title + (f" – p.{c.page_number}" if c.page_number else ""),
                     "url": f"library://{c.source_id}#c{c.pk}", "text": text[:1000], "full": c.text, "official": c.source.is_official,
                     "provider": "library", "library": True, "priority": c.source.priority,
                     "meta": ref_meta(c.source, c.page_number, c.chapter)})
        if len(docs) >= limit:
            break
    return docs


def _stem_tokens(text):
    return {t for t in norm(text).split() if len(t) >= 2}


def _forms_of(options: dict):
    out = {}
    for label, v in options.items():
        out[label] = [n for n in (norm(v.get("en", "")), norm(v.get("hi", ""))) if len(n) >= 1]
    return out


def library_answers(question):
    """Same question already printed in a library paper/answer key, WITH its printed answer.
    Returns {"answer": 'A'|None, "matches": [...], "conflict": {label: [matches]}|None} or None when nothing matches.
    The printed answer is mapped to the student's option by the option TEXT (never by letter, because order can differ).
    A match needs a near-identical question stem and most of the options to be identical."""
    stem = f"{question.text_en} {question.text_hi}"
    st = _stem_tokens(stem)
    if len(st) < 3:
        return None
    kws = question_keywords(question)
    cond = Q()
    for k in sorted(kws, key=len, reverse=True)[:4]:
        cond |= Q(search_text__contains=k)
    mine = _option_forms(question)
    n_opts = len(mine)
    matches = []
    for cand in ReferenceQuestion.objects.filter(cond, **_active()).exclude(answer="").select_related("source")[:400]:
        ct = _stem_tokens(f"{cand.text_en} {cand.text_hi}")
        if not ct or len(st & ct) / len(st | ct) < 0.8:
            continue
        theirs = _forms_of(cand.options)
        same = {l for l, forms in mine.items() if any(set(forms) & set(tf) for tf in theirs.values())}
        if n_opts < 2 or len(same) < max(2, int(0.75 * n_opts + 0.999)):
            continue
        ans_forms = theirs.get(cand.answer) or []
        label = next((l for l, forms in mine.items() if set(forms) & set(ans_forms)), None)
        if label is None:
            continue
        opt = next((o for o in question.options.all() if o.label == label), None)
        matches.append({"answer": label, "source": cand.source, "page": cand.page_number, "number": cand.number, "priority": cand.source.priority,
                        "sentence": f"Q{cand.number or '?'} (page {cand.page_number or '?'}): {(cand.text_en or cand.text_hi)[:160]} — "
                                    f"printed answer: ({label}) {((opt.text_en or opt.text_hi) if opt else '')[:80]}"})
    if not matches:
        return None
    matches.sort(key=lambda m: m["priority"])
    labels = {m["answer"] for m in matches}
    best_p = matches[0]["priority"]
    top = [m for m in matches if m["priority"] == best_p]
    if len({m["answer"] for m in top}) == 1:            # the most trusted sources agree (lower-priority disagreement is shown, not decisive)
        return {"answer": top[0]["answer"], "matches": matches, "conflict": None if len(labels) == 1 else
                {l: [m for m in matches if m["answer"] == l] for l in labels if l != top[0]["answer"]}}
    return {"answer": None, "matches": matches, "conflict": {l: [m for m in matches if m["answer"] == l] for l in labels}}


def support_refs(matches, limit=3):
    """Matches -> the {url,title,sentence,meta} shape the engine stores as references."""
    out = []
    for m in matches[:limit]:
        s = m["source"]
        out.append({"url": "", "title": s.title, "sentence": m["sentence"], "meta": ref_meta(s, m["page"])})
    return out
