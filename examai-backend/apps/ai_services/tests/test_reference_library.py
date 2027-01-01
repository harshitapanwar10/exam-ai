"""Reference library: REAL PDF text extraction, chunking, page numbers and search; the AI replies are SIMULATED.
The 'books' below are small PDFs written for this test (true facts, my own wording). They are NOT real RPSC/NCERT books, so these
tests prove the machinery (indexing, page/chapter metadata, matching, priorities, honesty rules), not the content of any real book."""
import io
import json

import pymupdf
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.ai_services.models import AIJob
from apps.ai_services.providers import AIResult
from apps.core.storage import get_storage
from apps.question_papers.models import UploadedPaper
from apps.questions.models import AnswerReference, CorrectAnswer, Question, QuestionOption
from apps.references import fetch, indexing
from apps.references.lookup import library_answers, library_docs
from apps.references.models import ReferenceSource

from .conftest import answers_json
from .test_answer_key_flow import item, post

pytestmark = pytest.mark.django_db

BOOK_PAGES = [
    "Chapter 1: Geography of Rajasthan\n\nJaipur is the capital city of Rajasthan. It is known as the Pink City.\n\n"
    "The Thar Desert covers the western part of Rajasthan and is also called the Great Indian Desert.",
    "Mount Abu is the only hill station of Rajasthan. Guru Shikhar on the Aravalli range is the highest peak of Rajasthan.\n\n"
    "The Chambal river originates near Janapav hill in Madhya Pradesh and flows through Rajasthan.",
    "Chapter 2: History of Rajasthan\n\nMaharana Pratap fought the Battle of Haldighati in 1576 against the army of Akbar led by Man Singh.\n\n"
    "Prithviraj Chauhan was defeated by Muhammad Ghori in the Second Battle of Tarain in 1192.",
    "Chapter 3: Polity and Computers\n\nArticle 21 of the Constitution of India protects the right to life and personal liberty.\n\n"
    "Panchayati Raj was first inaugurated at Nagaur in Rajasthan on 2 October 1959.\n\n"
    "RAM is volatile memory because its contents are lost when the power is switched off.",
]


def make_pdf(pages):
    doc = pymupdf.open()
    for text in pages:
        pg = doc.new_page()
        pg.insert_textbox(pymupdf.Rect(50, 50, 550, 780), text, fontsize=11)
    data = doc.tobytes()
    doc.close()
    return data


def add_source(admin_user, title, pages, kind="admin_book"):
    data = make_pdf(pages)
    src = ReferenceSource.objects.create(title=title, kind=kind, original_filename="x.pdf", content_hash=indexing.content_hash(data), added_by=admin_user,
                                         storage_path=f"references/test/{title}.pdf")
    get_storage().upload(src.storage_path, data, "application/pdf")
    return indexing.index_source(src.pk)


def make_paper(student, mcqs):
    p = UploadedPaper.objects.create(uploaded_by=student, title="GK", original_filename="a.pdf", storage_location="x", file_format="pdf", file_size=1,
                                     content_hash="b" * 64, status="awaiting_verification")
    for n, (stem, opts) in enumerate(mcqs, 1):
        q = Question.objects.create(paper=p, question_number=n, text_en=stem)
        for label, t in zip("ABCD", opts):
            QuestionOption.objects.create(question=q, label=label, text_en=t)
    return p


MCQS = [   # (question, options, correct letter)
    ("Which is the highest peak of Rajasthan?", ["Sunset Point", "Guru Shikhar", "Dilwara", "Nakki Lake"], "B"),
    ("Which desert covers the western part of Rajasthan?", ["Thar Desert", "Gobi Desert", "Sahara Desert", "Kutch Desert"], "A"),
    ("The Battle of Haldighati was fought in which year?", ["1526", "1556", "1576", "1605"], "C"),
    ("Which Article of the Constitution of India protects the right to life and personal liberty?", ["Article 14", "Article 19", "Article 21", "Article 32"], "C"),
    ("Which memory loses its contents when the power is switched off?", ["ROM", "Hard disk", "RAM", "Flash drive"], "C"),
]


# ---------------------------------------------------------------- indexing + search (real code, real PDF)
def test_pdf_is_indexed_with_page_numbers_and_chapters(admin_user):
    src = add_source(admin_user, "Rajasthan GK Test Book", BOOK_PAGES)
    assert src.status == "ready" and src.page_count == 4 and src.chunk_count >= 4
    pages = {c.page_number for c in src.chunks.all()}
    assert pages == {1, 2, 3, 4}
    guru = src.chunks.get(text__contains="Guru Shikhar")
    assert guru.page_number == 2 and guru.chapter.startswith("Chapter 1")            # chapter carried over from page 1
    assert src.chunks.get(text__contains="Haldighati").chapter.startswith("Chapter 2")


@pytest.mark.parametrize("stem,opts,letter", MCQS)
def test_search_finds_the_right_page_for_each_subject_question(admin_user, student, stem, opts, letter):
    add_source(admin_user, "Rajasthan GK Test Book", BOOK_PAGES)
    q = make_paper(student, [(stem, opts)]).questions.get()
    docs = library_docs(q)
    assert docs, "nothing found in the library"
    answer_text = opts["ABCD".index(letter)]
    assert answer_text.lower() in docs[0]["full"].lower()                             # the BEST chunk really contains the correct option text
    assert docs[0]["meta"]["document_title"] == "Rajasthan GK Test Book" and docs[0]["meta"]["page_number"] in (1, 2, 3, 4)


def test_unrelated_question_finds_nothing_and_never_invents_a_source(admin_user, student):
    add_source(admin_user, "Rajasthan GK Test Book", BOOK_PAGES)
    q = make_paper(student, [("Who composed the symphony known as Ode to Joy?", ["Mozart", "Beethoven", "Bach", "Haydn"])]).questions.get()
    assert library_docs(q) == []


# ---------------------------------------------------------------- full answer job (AI replies simulated)
def test_job_answers_with_book_name_chapter_page_and_priority(admin_user, student, auth, fake_ai, django_capture_on_commit_callbacks):
    add_source(admin_user, "Rajasthan GK Test Book", BOOK_PAGES)
    paper = make_paper(student, [(s, o) for s, o, _ in MCQS])
    letters = {s: l for s, _, l in MCQS}

    def ai(prompt, search):
        data = json.loads(prompt.split("\n", 1)[1])
        return AIResult(answers_json([item(d["id"], letters[d["question_en"]]) for d in data]), [], "fake-1")
    fake_ai(ai)
    post(auth(student), paper, django_capture_on_commit_callbacks)
    job = AIJob.objects.get()
    assert job.status == "completed"
    for n, (_, _, letter) in enumerate(MCQS, 1):
        a = paper.questions.get(question_number=n).answer
        assert a.correct_option == letter and a.verification_status == CorrectAnswer.Status.SOURCE_SUPPORTED, (n, a.verification_status)
        ref = a.question.references.get()
        assert ref.document_title == "Rajasthan GK Test Book" and ref.page_number and ref.priority == 4 and ref.source_type == "library_book"
        assert ref.source_url == "" and ref.supporting_text                          # no fake URL; the supporting sentence is real page text
    q1 = paper.questions.get(question_number=1).answer.question.references.get()
    assert q1.page_number == 2 and q1.chapter.startswith("Chapter 1")


def test_ai_answer_that_contradicts_the_book_is_flagged_not_trusted(admin_user, student, auth, fake_ai, django_capture_on_commit_callbacks):
    add_source(admin_user, "Rajasthan GK Test Book", BOOK_PAGES)
    paper = make_paper(student, [MCQS[0][:2]])
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "A")]), [], "fake-1"))       # the AI picks Sunset Point; the book says Guru Shikhar
    post(auth(student), paper, django_capture_on_commit_callbacks)
    a = paper.questions.get().answer
    assert a.verification_status == CorrectAnswer.Status.CONFLICTING
    assert "B" in a.short_explanation and a.question.references.filter(document_title="Rajasthan GK Test Book").exists()


def test_without_any_reference_the_answer_stays_unverified(student, auth, fake_ai, django_capture_on_commit_callbacks):
    paper = make_paper(student, [MCQS[0][:2]])
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "B")]), [], "fake-1"))
    post(auth(student), paper, django_capture_on_commit_callbacks)
    a = paper.questions.get().answer
    assert a.verification_status == CorrectAnswer.Status.AI_SUGGESTED and not a.question.references.exists()


# ---------------------------------------------------------------- previous-year paper / official key (printed answers)
PYQ_PAGES = ["1. Which desert covers the western part of Rajasthan?\n(A) Gobi Desert\n(B) Thar Desert\n(C) Sahara Desert\n(D) Kutch Desert\nAns: B\n\n"
             "2. The Battle of Haldighati was fought in which year?\n(A) 1526\n(B) 1556\n(C) 1576\n(D) 1605\nAns: C"]


def test_known_question_is_answered_from_the_printed_key_even_if_options_are_shuffled_and_ai_disagrees(admin_user, student, auth, fake_ai, django_capture_on_commit_callbacks):
    src = add_source(admin_user, "RPSC Official Key Test", PYQ_PAGES, kind="official_answer_key")
    assert src.question_count == 2
    paper = make_paper(student, [("Which desert covers the western part of Rajasthan?", ["Thar Desert", "Gobi Desert", "Sahara Desert", "Kutch Desert"])])   # Thar is A here, B in the key
    fake_ai(lambda pr, s: AIResult(answers_json([item(1, "C")]), [], "fake-1"))                                                                          # AI is wrong
    post(auth(student), paper, django_capture_on_commit_callbacks)
    a = paper.questions.get().answer
    assert a.correct_option == "A" and a.verification_status == CorrectAnswer.Status.SOURCE_SUPPORTED and a.answer_source == "official_key"
    ref = a.question.references.get()
    assert ref.is_official and ref.priority == 1 and ref.source_type == "official_key" and ref.page_number == 1 and "Thar Desert" in ref.supporting_text
    assert "reference library prints option A" in a.short_explanation


def test_answers_work_even_when_no_ai_is_configured(admin_user, student, auth, monkeypatch, django_capture_on_commit_callbacks):
    from apps.ai_services import providers
    add_source(admin_user, "RPSC Official Key Test", PYQ_PAGES, kind="official_answer_key")
    paper = make_paper(student, [("The Battle of Haldighati was fought in which year?", ["1526", "1556", "1576", "1605"])])
    monkeypatch.setattr(providers, "get_provider", lambda: (_ for _ in ()).throw(providers.AIConfigurationError("no key")))
    post(auth(student), paper, django_capture_on_commit_callbacks)
    assert paper.questions.get().answer.correct_option == "C" and AIJob.objects.get().status == "completed"


def test_two_sources_that_disagree_are_both_shown(admin_user, student):
    add_source(admin_user, "Book One", PYQ_PAGES, kind="previous_year_paper")
    add_source(admin_user, "Book Two", [PYQ_PAGES[0].replace("Ans: B", "Ans: A")], kind="previous_year_paper")
    q = make_paper(student, [("Which desert covers the western part of Rajasthan?", ["Gobi Desert", "Thar Desert", "Sahara Desert", "Kutch Desert"])]).questions.get()
    m = library_answers(q)
    assert m["answer"] is None and set(m["conflict"]) == {"A", "B"}


def test_question_without_a_printed_answer_is_not_matched(admin_user, student):
    add_source(admin_user, "Questions only", [PYQ_PAGES[0].replace("Ans: B", "")], kind="previous_year_paper")
    q = make_paper(student, [("Which desert covers the western part of Rajasthan?", ["Gobi Desert", "Thar Desert", "Sahara Desert", "Kutch Desert"])]).questions.get()
    assert library_answers(q) is None


# ---------------------------------------------------------------- admin API
def upload(c, name, data, **extra):
    return c.post("/api/v1/admin/references/", {"title": name, "kind": "admin_book", "file": SimpleUploadedFile("b.pdf", data, "application/pdf"), **extra}, format="multipart")


def test_admin_can_add_list_search_toggle_and_delete_a_reference(auth, admin_user, student):
    c, pdf = auth(admin_user), make_pdf(BOOK_PAGES)
    r = upload(c, "My Book", pdf)
    assert r.status_code == 201 and r.json()["status"] == "ready" and r.json()["page_count"] == 4 and r.json()["priority"] == 4
    assert upload(c, "My Book again", pdf).status_code == 409                          # same file twice
    listing = c.get("/api/v1/admin/references/").json()
    assert len(listing["results"]) == 1 and listing["priorities"][0]["priority"] == 1
    hit = c.get("/api/v1/admin/references/search/", {"q": "highest peak of Rajasthan Guru Shikhar"}).json()["results"]
    assert hit and hit[0]["book"] == "My Book" and hit[0]["page"] == 2
    pk = r.json()["id"]
    assert c.patch(f"/api/v1/admin/references/{pk}/", {"is_active": False}, format="json").json()["is_active"] is False
    assert c.get("/api/v1/admin/references/search/", {"q": "highest peak of Rajasthan Guru Shikhar"}).json()["results"] == []      # inactive = not searched
    assert c.delete(f"/api/v1/admin/references/{pk}/").status_code == 204 and ReferenceSource.objects.count() == 0


def test_students_and_anonymous_cannot_touch_the_library(client, auth, student, moderator):
    assert client.get("/api/v1/admin/references/").status_code == 401
    assert auth(student).get("/api/v1/admin/references/").status_code == 403
    assert auth(student).post("/api/v1/admin/references/", {}, format="multipart").status_code == 403
    assert auth(moderator).get("/api/v1/admin/references/").status_code == 403


def test_bad_uploads_get_clear_messages(auth, admin_user):
    c = auth(admin_user)
    assert upload(c, "x", b"not a pdf at all").status_code == 400
    assert c.post("/api/v1/admin/references/", {"title": "x", "kind": "admin_book"}, format="multipart").status_code == 400
    assert c.post("/api/v1/admin/references/", {"title": "x", "kind": "nonsense", "url": "https://example.org/a"}, format="multipart").status_code == 400


def test_unreadable_document_is_reported_as_failed_with_a_reason(auth, admin_user):
    blank = pymupdf.open(); blank.new_page(); data = blank.tobytes()
    r = upload(auth(admin_user), "Blank", data)
    assert r.status_code == 201 and r.json()["status"] == "failed" and r.json()["error"]


def test_public_link_to_a_private_network_address_is_refused(monkeypatch):
    import socket
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("10.0.0.5", 80))])
    with pytest.raises(fetch.FetchError):
        fetch.fetch_public("http://internal.example/book.pdf")


def test_link_source_is_downloaded_and_indexed(admin_user, monkeypatch):
    html = b"<html><body><h1>Chapter 1: Rajasthan</h1><p>Jaipur is the capital city of Rajasthan and is known as the Pink City.</p></body></html>"
    monkeypatch.setattr(indexing, "fetch_public", lambda url: (html, "text/html"))
    src = ReferenceSource.objects.create(title="Govt page", kind="official_govt", url="https://rajasthan.gov.in/about", added_by=admin_user)
    src = indexing.index_source(src.pk)
    assert src.status == "ready" and "Pink City" in src.chunks.get().text and src.priority == 2 and src.is_official


# ---------------------------------------------------------------- the two starter books / Scribd / completeness
def test_scribd_links_are_never_downloaded_and_wait_for_an_uploaded_pdf(admin_user, monkeypatch):
    called = []
    monkeypatch.setattr(fetch.requests, "get", lambda *a, **k: called.append(a))             # would be the network
    src = ReferenceSource.objects.create(title="S", kind="admin_book", url="https://www.scribd.com/document/1/x", added_by=admin_user)
    src = indexing.index_source(src.pk)
    assert called == [] and src.status == "awaiting_file" and "Upload PDF" in src.error and src.chunk_count == 0


def test_starter_books_are_seeded_once_and_are_not_used_until_a_pdf_is_indexed(admin_user, student, auth):
    from django.core.management import call_command
    call_command("seed_reference_books"); call_command("seed_reference_books")
    books = ReferenceSource.objects.order_by("title")
    assert [b.title for b in books] == ["Nath Raj History New", "Rajasthan Geography – Nath Publication"]
    assert {b.subject for b in books} == {"Rajasthan Geography", "Rajasthan History"} and all(b.status == "awaiting_file" and not b.is_active for b in books)
    q = make_paper(student, [MCQS[0][:2]]).questions.get()
    assert library_docs(q) == []                                                              # saving a link is NOT indexing
    hist = books.get(title="Nath Raj History New")
    r = auth(admin_user).post(f"/api/v1/admin/references/{hist.pk}/file/", {"file": SimpleUploadedFile("h.pdf", make_pdf(BOOK_PAGES), "application/pdf")}, format="multipart")
    assert r.status_code == 200 and r.json()["status"] == "ready" and r.json()["pages_done"] == 4 and r.json()["page_count"] == 4
    assert ReferenceSource.objects.get(pk=hist.pk).is_active and library_docs(q)              # only now is it searched


def test_book_with_mostly_unreadable_pages_is_not_marked_ready(admin_user, student, settings):
    settings.REFERENCE_OCR_MAX_PAGES = 0                                                      # scans are skipped (as on a tiny free server)
    doc = pymupdf.open(); doc.new_page().insert_textbox(pymupdf.Rect(50, 50, 550, 780), BOOK_PAGES[1] * 2, fontsize=11)
    for _ in range(9):
        doc.new_page()
    data = doc.tobytes()
    src = ReferenceSource.objects.create(title="Mostly blank", kind="admin_book", storage_path="references/test/blank.pdf", added_by=admin_user)
    get_storage().upload(src.storage_path, data, "application/pdf")
    src = indexing.index_source(src.pk)
    assert src.status == "partial" and src.pages_done == 1 and src.page_count == 10 and "NOT used" in src.error
    assert library_docs(make_paper(student, [MCQS[0][:2]]).questions.get()) == []


def test_legacy_title_is_renamed_and_existing_books_are_not_overwritten():
    from django.core.management import call_command
    ReferenceSource.objects.create(title="Nath Rajasthan History New", kind="admin_book", status="ready", is_active=True, chunk_count=5)
    call_command("seed_reference_books")
    hist = ReferenceSource.objects.get(title="Nath Raj History New")
    assert hist.status == "ready" and hist.is_active and hist.chunk_count == 5                   # kept exactly as it was
    assert not ReferenceSource.objects.filter(title="Nath Rajasthan History New").exists() and ReferenceSource.objects.count() == 2


def test_a_switched_off_book_stays_off_after_re_indexing(admin_user):
    src = add_source(admin_user, "Book", BOOK_PAGES)
    assert src.is_active                                                                          # activated by its first full indexing
    ReferenceSource.objects.filter(pk=src.pk).update(is_active=False)
    assert not indexing.index_source(src.pk).is_active
