"""End-to-end pipeline tests on REAL generated documents (text PDF, scanned PDF, images; English + Hindi)."""
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.question_papers import services
from apps.question_papers.models import UploadedPaper
from apps.questions.models import Question

from . import factories as f

pytestmark = pytest.mark.django_db


def upload(user, name, data, capture, **kw):
    with capture(execute=True):
        paper = services.create_paper(user=user, files=[SimpleUploadedFile(name, data)], title=kw.pop("title", "Test paper"), **kw)
    paper.refresh_from_db()
    return paper


def texts(paper):
    return [(q.question_number, q.text_en, q.text_hi, [(o.label, o.text_en, o.text_hi) for o in q.options.all()])
            for q in paper.questions.order_by("question_number")]


def test_text_pdf_english_full_flow(student, django_capture_on_commit_callbacks):
    p = upload(student, "en.pdf", f.make_pdf(f.EN_QUESTIONS), django_capture_on_commit_callbacks)
    assert p.status == "awaiting_verification", p.error_message
    assert p.extraction_method == "text" and p.questions_found == 3 and p.progress_percent == 100
    rows = texts(p)
    assert [r[0] for r in rows] == [1, 2, 3]
    assert "capital of Rajasthan" in rows[0][1]
    assert [o[0] for o in rows[0][3]] == ["A", "B", "C", "D"]
    assert rows[0][3][0][1] == "Jaipur"
    assert student.notifications.filter(type="paper_processed").exists()


def test_text_pdf_hindi(student, django_capture_on_commit_callbacks):
    p = upload(student, "hi.pdf", f.make_pdf(f.HI_QUESTIONS), django_capture_on_commit_callbacks)
    assert p.status == "awaiting_verification", p.error_message
    rows = texts(p)
    assert len(rows) == 3
    assert "राजस्थान की राजधानी" in rows[0][2]
    assert rows[0][3][0][2] == "जयपुर"


def test_scanned_pdf_hindi_uses_ocr(student, django_capture_on_commit_callbacks):
    p = upload(student, "scan.pdf", f.make_scanned_pdf(f.HI_QUESTIONS), django_capture_on_commit_callbacks)
    assert p.status == "awaiting_verification", (p.error_message, p.warnings)
    assert p.extraction_method == "ocr"
    assert p.extracted_pages[0]["method"] == "ocr" and p.extracted_pages[0]["confidence"] > 0.5
    rows = texts(p)
    assert len(rows) == 3, rows
    assert "राजस्थान" in rows[0][2]
    assert [o[0] for o in rows[1][3]] == ["A", "B", "C", "D"]      # tolerant of OCR misreading (B) as (8)


def test_image_english_ocr(student, django_capture_on_commit_callbacks):
    p = upload(student, "q.png", f.make_image(f.EN_QUESTIONS, "png"), django_capture_on_commit_callbacks)
    assert p.status == "awaiting_verification", (p.error_message, p.warnings)
    rows = texts(p)
    assert len(rows) == 3
    assert "Chambal" in " ".join(o[1] for o in rows[1][3])


def test_multiple_images_one_paper(student, django_capture_on_commit_callbacks):
    imgs = [SimpleUploadedFile("1.jpg", f.make_image(f.EN_QUESTIONS[:2], "jpg")),
            SimpleUploadedFile("2.jpg", f.make_image(f.HI_QUESTIONS[:2], "jpg"))]
    with django_capture_on_commit_callbacks(execute=True):
        p = services.create_paper(user=student, files=imgs, title="Two pages")
    p.refresh_from_db()
    assert p.status == "awaiting_verification", (p.error_message, p.warnings)
    assert p.page_count == 2 and p.files.count() == 2


def test_multi_page_pdf_numbers_continue(student, django_capture_on_commit_callbacks):
    p = upload(student, "m.pdf", f.make_pdf(f.EN_QUESTIONS, pages=3), django_capture_on_commit_callbacks)
    assert p.page_count == 3 and p.questions_found == 3
    assert sorted(p.questions.values_list("source_page", flat=True)) == [1, 2, 3]


def test_blank_pdf_fails_with_clear_message(student, django_capture_on_commit_callbacks):
    import pymupdf
    d = pymupdf.open(); d.new_page(); data = d.tobytes()
    p = upload(student, "blank.pdf", data, django_capture_on_commit_callbacks)
    assert p.status == "failed" and "No questions" in p.error_message
    assert student.notifications.filter(type="paper_failed").exists()


def test_duplicate_upload_blocked_unless_allowed(student, django_capture_on_commit_callbacks):
    from apps.core.exceptions import Conflict
    data = f.make_pdf(f.EN_QUESTIONS)
    upload(student, "a.pdf", data, django_capture_on_commit_callbacks)
    with pytest.raises(Conflict):
        upload(student, "a.pdf", data, django_capture_on_commit_callbacks)
    assert upload(student, "a.pdf", data, django_capture_on_commit_callbacks, allow_duplicate=True)


def test_originals_stored_and_signed_url(student, django_capture_on_commit_callbacks):
    from apps.core.storage import get_storage
    p = upload(student, "en.pdf", f.make_pdf(f.EN_QUESTIONS), django_capture_on_commit_callbacks)
    path = p.files.get().storage_path
    assert get_storage().exists(path)
    assert services.download_urls(p, student)[0]["url"].startswith("memory://")


def test_storage_failure_leaves_no_paper(student, monkeypatch):
    from apps.core.storage import MemoryStorage, StorageError
    def boom(*a, **k): raise StorageError("down")
    monkeypatch.setattr(MemoryStorage, "upload", boom)
    with pytest.raises(StorageError):
        services.create_paper(user=student, files=[SimpleUploadedFile("a.pdf", f.make_pdf(f.EN_QUESTIONS))], title="x")
    assert not UploadedPaper.objects.exists()


def test_broker_down_processes_inline_instead_of_failing(student, monkeypatch, settings, django_capture_on_commit_callbacks):
    settings.CELERY_TASK_ALWAYS_EAGER = False
    from apps.question_papers.tasks import process_paper_task
    monkeypatch.setattr(process_paper_task, "delay", lambda *a, **k: (_ for _ in ()).throw(ConnectionError("redis down")))
    p = upload(student, "a.pdf", f.make_pdf(f.EN_QUESTIONS), django_capture_on_commit_callbacks)
    assert p.status == "awaiting_verification" and p.error_message == ""          # processed inside the request
    assert p.questions.count() == 3


def test_broker_down_and_inline_also_fails_marks_failed_not_lost(student, monkeypatch, settings, django_capture_on_commit_callbacks):
    settings.CELERY_TASK_ALWAYS_EAGER = False
    from apps.question_papers.tasks import process_paper_task
    boom = lambda *a, **k: (_ for _ in ()).throw(ConnectionError("redis down"))
    monkeypatch.setattr(process_paper_task, "delay", boom)
    monkeypatch.setattr(process_paper_task, "apply", boom)
    p = upload(student, "a.pdf", f.make_pdf(f.EN_QUESTIONS), django_capture_on_commit_callbacks)
    assert p.status == "failed" and "reprocess" in p.error_message


def test_ocr_engine_missing_reported(student, monkeypatch, django_capture_on_commit_callbacks):
    import pytesseract
    monkeypatch.setattr(pytesseract, "get_languages", lambda config="": (_ for _ in ()).throw(pytesseract.TesseractNotFoundError()))
    p = upload(student, "scan.pdf", f.make_scanned_pdf(f.EN_QUESTIONS), django_capture_on_commit_callbacks)
    assert p.status == "failed" and "Tesseract" in p.error_message


def test_missing_language_data_warns(student, monkeypatch, django_capture_on_commit_callbacks):
    import pytesseract
    monkeypatch.setattr(pytesseract, "get_languages", lambda config="": ["eng", "osd"])
    p = upload(student, "q.png", f.make_image(f.EN_QUESTIONS), django_capture_on_commit_callbacks)
    assert any("hin" in w for w in p.warnings)


def test_reprocess_confirm_delete(student, django_capture_on_commit_callbacks):
    from apps.core.exceptions import Conflict, DomainError
    p = upload(student, "en.pdf", f.make_pdf(f.EN_QUESTIONS), django_capture_on_commit_callbacks)
    with django_capture_on_commit_callbacks(execute=True):
        services.reprocess(p, student)
    p.refresh_from_db()
    assert p.status == "awaiting_verification" and p.questions.count() == 3
    p = services.confirm_review(p, student)
    assert p.status == "approved" and p.questions.filter(verification_status="verified").count() == 3
    with pytest.raises(Conflict):
        services.confirm_review(p, student)                      # already approved
    with pytest.raises(Conflict):
        services.reprocess(p, student)                            # human-verified work needs force
    services.delete_paper(p, student)
    assert not UploadedPaper.objects.exists() and not Question.objects.exists()


def test_other_user_cannot_touch_paper(student, make_user, django_capture_on_commit_callbacks):
    from apps.core.exceptions import Forbidden
    p = upload(student, "en.pdf", f.make_pdf(f.EN_QUESTIONS), django_capture_on_commit_callbacks)
    other = make_user("student")
    for fn in (services.reprocess, services.confirm_review, services.delete_paper, services.download_urls):
        with pytest.raises(Forbidden):
            fn(p, other)


def test_garbled_text_layer_falls_back_to_ocr(student, django_capture_on_commit_callbacks):
    """Generated Hindi PDF has an unmapped (garbled) text layer -> must be read by OCR instead."""
    p = upload(student, "hi.pdf", f.make_pdf(f.HI_QUESTIONS), django_capture_on_commit_callbacks)
    assert p.extracted_pages[0]["method"] == "ocr"
    assert "राजस्थान" in texts(p)[0][2]


def test_clean_hindi_text_layer_is_used_directly(student, django_capture_on_commit_callbacks):
    import pymupdf
    doc = pymupdf.open(); page = doc.new_page()
    y = 60
    for i, (q, opts) in enumerate(f.HI_QUESTIONS, 1):
        for line in [f"{i}. {q}"] + [f"({l}) {o}" for l, o in zip("ABCD", opts)]:
            page.insert_text((50, y), line, fontname="fs", fontfile=f.FREE_SERIF, fontsize=12)
            y += 20
    p = upload(student, "clean.pdf", doc.tobytes(), django_capture_on_commit_callbacks)
    assert p.extraction_method == "text" and p.questions_found == 3, (p.error_message, p.extracted_pages)
    assert texts(p)[2][3][3][2] == "बाड़मेर"


def test_text_layer_reliability():
    from apps.question_papers.extraction import text_layer_is_reliable as ok
    assert ok("1. Capital of India? (A) Delhi")
    assert ok("राजस्थान की राजधानी क्या है?")
    assert not ok("राज⮕थान की राजधानी ⭽या है⸅ ")
    assert not ok("   ")


def test_answers_in_paper_are_stored_as_source_supported_not_official(student, django_capture_on_commit_callbacks):
    import pymupdf
    doc = pymupdf.open(); page = doc.new_page()
    lines = ["1. Which city is the capital of Rajasthan?", "(A) Jaipur", "(B) Jodhpur", "(C) Udaipur", "(D) Kota",
             "2. Which river flows through Kota?", "(A) Chambal", "(B) Luni", "(C) Banas", "(D) Sabarmati",
             "Answer Key", "1-A 2-A"]
    for i, l in enumerate(lines):
        page.insert_text((50, 60 + 18 * i), l, fontsize=12)
    p = upload(student, "key.pdf", doc.tobytes(), django_capture_on_commit_callbacks)
    assert p.questions_found == 2
    a1 = p.questions.get(question_number=1).answer
    assert a1.correct_option == "A" and a1.verification_status == "source_supported" and a1.answer_source == "uploader_key"
    assert not a1.question.references.filter(is_official=True).exists()
    assert a1.question.answer_history.count() == 1


def test_without_a_worker_the_job_runs_in_a_background_thread_and_upload_returns_at_once(student, monkeypatch, settings, django_capture_on_commit_callbacks):
    """Render Free: eager mode + PROCESS_IN_BACKGROUND_THREAD -> the request does not wait for OCR; the thread finishes the paper."""
    from apps.question_papers import services as svc
    started = []

    class FakeThread:
        def __init__(self, target, name=None, daemon=None): self.target, self.daemon = target, daemon
        def start(self): started.append(self)                       # not run yet: the HTTP request has already "returned"
    monkeypatch.setattr(svc.threading, "Thread", FakeThread)
    monkeypatch.setattr(svc, "_close_thread_connections", lambda: None)
    settings.CELERY_TASK_ALWAYS_EAGER, settings.PROCESS_IN_BACKGROUND_THREAD = True, True
    p = upload(student, "bg.pdf", f.make_pdf(f.EN_QUESTIONS), django_capture_on_commit_callbacks)
    assert len(started) == 1 and started[0].daemon is True
    assert p.status == "queued" and p.questions.count() == 0                 # upload answered before the work happened
    started[0].target()                                                       # the thread does the work
    p.refresh_from_db()
    assert p.status == "awaiting_verification" and p.questions.count() == 3


def test_typed_pdf_is_read_from_its_text_layer_without_running_ocr(student, monkeypatch, django_capture_on_commit_callbacks):
    from apps.question_papers import extraction
    def no_ocr(*a, **k): raise AssertionError("OCR must not run for a typed PDF")
    monkeypatch.setattr(extraction, "ocr_image", no_ocr)
    monkeypatch.setattr(extraction, "ocr_languages", no_ocr)
    p = upload(student, "typed.pdf", f.make_pdf(f.EN_QUESTIONS), django_capture_on_commit_callbacks)
    assert p.status == "awaiting_verification" and p.extraction_method == "text" and p.questions.count() == 3
