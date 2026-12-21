"""Study-assistant features (Hindi/English). Every call is quota-checked and logged; output is validated JSON."""
import json

from django.conf import settings
from django.db import transaction

from apps.core.exceptions import DomainError
from apps.questions.models import AnswerHistory, CorrectAnswer, Question, QuestionOption
from apps.questions.services import add_reference, apply_answer

from . import providers, quota
from .client import api_error, call_json
from .engine import grounded_references

LANG_NAMES = {"en": "English", "hi": "Hindi", "both": "both Hindi and English"}
BASE = ("You are a patient tutor for Indian government recruitment exams (RPSC, RSSB, REET, Patwar, LDC, Rajasthan Police, "
        "CET). Be accurate; if you are unsure say so plainly instead of guessing. Do not invent sources or URLs. "
        "Reply ONLY with a JSON object in exactly the shape requested. ")


def _run(user, feature, system, prompt, *, search=False):
    quota.check_assistant_quota(user)
    try:
        return call_json(feature=feature, system=BASE + system, prompt=prompt, user=user,
                         search=search and settings.AI_WEB_SEARCH, counts_toward_quota=True)
    except providers.AIError as e:
        raise api_error(e)


def _need(data, key, typ=str):
    v = data.get(key) if isinstance(data, dict) else None
    if not isinstance(v, typ) or (typ is str and not v.strip()):
        raise api_error(providers.AIInvalidResponse(f"missing {key}"))
    return v


def _sources(result, urls=None):
    return [{"title": s["title"], "url": s["url"]} for s in result.sources[:5]]


def ask(user, question: str, language: str) -> dict:
    data, res = _run(user, "ask", f'Answer in {LANG_NAMES[language]}. Shape: {{"answer": "..."}}',
                     json.dumps({"question": question}, ensure_ascii=False), search=True)
    return {"answer": _need(data, "answer"), "sources": _sources(res), "language": language}


def explain_concept(user, topic: str, language: str) -> dict:
    data, res = _run(user, "explain_concept",
                     f'Explain the concept simply for exam preparation in {LANG_NAMES[language]}. '
                     'Shape: {"title":"","explanation":"","key_points":["..."],"exam_tips":["..."]}',
                     json.dumps({"concept": topic}, ensure_ascii=False), search=True)
    return {"title": data.get("title") or topic, "explanation": _need(data, "explanation"),
            "key_points": [str(x) for x in data.get("key_points", []) if isinstance(x, str)][:15],
            "exam_tips": [str(x) for x in data.get("exam_tips", []) if isinstance(x, str)][:10],
            "sources": _sources(res), "language": language}


def revision_notes(user, topic: str, language: str) -> dict:
    data, res = _run(user, "revision_notes",
                     f'Write concise revision notes in {LANG_NAMES[language]}. '
                     'Shape: {"title":"","notes":[{"heading":"","points":["..."]}]}',
                     json.dumps({"topic": topic}, ensure_ascii=False), search=True)
    notes = [{"heading": str(n.get("heading", ""))[:200], "points": [str(p) for p in n.get("points", []) if isinstance(p, str)][:20]}
             for n in (data.get("notes") if isinstance(data.get("notes"), list) else []) if isinstance(n, dict)]
    if not notes:
        raise api_error(providers.AIInvalidResponse("no notes"))
    return {"title": data.get("title") or topic, "notes": notes[:15], "sources": _sources(res), "language": language}


def _mcq_payload(q=None, text=None, options=None):
    if q is not None:
        return {"question_en": q.text_en, "question_hi": q.text_hi,
                "options": {o.label: {"en": o.text_en, "hi": o.text_hi} for o in q.options.all()}}
    return {"question": text, "options": options}


def explain_mcq(user, *, question: Question | None, text, options, language) -> dict:
    payload = _mcq_payload(question, text, options)
    data, res = _run(user, "explain_mcq",
                     f'Explain which option is correct and why, in {LANG_NAMES[language]}. If it cannot be determined with '
                     'certainty set "correct_option" to null. Shape: {"correct_option":"A"|null,"explanation":"",'
                     '"why_others_wrong":{"A":""}}', json.dumps(payload, ensure_ascii=False), search=True)
    labels = set(payload["options"].keys())
    opt = data.get("correct_option")
    opt = opt.strip().upper() if isinstance(opt, str) else None
    return {"correct_option": opt if opt in labels else None, "explanation": _need(data, "explanation"),
            "why_others_wrong": {k: str(v) for k, v in (data.get("why_others_wrong") or {}).items() if k in labels and isinstance(v, str)},
            "is_ai_opinion": True, "sources": _sources(res), "language": language}


GENERATED_SHAPE = ('{"questions":[{"question_en":"","question_hi":"","options":{"A":{"en":"","hi":""},"B":{},"C":{},"D":{}},'
                   '"answer":"A"|null,"explanation_en":"","explanation_hi":"","difficulty":"easy|medium|hard"}]}')


def _clean_generated(data, language, count) -> list[dict]:
    out = []
    for item in (data.get("questions") if isinstance(data, dict) and isinstance(data.get("questions"), list) else []):
        if not isinstance(item, dict) or not isinstance(item.get("options"), dict):
            continue
        opts = {}
        for label, v in item["options"].items():
            if label in "ABCDE" and len(label) == 1 and isinstance(v, dict):
                en, hi = str(v.get("en") or "").strip(), str(v.get("hi") or "").strip()
                if en or hi:
                    opts[label] = {"en": en, "hi": hi}
        qen, qhi = str(item.get("question_en") or "").strip(), str(item.get("question_hi") or "").strip()
        if len(opts) < 2 or sorted(opts) != list("ABCDE"[:len(opts)]) or not (qen or qhi):
            continue
        ans = item.get("answer")
        ans = ans.strip().upper() if isinstance(ans, str) and ans.strip().upper() in opts else None
        out.append({"question_en": qen, "question_hi": qhi, "options": opts, "answer": ans,
                    "explanation_en": str(item.get("explanation_en") or ""), "explanation_hi": str(item.get("explanation_hi") or ""),
                    "difficulty": item.get("difficulty") if item.get("difficulty") in ("easy", "medium", "hard") else "unknown"})
    return out[:count]


@transaction.atomic
def save_generated(user, items, *, examination=None, subject=None, topic=None) -> list[Question]:
    """Generated MCQs become ordinary Question rows (origin=ai_generated) with an 'AI Suggested' answer only."""
    saved = []
    for it in items:
        q = Question.objects.create(created_by=user, origin=Question.Origin.AI_GENERATED, text_en=it["question_en"],
                                    text_hi=it["question_hi"], examination=examination, subject=subject, topic=topic,
                                    difficulty=it["difficulty"], raw_text="")
        for label, t in it["options"].items():
            QuestionOption.objects.create(question=q, label=label, text_en=t["en"], text_hi=t["hi"])
        if it["answer"]:
            apply_answer(q, option=it["answer"], status=CorrectAnswer.Status.AI_SUGGESTED, source=CorrectAnswer.Source.AI,
                         change_type=AnswerHistory.ChangeType.AI_GENERATED, generated_by="assistant",
                         explanation="\n\n".join(x for x in (it["explanation_en"], it["explanation_hi"]) if x))
        else:
            apply_answer(q, option=None, status=CorrectAnswer.Status.NEEDS_MANUAL, source=CorrectAnswer.Source.AI,
                         change_type=AnswerHistory.ChangeType.AI_GENERATED, generated_by="assistant")
        saved.append(q)
    return saved


def generate_mcqs(user, *, instruction: dict, count, language, save, examination=None, subject=None, topic=None, feature="similar_mcqs"):
    data, res = _run(user, feature,
                     f"Write {count} NEW original multiple-choice questions in {LANG_NAMES[language]} (4 options each) matching the "
                     "request. Give the answer only when certain, otherwise null. Provide question_hi/option hi only when the "
                     f"language includes Hindi. Shape: {GENERATED_SHAPE}", json.dumps(instruction, ensure_ascii=False))
    items = _clean_generated(data, language, count)
    if not items:
        raise api_error(providers.AIInvalidResponse("no valid questions"))
    saved = save_generated(user, items, examination=examination, subject=subject, topic=topic) if save else []
    return items, saved


def recommend_topics(user, weak: list[dict], language: str) -> dict:
    """Study plan written from the student's REAL weak topics (computed by analytics, never invented)."""
    facts = [{"subject": w["subject_name"], "topic": w["topic_name"], "accuracy_percent": w["accuracy"], "questions_attempted": w["attempted"]}
             for w in weak]
    data, res = _run(user, "recommend_topics",
                     f'Using ONLY the performance facts given, write a short prioritised study plan in {LANG_NAMES[language]}. '
                     'Do not add numbers that are not in the facts. Shape: {"summary":"","plan":[{"topic":"","advice":""}]}',
                     json.dumps({"weak_topics": facts}, ensure_ascii=False))
    plan = [{"topic": str(p.get("topic", ""))[:200], "advice": str(p.get("advice", ""))[:1000]}
            for p in (data.get("plan") if isinstance(data.get("plan"), list) else []) if isinstance(p, dict) and p.get("advice")]
    if not plan:
        raise api_error(providers.AIInvalidResponse("no plan"))
    return {"summary": str(data.get("summary", ""))[:1500], "plan": plan[:10], "based_on": facts, "language": language}


def analyze_mistakes(user, result, language: str) -> dict:
    rows = result.question_results.filter(outcome="incorrect").select_related("question").prefetch_related("question__options")[:20]
    items = []
    for r in rows:
        q = r.question
        items.append({"question": q.text_en or q.text_hi, "your_answer": r.selected_option, "correct_answer": r.correct_option,
                      "options": {o.label: (o.text_en or o.text_hi) for o in q.options.all()},
                      "topic": r.topic.name if r.topic else None})
    if not items:
        raise DomainError("There are no incorrect answers to analyse.", "no_mistakes")
    data, res = _run(user, "analyze_mistakes",
                     f'Look at these wrong answers and explain the likely patterns and how to fix them, in {LANG_NAMES[language]}. '
                     'Shape: {"patterns":["..."],"advice":["..."]}', json.dumps({"mistakes": items}, ensure_ascii=False))
    pats = [str(x) for x in data.get("patterns", []) if isinstance(x, str)][:10]
    adv = [str(x) for x in data.get("advice", []) if isinstance(x, str)][:10]
    if not pats and not adv:
        raise api_error(providers.AIInvalidResponse("empty"))
    return {"patterns": pats, "advice": adv, "mistakes_analysed": len(items), "language": language}
