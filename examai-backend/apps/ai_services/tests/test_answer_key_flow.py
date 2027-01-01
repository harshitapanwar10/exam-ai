"""Answer-key workflow: selected/regenerate/retry, status endpoint, automatic generation after extraction, no-worker dispatch."""
import pytest

from apps.ai_services import providers
from apps.ai_services.models import AIJob
from apps.ai_services.providers import AIResult
from apps.question_papers import pipeline
from apps.question_papers.tests import factories as f

from .conftest import answers_json

pytestmark = pytest.mark.django_db
GEN = lambda pid: f"/api/v1/ai/papers/{pid}/generate-answers/"
STATUS = lambda pid: f"/api/v1/ai/papers/{pid}/answer-status/"


def item(i, ans="A", **kw):
    return {"id": i, "answer": ans, "confidence": 0.9, "needs_manual": False, "explanation_en": "because", "explanation_hi": "",
            "short_explanation": "s", "source_urls": [], **kw}


def post(c, paper, capture, **body):
    with capture(execute=True):
        return c.post(GEN(paper.pk), body, format="json")


def test_only_selected_questions_are_sent_and_regenerate_overrides_a_previous_answer(auth, student, paper, fake_ai, django_capture_on_commit_callbacks):
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "C")]), [], "fake-1"))
    c = auth(student)
    q2 = paper.questions.get(question_number=2)
    r = post(c, paper, django_capture_on_commit_callbacks, question_ids=[str(q2.pk)])
    assert r.status_code == 202
    job = AIJob.objects.get()
    assert job.total == 1 and job.processed == 1 and job.question_ids == [str(q2.pk)]
    assert paper.questions.get(question_number=2).answer.correct_option == "C"
    assert not hasattr(paper.questions.get(question_number=1), "answer") or paper.questions.get(question_number=1).answer is None


def test_a_question_from_another_paper_cannot_be_selected(auth, student, paper, fake_ai, django_capture_on_commit_callbacks):
    from apps.questions.models import Question
    fake_ai(lambda pr, s: AIResult(answers_json([item(1)]), [], "fake-1"))
    stray = Question.objects.create(text_en="other")
    r = post(auth(student), paper, django_capture_on_commit_callbacks, question_ids=[str(stray.pk)])
    assert r.status_code == 400 and r.json()["error"]["code"] == "bad_question_selection"


def test_retry_only_missing_skips_questions_that_already_have_an_answer(auth, student, paper, fake_ai, django_capture_on_commit_callbacks):
    seen = []
    def script(prompt, search):
        seen.append(prompt)
        return AIResult(answers_json([item(1, "B"), item(2, "B")]), [], "fake-1")
    fake_ai(script)
    c = auth(student)
    q1 = paper.questions.get(question_number=1)
    from apps.questions.services import apply_answer
    from apps.questions.models import CorrectAnswer
    apply_answer(q1, option="D", status=CorrectAnswer.Status.AI_SUGGESTED, source=CorrectAnswer.Source.AI, change_type="ai_generated",
                 generated_by="x", confidence=0.5, reason="t", explanation="", short_explanation="")
    post(c, paper, django_capture_on_commit_callbacks, only_missing=True)
    job = AIJob.objects.get()
    assert job.total == 2 and job.skipped == 1
    assert "Capital of Rajasthan?" not in seen[0]                                   # question 1 was not sent again
    assert paper.questions.get(question_number=1).answer.correct_option == "D"      # and was not changed


def test_status_endpoint_reports_ai_set_up_counts_and_latest_job(auth, student, paper, fake_ai, django_capture_on_commit_callbacks):
    c = auth(student)
    s = c.get(STATUS(paper.pk)).json()
    assert s["summary"]["total"] == 3 and s["summary"]["no_answer"] == 3 and s["job"] is None
    fake_ai(lambda pr, se: AIResult(answers_json([item(1), item(2), {"id": 3, "answer": None, "needs_manual": True}]), [], "fake-1"))
    post(c, paper, django_capture_on_commit_callbacks)
    s = c.get(STATUS(paper.pk)).json()
    assert s["ai"]["configured"] is True and s["ai"]["provider"] == "fake"
    assert s["summary"]["ai_suggested"] == 2 and s["summary"]["needs_manual"] == 1 and s["job"]["status"] == "completed"
    assert "api_key" not in str(s).lower()


def test_status_says_not_configured_without_an_api_key(auth, student, paper, settings):
    settings.AI_API_KEY = ""
    assert auth(student).get("/api/v1/ai/status/").json() == {"configured": False, "provider": None, "model": None, "internet_research": False, "search": {"strategy": "none", "sources": []}, "library_ready": False}
    r = auth(student).post(GEN(paper.pk), {}, format="json")
    assert r.status_code == 503 and r.json()["error"]["code"] == "ai_not_configured"


def test_other_users_cannot_see_or_start_a_papers_answer_key(auth, student, make_user, paper):
    other = auth(make_user())
    assert other.get(STATUS(paper.pk)).status_code == 404
    assert other.post(GEN(paper.pk), {}, format="json").status_code == 404


def test_automatic_answer_key_starts_after_extraction(student, fake_ai, monkeypatch, django_capture_on_commit_callbacks):
    from django.core.files.uploadedfile import SimpleUploadedFile
    from apps.question_papers import services
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "A"), item(2, "A"), item(3, "A")]), [], "fake-1"))
    with django_capture_on_commit_callbacks(execute=True):
        paper = services.create_paper(user=student, files=[SimpleUploadedFile("a.pdf", f.make_pdf(f.EN_QUESTIONS))], title="auto",
                                      auto_answer_key=True)
    paper.refresh_from_db()
    assert paper.status == "awaiting_verification"
    job = AIJob.objects.get(paper=paper)
    assert job.status == "completed" and job.processed == 3
    assert all(q.answer.correct_option == "A" for q in paper.questions.all())


def test_automatic_answer_key_is_skipped_with_a_note_when_ai_is_not_configured(student, settings, django_capture_on_commit_callbacks):
    from django.core.files.uploadedfile import SimpleUploadedFile
    from apps.question_papers import services
    settings.AI_API_KEY = ""
    with django_capture_on_commit_callbacks(execute=True):
        paper = services.create_paper(user=student, files=[SimpleUploadedFile("a.pdf", f.make_pdf(f.EN_QUESTIONS))], title="noai",
                                      auto_answer_key=True)
    paper.refresh_from_db()
    assert paper.status == "awaiting_verification" and not AIJob.objects.exists()           # extraction itself is never affected
    assert any("Automatic answer key was not started" in str(w) for w in paper.warnings)


def test_without_a_worker_the_job_runs_in_a_background_thread(auth, student, paper, fake_ai, monkeypatch, settings, django_capture_on_commit_callbacks):
    from apps.core import jobs
    started = []

    class FakeThread:
        def __init__(self, target, name=None, daemon=None): self.target = target
        def start(self): started.append(self)
    monkeypatch.setattr(jobs.threading, "Thread", FakeThread)
    monkeypatch.setattr(jobs, "_close_thread_connections", lambda: None)
    settings.CELERY_TASK_ALWAYS_EAGER, settings.PROCESS_IN_BACKGROUND_THREAD = True, True
    fake_ai(lambda pr, s: AIResult(answers_json([item(1), item(2), item(3)]), [], "fake-1"))
    r = post(auth(student), paper, django_capture_on_commit_callbacks)
    assert r.status_code == 202 and r.json()["status"] == "queued" and len(started) == 1
    started[0].target()
    assert AIJob.objects.get().status == "completed"


def test_queue_down_falls_back_to_running_here(auth, student, paper, fake_ai, monkeypatch, settings, django_capture_on_commit_callbacks):
    from apps.ai_services.tasks import generate_answers_task
    settings.CELERY_TASK_ALWAYS_EAGER, settings.PROCESS_IN_BACKGROUND_THREAD = False, False
    monkeypatch.setattr(generate_answers_task, "delay", lambda *a, **k: (_ for _ in ()).throw(ConnectionError("redis down")))
    fake_ai(lambda pr, s: AIResult(answers_json([item(1), item(2), item(3)]), [], "fake-1"))
    post(auth(student), paper, django_capture_on_commit_callbacks)
    assert AIJob.objects.get().status == "completed"
