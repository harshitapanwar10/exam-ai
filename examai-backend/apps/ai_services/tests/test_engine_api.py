import json

import pytest

from apps.ai_services import providers
from apps.ai_services.models import AIJob, AIProcessingLog
from apps.ai_services.providers import AIResult
from apps.questions.models import CorrectAnswer
from apps.questions.services import apply_answer
from apps.subjects.models import Subject

from .conftest import answers_json

pytestmark = pytest.mark.django_db
GEN = lambda pid: f"/api/v1/ai/papers/{pid}/generate-answers/"


def item(i, ans="A", urls=(), conf=0.9, **kw):
    return {"id": i, "answer": ans, "confidence": conf, "needs_manual": False, "explanation_en": "because",
            "explanation_hi": "", "short_explanation": "s", "source_urls": list(urls), **kw}


def run(c, paper, force=False, capture=None):
    with capture(execute=True):
        return c.post(GEN(paper.pk), {"force": force}, format="json")


def test_generate_answers_status_rules(auth, student, paper, fake_ai, django_capture_on_commit_callbacks):
    sources = [{"title": "rpsc.rajasthan.gov.in", "url": "https://vertexai.example/r/1"}]
    def script(prompt, search):
        return AIResult(answers_json([
            item(1, "A", urls=["https://rpsc.rajasthan.gov.in/key.pdf"], conf=1.0),     # grounded + official domain
            item(2, "B", urls=["https://made-up.example/x"]),                              # cited URL not in provider sources
            {"id": 3, "answer": None, "needs_manual": True, "confidence": 0.2},         # model declined
            item(99, "A"),                                                                 # unknown id -> ignored
        ]), sources, "fake-1")
    fake_ai(script)
    r = run(auth(student), paper, capture=django_capture_on_commit_callbacks)
    assert r.status_code == 202
    job = AIJob.objects.get()
    assert (job.status, job.total, job.processed) == ("completed", 3, 3)
    assert (job.source_supported, job.ai_suggested, job.needs_manual) == (1, 1, 1)
    a1, a2, a3 = (paper.questions.get(question_number=n).answer for n in (1, 2, 3))
    assert a1.verification_status == "source_supported" and a1.correct_option == "A"
    assert a1.question.references.get().is_official is True            # official source recorded ...
    assert a1.verification_status != "officially_verified"             # ... but AI can never reach official status
    assert a2.verification_status == "ai_suggested" and not a2.question.references.exists()
    assert a3.verification_status == "needs_manual_verification" and a3.correct_option is None
    assert a1.ai_confidence_score == 1.0 and a1.generated_by == "fake:fake-1"
    assert a1.question.answer_history.get().change_type == "ai_generated"
    assert student.notifications.filter(type="answers_ready").exists()
    assert AIProcessingLog.objects.filter(feature="paper_answers", status="success", job=job).count() == 1


def test_invalid_option_and_garbage_values_are_neutralised(auth, student, paper, fake_ai, django_capture_on_commit_callbacks):
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "Z"), item(2, "b", conf="high"), item(3, True)]), []))
    run(auth(student), paper, capture=django_capture_on_commit_callbacks)
    a = {n: paper.questions.get(question_number=n).answer for n in (1, 2, 3)}
    assert a[1].correct_option is None and a[1].verification_status == "needs_manual_verification"
    assert a[2].correct_option == "B" and a[2].ai_confidence_score is None and a[2].verification_status == "ai_suggested"
    assert a[3].correct_option is None


def test_missing_questions_in_response_are_retried_then_shown_as_generation_failed(auth, student, paper, fake_ai, django_capture_on_commit_callbacks):
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "A")] if '"id": 2' in pr else []), []))      # the one-question retries get nothing
    run(auth(student), paper, capture=django_capture_on_commit_callbacks)
    assert paper.questions.get(question_number=2).answer.verification_status == "generation_failed"      # retried alone first; never a silent blank


def test_protected_answers_not_overwritten_unless_forced(auth, student, paper, fake_ai, django_capture_on_commit_callbacks):
    q1, q2, q3 = (paper.questions.get(question_number=n) for n in (1, 2, 3))
    apply_answer(q1, option="D", status="corrected", source="manual", change_type="manual_correction", user=student, reason="r")
    apply_answer(q2, option="C", status="source_supported", source="uploader_key", change_type="uploader_key")
    fake_ai(lambda pr, s: AIResult(answers_json([item(i, "A") for i in (1, 2, 3)]), []))
    run(auth(student), paper, capture=django_capture_on_commit_callbacks)
    job = AIJob.objects.get()
    assert job.skipped == 2 and job.processed == 1
    assert q1.answer.__class__.objects.get(question=q1).correct_option == "D"
    assert CorrectAnswer.objects.get(question=q2).correct_option == "C"
    # force re-runs everything
    AIJob.objects.all().delete()
    run(auth(student), paper, force=True, capture=django_capture_on_commit_callbacks)
    assert CorrectAnswer.objects.get(question=q1).correct_option == "A"
    assert q1.answer_history.count() == 2


def test_batches_and_search_flag(auth, student, paper, fake_ai, settings, django_capture_on_commit_callbacks):
    settings.AI_ANSWER_BATCH_SIZE = 2
    F = fake_ai(lambda pr, s: AIResult(answers_json([item(1, "A"), item(2, "A")]), []))
    run(auth(student), paper, capture=django_capture_on_commit_callbacks)
    assert len(F.calls) == 2 and all(c["search"] for c in F.calls)
    settings.AI_WEB_SEARCH = False
    AIJob.objects.all().delete(); F.calls.clear()
    run(auth(student), paper, force=True, capture=django_capture_on_commit_callbacks)
    assert not any(c["search"] for c in F.calls)


def test_provider_failure_marks_job_failed_and_partial_failure_completes(auth, student, paper, fake_ai, settings, django_capture_on_commit_callbacks):
    def boom(pr, s): raise providers.AIProviderError("quota exhausted")
    fake_ai(boom)
    run(auth(student), paper, capture=django_capture_on_commit_callbacks)
    j = AIJob.objects.get()
    assert j.status == "failed" and "quota" in j.error and j.failed_batches == 1
    assert student.notifications.filter(type="answers_ready", title="Answer generation failed").exists()
    assert not CorrectAnswer.objects.filter(correct_option__isnull=False).exists()      # nothing invented (questions are only flagged 'generation failed')
    assert set(CorrectAnswer.objects.values_list('verification_status', flat=True)) == {'generation_failed'}
    # partial: first batch OK, second fails
    AIJob.objects.all().delete(); settings.AI_ANSWER_BATCH_SIZE = 2
    state = {"n": 0}
    def flaky(pr, s):
        state["n"] += 1
        if state["n"] == 2: raise providers.AIProviderError("blip")
        return AIResult(answers_json([item(1, "A"), item(2, "B")]), [])
    fake_ai(flaky)
    run(auth(student), paper, force=True, capture=django_capture_on_commit_callbacks)
    j = AIJob.objects.get()
    assert j.status == "completed" and j.processed == 2 and j.failed_batches == 1 and "blip" in j.error


def test_invalid_json_response_logged(auth, student, paper, fake_ai, django_capture_on_commit_callbacks):
    fake_ai(lambda pr, s: AIResult("sorry, I cannot do that", []))
    run(auth(student), paper, capture=django_capture_on_commit_callbacks)
    assert AIJob.objects.get().status == "failed"
    assert AIProcessingLog.objects.get().status == "invalid_response"


def test_not_configured_is_clear_503(auth, student, paper, settings):
    settings.AI_API_KEY = ""
    r = auth(student).post(GEN(paper.pk), {}, format="json")
    assert r.status_code == 503 and r.json()["error"]["code"] == "ai_not_configured"
    assert not AIJob.objects.exists()


def test_taxonomy_mapped_only_to_existing(auth, student, paper, fake_ai, django_capture_on_commit_callbacks):
    from apps.examinations.models import Examination
    exam = Examination.objects.create(name="RPSC"); gk = Subject.objects.create(examination=exam, name="Rajasthan GK")
    paper.examination = exam; paper.save()
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "A", subject="rajasthan gk", difficulty="hard"),
                                                 item(2, "A", subject="Astrology")]), []))
    run(auth(student), paper, capture=django_capture_on_commit_callbacks)
    q1, q2 = (paper.questions.get(question_number=n) for n in (1, 2))
    assert q1.subject == gk and q1.difficulty == "hard" and q2.subject is None
    assert Subject.objects.count() == 1


def test_permissions_and_state_rules(auth, student, make_user, paper, fake_ai, admin_user):
    fake_ai(lambda pr, s: AIResult(answers_json([]), []))
    assert auth(make_user("student")).post(GEN(paper.pk), {}, format="json").status_code == 404
    paper.status = "processing"; paper.save()
    assert auth(student).post(GEN(paper.pk), {}, format="json").json()["error"]["code"] == "paper_not_ready"
    paper.status = "awaiting_verification"; paper.save()
    assert auth(admin_user).post(GEN(paper.pk), {}, format="json").status_code == 202
    assert auth(student).post(GEN(paper.pk), {}, format="json").status_code == 409      # one active job per paper
    from rest_framework.test import APIClient
    assert APIClient().post(GEN(paper.pk), {}, format="json").status_code == 401


def test_paper_job_daily_quota(auth, student, paper, fake_ai, settings, django_capture_on_commit_callbacks):
    settings.AI_PAPER_ANSWER_LIMIT_PER_DAY = 1
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "A")]), []))
    assert run(auth(student), paper, capture=django_capture_on_commit_callbacks).status_code == 202
    r = run(auth(student), paper, force=True, capture=django_capture_on_commit_callbacks)
    assert r.status_code == 429 and r.json()["error"]["code"] == "ai_paper_quota_exceeded"


def test_jobs_endpoints_are_private(auth, student, make_user, paper, fake_ai, django_capture_on_commit_callbacks):
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "A")]), []))
    run(auth(student), paper, capture=django_capture_on_commit_callbacks)
    jid = AIJob.objects.get().pk
    d = auth(student).get(f"/api/v1/ai/jobs/{jid}/").data
    assert d["progress_percent"] == 100 and d["status"] == "completed"
    other = auth(make_user("student"))
    assert other.get("/api/v1/ai/jobs/").data["count"] == 0 and other.get(f"/api/v1/ai/jobs/{jid}/").status_code == 404


# ------------------------------------------------------------------ study assistant
def test_ask_returns_answer_and_sources_and_counts_quota(auth, student, fake_ai):
    F = fake_ai(lambda pr, s: AIResult('{"answer":"Jaipur"}', [{"title": "NCERT", "url": "https://ncert.nic.in/x"}] * 1))
    r = auth(student).post("/api/v1/ai/ask/", {"question": "Capital of Rajasthan?", "language": "hi"}, format="json")
    assert r.status_code == 200 and r.data["answer"] == "Jaipur" and r.data["sources"][0]["url"].startswith("https://ncert")
    assert "Hindi" in F.calls[0]["system"]
    assert auth(student).get("/api/v1/ai/usage/").data["used"] == 1


def test_assistant_quota_enforced_per_role(auth, student, admin_user, fake_ai, settings):
    settings.AI_DAILY_LIMITS = {**settings.AI_DAILY_LIMITS, "student": 2}
    fake_ai(lambda pr, s: AIResult('{"answer":"x"}', []))
    c = auth(student)
    codes = [c.post("/api/v1/ai/ask/", {"question": "q"}, format="json").status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    assert auth(admin_user).post("/api/v1/ai/ask/", {"question": "q"}, format="json").status_code == 200


def test_assistant_validation_and_bad_ai_output(auth, student, fake_ai):
    c = auth(student)
    assert c.post("/api/v1/ai/ask/", {}, format="json").status_code == 400
    assert c.post("/api/v1/ai/ask/", {"question": "q", "language": "fr"}, format="json").status_code == 400
    fake_ai(lambda pr, s: AIResult('{"unexpected": 1}', []))
    r = c.post("/api/v1/ai/ask/", {"question": "q"}, format="json")
    assert r.status_code == 503 and r.json()["error"]["code"] == "ai_invalid_response"
    fake_ai(lambda pr, s: (_ for _ in ()).throw(providers.AIProviderError("secret internal detail")))
    r = c.post("/api/v1/ai/ask/", {"question": "q"}, format="json")
    assert r.status_code == 503 and "secret" not in r.content.decode()           # provider internals never leaked


def test_explain_mcq_freetext_and_owned_question(auth, student, make_user, paper, fake_ai):
    fake_ai(lambda pr, s: AIResult('{"correct_option":"B","explanation":"because","why_others_wrong":{"A":"no","Z":"junk"}}', []))
    c = auth(student)
    r = c.post("/api/v1/ai/explain-mcq/", {"question_text": "2+2?", "options": {"A": "3", "B": "4"}}, format="json")
    assert r.data["correct_option"] == "B" and r.data["why_others_wrong"] == {"A": "no"} and r.data["is_ai_opinion"]
    q = paper.questions.first()
    assert c.post("/api/v1/ai/explain-mcq/", {"question_id": str(q.pk)}, format="json").status_code == 200
    assert auth(make_user("student")).post("/api/v1/ai/explain-mcq/", {"question_id": str(q.pk)}, format="json").status_code == 404
    assert c.post("/api/v1/ai/explain-mcq/", {"question_text": "x", "options": {"A": "1"}}, format="json").status_code == 400
    assert c.post("/api/v1/ai/explain-mcq/", {"question_text": "x", "options": {"A": "1", "Q": "2"}}, format="json").status_code == 400


def gen_script(n=2):
    qs = [{"question_en": f"Gen {i}?", "question_hi": "", "options": {"A": {"en": "a"}, "B": {"en": "b"}, "C": {"en": "c"}, "D": {"en": "d"}},
           "answer": "C", "explanation_en": "why", "difficulty": "easy"} for i in range(n)]
    qs.append({"question_en": "broken", "options": {"A": {"en": "only one"}}})           # invalid -> dropped
    return lambda pr, s: AIResult(json.dumps({"questions": qs}), [])


def test_similar_mcqs_save_or_preview(auth, student, paper, fake_ai):
    fake_ai(gen_script(2))
    q = paper.questions.first()
    c = auth(student)
    r = c.post("/api/v1/ai/similar-mcqs/", {"question_id": str(q.pk), "count": 5}, format="json")
    assert len(r.data["generated"]) == 2 and r.data["saved_questions"] == []
    from apps.questions.models import Question
    assert Question.objects.filter(origin="ai_generated").count() == 0
    r = c.post("/api/v1/ai/similar-mcqs/", {"question_id": str(q.pk), "count": 5, "save": True}, format="json")
    saved = Question.objects.filter(origin="ai_generated")
    assert saved.count() == 2 and saved[0].created_by == student
    assert saved[0].answer.verification_status == "ai_suggested" and saved[0].options.count() == 4
    assert c.post("/api/v1/ai/similar-mcqs/", {"question_id": str(q.pk), "count": 50}, format="json").status_code == 400


def test_topic_questions_uses_taxonomy_and_validates(auth, student, fake_ai):
    from apps.examinations.models import Examination
    from apps.subjects.models import Topic
    exam = Examination.objects.create(name="REET"); s = Subject.objects.create(examination=exam, name="EVS")
    t = Topic.objects.create(subject=s, name="Water")
    F = fake_ai(gen_script(3))
    c = auth(student)
    r = c.post("/api/v1/ai/topic-questions/", {"topic": str(t.pk), "count": 3, "language": "en"}, format="json")
    assert r.status_code == 200 and len(r.data["saved_questions"]) == 3
    from apps.questions.models import Question
    gq = Question.objects.filter(origin="ai_generated").first()
    assert gq.topic == t and gq.subject == s and gq.examination == exam
    assert "Water" in F.calls[0]["prompt"] and "REET" in F.calls[0]["prompt"]
    assert c.post("/api/v1/ai/topic-questions/", {"count": 3}, format="json").status_code == 400
    other_s = Subject.objects.create(examination=exam, name="Math")
    assert c.post("/api/v1/ai/topic-questions/", {"topic": str(t.pk), "subject": str(other_s.pk)}, format="json").status_code == 400


def test_concept_and_notes_shapes(auth, student, fake_ai):
    fake_ai(lambda pr, s: AIResult('{"title":"T","explanation":"e","key_points":["a",1],"exam_tips":["t"]}', []))
    r = auth(student).post("/api/v1/ai/explain-concept/", {"topic": "Aravalli"}, format="json")
    assert r.data["key_points"] == ["a"]
    fake_ai(lambda pr, s: AIResult('{"title":"N","notes":[{"heading":"H","points":["p"]}]}', []))
    assert auth(student).post("/api/v1/ai/revision-notes/", {"topic": "Aravalli"}, format="json").data["notes"][0]["points"] == ["p"]
    fake_ai(lambda pr, s: AIResult('{"notes":[]}', []))
    assert auth(student).post("/api/v1/ai/revision-notes/", {"topic": "x"}, format="json").status_code == 503


def test_ai_endpoints_require_auth(client):
    for path in ("ask", "explain-concept", "revision-notes", "explain-mcq", "similar-mcqs", "topic-questions"):
        assert client.post(f"/api/v1/ai/{path}/", {}, format="json").status_code == 401
    assert client.get("/api/v1/ai/usage/").status_code == 401


# ------------------------------------------------------------------ data-driven features
def _taken(auth, student, mk, picks, **kw):
    from apps.test_attempts.tests.conftest import tq_ids
    test = mk(student, **kw)
    c = auth(student)
    a = c.post("/api/v1/attempts/start/", {"test": str(test.pk)}, format="json").data
    ids = tq_ids(test)
    c.post(f"/api/v1/attempts/{a['id']}/submit/", {"responses": [{"test_question": ids[i], "selected_option": o} for i, o in picks.items()]}, format="json")
    return test, a["id"]


def test_recommend_topics_uses_only_real_data(auth, student, fake_ai):
    from apps.examinations.models import Examination
    from apps.subjects.models import Topic
    from apps.test_attempts.tests.conftest import make_test
    F = fake_ai(lambda pr, s: AIResult('{"summary":"Focus","plan":[{"topic":"Weak","advice":"Revise"}]}', []))
    c = auth(student)
    r = c.post("/api/v1/ai/recommend-topics/", {}, format="json")
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_enough_data" and not F.calls        # AI never called without data
    exam = Examination.objects.create(name="E"); subj = Subject.objects.create(examination=exam, name="S"); t = Topic.objects.create(subject=subj, name="Weak")
    test = make_test(student, n=2, answers=("A", "B"), marks="1", neg="0")
    for tq in test.test_questions.all():
        tq.question.subject, tq.question.topic = subj, t
        tq.question.save()
    for _ in range(3):                                                    # 3 attempts x 2 wrong answers = 6 attempted, 0 correct
        _taken(auth, student, lambda u, **k: test, {0: "B", 1: "A"})
    r = c.post("/api/v1/ai/recommend-topics/", {}, format="json")
    assert r.status_code == 200 and r.data["plan"][0]["advice"] == "Revise" and r.data["based_on"][0]["topic"] == "Weak"
    assert r.data["based_on"][0]["accuracy_percent"] == 0.0 and r.data["based_on"][0]["questions_attempted"] == 6
    assert "Weak" in F.calls[0]["prompt"]


def test_analyze_mistakes_gated_and_grounded(auth, student, make_user, fake_ai):
    from apps.test_attempts.tests.conftest import make_test
    F = fake_ai(lambda pr, s: AIResult('{"patterns":["rushing"],"advice":["slow down"]}', []))
    taker = make_user("student")
    test = make_test(student, visibility="public", answer_release_policy="manual", marks="1", neg="0")
    _t, aid = _taken(auth, taker, lambda u, **k: test, {0: "B"})
    c = auth(taker)
    assert c.post("/api/v1/ai/analyze-mistakes/", {"attempt": aid}, format="json").json()["error"]["code"] == "answers_not_released"
    assert not F.calls
    auth(student).post(f"/api/v1/tests/{test.pk}/release-answers/")
    r = c.post("/api/v1/ai/analyze-mistakes/", {"attempt": aid}, format="json")
    assert r.status_code == 200 and r.data["patterns"] == ["rushing"] and r.data["mistakes_analysed"] == 1
    assert '"your_answer": "B"' in F.calls[0]["prompt"] and '"correct_answer": "A"' in F.calls[0]["prompt"]
    assert auth(make_user("student")).post("/api/v1/ai/analyze-mistakes/", {"attempt": aid}, format="json").status_code == 404
    perfect, pid = _taken(auth, make_user("student"), make_test, {})
    # a perfect/blank attempt has nothing wrong to analyse
    other = perfect.created_by
    assert auth(other).post("/api/v1/ai/analyze-mistakes/", {"attempt": pid}, format="json").json()["error"]["code"] == "no_mistakes"


def test_topic_questions_can_create_test(auth, student, fake_ai):
    from apps.test_series.models import TestSeries
    fake_ai(gen_script(3))
    r = auth(student).post("/api/v1/ai/topic-questions/", {"topic_text": "Rajasthan rivers", "count": 3, "create_test": True,
                                                           "duration_minutes": 10}, format="json")
    assert r.status_code == 200 and r.data["test"]["question_count"] == 3 and r.data["test"]["publication_status"] == "draft"
    assert TestSeries.objects.get().duration_minutes == 10
    assert auth(student).post("/api/v1/ai/topic-questions/", {"topic_text": "x", "create_test": True, "save": False}, format="json").status_code == 400
