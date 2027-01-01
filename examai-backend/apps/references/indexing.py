"""Turn an uploaded PDF / public link into searchable chunks (with page numbers) and, for previous-year papers and answer keys,
into searchable questions with their printed answers. Free: PyMuPDF text layer, Kruti Dev conversion and Tesseract OCR that
EXAMAI already uses. Nothing is sent to any AI."""
import hashlib
import io
import logging
import re

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.ai_services.search import norm
from apps.core.storage import get_storage
from apps.question_papers import krutidev
from apps.question_papers.extraction import _krutidev_page_text, ocr_image, ocr_languages, text_layer_is_reliable
from apps.questions.parsing import parse_pages

from .fetch import FetchError, fetch_public
from .models import ReferenceChunk, ReferenceQuestion, ReferenceSource
from .text import chunk_page

log = logging.getLogger(__name__)


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def pdf_pages(data: bytes, warnings: list):
    """Yield (page_number, text) for every page: text layer, Kruti Dev converted, or OCR for scanned pages (limited count)."""
    import pymupdf
    from PIL import Image
    doc = pymupdf.open(stream=data, filetype="pdf")
    pdf_pages.total = doc.page_count
    ocr_used, langs = 0, None
    try:
        for i in range(doc.page_count):
            page = doc[i]
            text = page.get_text("text") or ""
            kd = _krutidev_page_text(page, "auto", text)
            if kd is not None and krutidev.devanagari_quality(kd) >= 0.85:
                text = kd
            elif kd is not None:
                text = ""
            if text and len(text.strip()) >= settings.PDF_TEXT_MIN_CHARS and (kd is not None or text_layer_is_reliable(text)):
                yield i + 1, text
                continue
            if ocr_used >= settings.REFERENCE_OCR_MAX_PAGES:
                if not any("scanned pages were skipped" in w for w in warnings):
                    warnings.append(f"Scanned pages were skipped after {settings.REFERENCE_OCR_MAX_PAGES} OCR pages (free server limit). "
                                    "Upload a text PDF, or split the book into smaller parts.")
                continue
            if langs is None:
                langs = ocr_languages(warnings)
            pix = page.get_pixmap(dpi=settings.OCR_DPI)
            t, _ = ocr_image(Image.open(io.BytesIO(pix.tobytes("png"))), langs)
            ocr_used += 1
            yield i + 1, t
    finally:
        doc.close()


def html_text(data: bytes) -> str:
    s = data.decode("utf-8", errors="replace")
    s = re.sub(r"(?is)<(script|style|noscript|svg|nav|footer|header)\b.*?</\1>", " ", s)
    s = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</h\d>", "\n\n", s)
    import html as _h
    return _h.unescape(re.sub(r"<[^>]+>", " ", s))


def load_source_bytes(src: ReferenceSource):
    if src.storage_path:
        return get_storage().download(src.storage_path), ""
    return fetch_public(src.url)


def pages_of(data: bytes, ctype: str, warnings: list):
    if data.startswith(b"%PDF"):
        yield from pdf_pages(data, warnings)
    elif ctype.startswith("text/html") or data.lstrip()[:15].lower().startswith((b"<!doctype", b"<html")):
        yield 1, html_text(data)
    else:
        yield 1, data.decode("utf-8", errors="replace")


@transaction.atomic
def _replace_content(src, chunks, questions):
    src.chunks.all().delete(); src.questions.all().delete()
    ReferenceChunk.objects.bulk_create(chunks, batch_size=300)
    ReferenceQuestion.objects.bulk_create(questions, batch_size=300)


def index_source(source_id) -> ReferenceSource:
    """Never raises: any problem is written to the source (status 'failed' + a plain-English reason)."""
    src = ReferenceSource.objects.get(pk=source_id)
    src.status, src.error, src.warnings, src.pages_done = ReferenceSource.Status.INDEXING, "", [], 0
    src.save(update_fields=["status", "error", "warnings", "pages_done", "updated_at"])
    warnings: list = []
    first_time = src.indexed_at is None
    try:
        data, ctype = load_source_bytes(src)
        pages, pdf_pages.total = [], 1
        for n, (pno, text) in enumerate(pages_of(data, ctype, warnings), 1):
            pages.append((pno, text))
            if n % 10 == 0:                                        # progress shown in the admin panel
                ReferenceSource.objects.filter(pk=src.pk).update(pages_done=n, page_count=pdf_pages.total)
        total = pdf_pages.total
        chunks, chapter, order = [], "", 0
        for pno, text in pages:
            got, chapter = chunk_page(text, chapter)
            for ch, t in got:
                chunks.append(ReferenceChunk(source=src, page_number=pno, chapter=ch, order=order, text=t, search_text=norm(t)))
                order += 1
        if not chunks:
            raise ValueError("No readable text was found in this document (it may be a scan that could not be read, or an empty file).")
        questions = []
        if src.kind in (ReferenceSource.Kind.PYQ, ReferenceSource.Kind.OFFICIAL_KEY):
            questions = extract_questions(src, pages)
            if not questions:
                warnings.append("No questions with options were found in this document, so it can only be used as text. "
                                "For answer matching, upload a paper that prints the questions with their options and answers.")
        _replace_content(src, chunks, questions)
        readable = len([1 for _, t in pages if (t or "").strip()])
        src.page_count, src.pages_done, src.chunk_count, src.question_count = total, readable, len(chunks), len(questions)
        src.indexed_at = timezone.now()
        if readable >= 0.9 * total:                                 # ACTIVE only when (almost) the whole document was really read
            src.status = ReferenceSource.Status.READY
            if first_time:
                src.is_active = True                              # a book becomes ACTIVE only after its content was really indexed
        else:
            src.status = ReferenceSource.Status.PARTIAL
            src.error = (f"Only {readable} of {total} pages could be read, so this book is NOT used for answers yet. "
                         "Upload a text PDF, or split a scanned book into smaller PDFs.")
    except FetchError as e:
        blocked = "cannot and will not" in str(e)
        src.status, src.error = (ReferenceSource.Status.AWAITING_FILE if blocked else ReferenceSource.Status.FAILED), str(e)
    except Exception as e:                                      # noqa: BLE001 - reported to the administrator, never crashes the server
        log.exception("indexing reference %s failed", source_id)
        src.status, src.error = ReferenceSource.Status.FAILED, (str(e) if isinstance(e, ValueError) else f"Could not read this document ({e.__class__.__name__}).")[:500]
    src.warnings = warnings[:10]
    src.save()
    return src


def extract_questions(src, pages):
    """Questions printed in a previous-year paper / answer-key document, with the answer the document itself prints (never guessed)."""
    out = []
    result = parse_pages([(p, t, None) for p, t in pages])
    for q in result.questions:
        if q.is_duplicate or len(q.options) < 2:
            continue
        stem = f"{q.text_en} {q.text_hi}"
        out.append(ReferenceQuestion(
            source=src, page_number=q.page, number=q.number, text_en=q.text_en, text_hi=q.text_hi, answer=q.answer or "",
            options={o.label: {"en": o.text_en, "hi": o.text_hi} for o in q.options},
            search_text=norm(stem + " " + " ".join(f"{o.text_en} {o.text_hi}" for o in q.options))))
    return out
