"""Document text extraction: PDF text layer first, OCR (Hindi + English) for scanned pages/images.

Memory-safe for large files: a PDF is processed page by page and each rendered page is released
before the next one. Pages containing figures/tables are also stored as images so a client can
show the original page next to the extracted question.
"""
import io
import logging
import re
from dataclasses import asdict, dataclass

from django.conf import settings

from apps.core.exceptions import DomainError
from apps.questions.parsing import FIGURE_WORDS

log = logging.getLogger(__name__)


class ProcessingError(DomainError):
    """A problem with the document itself; the message is safe to show to the uploader."""
    default_code = "processing_error"


@dataclass
class PageData:
    page: int
    text: str
    method: str                      # "text" | "ocr"
    confidence: float | None = None  # 0..1, OCR pages only
    image_path: str = ""

    def as_dict(self):
        return asdict(self)


# Characters that show up when a PDF's font has no usable Unicode mapping (common with legacy Hindi fonts):
# private-use area, replacement char, and symbol blocks that never occur in an exam paper.
_GARBLE = re.compile("[\ue000-\uf8ff\ufffd\u2a00-\u2bff\u2e00-\u2e7f\u2400-\u24ff\u25a0-\u25ff\u2600-\u27bf]")


def text_layer_is_reliable(text: str) -> bool:
    """False when the PDF text layer is mostly unmapped glyphs (then OCR is far more accurate)."""
    visible = [c for c in text if not c.isspace()]
    if not visible:
        return False
    bad = len(_GARBLE.findall(text))
    return bad / len(visible) <= 0.01


def ocr_languages(warnings: list | None = None) -> str:
    """Configured languages restricted to the ones actually installed in Tesseract."""
    import pytesseract
    wanted = settings.OCR_LANGUAGES.split("+")
    try:
        have = set(pytesseract.get_languages(config=""))
    except pytesseract.TesseractNotFoundError:
        raise ProcessingError("The OCR engine (Tesseract) is not installed on the server.", "ocr_unavailable")
    usable = [l for l in wanted if l in have]
    missing = [l for l in wanted if l not in have]
    if missing and warnings is not None:
        warnings.append(f"OCR language data missing for: {', '.join(missing)}. Text in those scripts may not be read.")
    if not usable:
        raise ProcessingError("No OCR language data is installed for the configured languages.", "ocr_unavailable")
    return "+".join(usable)


def ocr_image(image, langs: str) -> tuple[str, float | None]:
    """Run Tesseract; rebuild lines in reading order and return (text, mean word confidence 0..1)."""
    import pytesseract
    from PIL import ImageOps
    image = ImageOps.exif_transpose(image).convert("L")
    image = ImageOps.autocontrast(image)
    if max(image.size) < 1400:                       # tiny phone screenshots read much better upscaled
        image = image.resize((image.width * 2, image.height * 2))
    try:
        data = pytesseract.image_to_data(image, lang=langs, output_type=pytesseract.Output.DICT, timeout=180)
    except pytesseract.TesseractNotFoundError:
        raise ProcessingError("The OCR engine (Tesseract) is not installed on the server.", "ocr_unavailable")
    except RuntimeError:
        raise ProcessingError("OCR timed out on a page; try a smaller or clearer file.", "ocr_timeout")
    lines, confs = {}, []
    for i, word in enumerate(data["text"]):
        if not word.strip():
            continue
        lines.setdefault((data["block_num"][i], data["par_num"][i], data["line_num"][i]), []).append(word)
        try:
            c = float(data["conf"][i])
            if c >= 0:
                confs.append(c)
        except (TypeError, ValueError):
            pass
    text = "\n".join(" ".join(ws) for _, ws in sorted(lines.items()))
    return text, (sum(confs) / len(confs) / 100.0 if confs else None)


def _png_bytes(pil_image, max_side=1600) -> bytes:
    img = pil_image.convert("RGB")
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def extract_document(paper, storage, on_progress, warnings: list) -> list[PageData]:
    """Return page texts for the whole paper (all files, in order). on_progress(done, total)."""
    import pymupdf
    from PIL import Image
    files = list(paper.files.all())
    pages: list[PageData] = []
    langs = None
    total = max(1, paper.page_count or len(files))
    page_no = 0

    def need_ocr():
        nonlocal langs
        if langs is None:
            langs = ocr_languages(warnings)
        return langs

    for f in files:
        data = storage.download(f.storage_path)
        if f.file_format == "pdf":
            doc = pymupdf.open(stream=data, filetype="pdf")
            total = doc.page_count
            try:
                for index in range(doc.page_count):
                    page = doc[index]
                    page_no += 1
                    text = page.get_text("text") or ""
                    has_images = bool(page.get_images())
                    if len(text.strip()) >= settings.PDF_TEXT_MIN_CHARS and text_layer_is_reliable(text):
                        pd = PageData(page_no, text, "text")
                    else:                                   # scanned page -> render + OCR
                        pix = page.get_pixmap(dpi=settings.OCR_DPI)
                        img = Image.open(io.BytesIO(pix.tobytes("png")))
                        text, conf = ocr_image(img, need_ocr())
                        pd = PageData(page_no, text, "ocr", conf)
                    if has_images or FIGURE_WORDS.search(pd.text):
                        pix = page.get_pixmap(dpi=100)
                        path = f"{f.storage_path.rsplit('/', 1)[0]}/pages/p{page_no}.png"
                        storage.upload(path, _png_bytes(Image.open(io.BytesIO(pix.tobytes("png")))), "image/png")
                        pd.image_path = path
                    pages.append(pd)
                    on_progress(page_no, total)
            finally:
                doc.close()
        else:                                               # a photographed/scanned page
            page_no += 1
            img = Image.open(io.BytesIO(data))
            text, conf = ocr_image(img, need_ocr())
            pd = PageData(page_no, text, "ocr", conf)
            if FIGURE_WORDS.search(text):
                path = f"{f.storage_path.rsplit('/', 1)[0]}/pages/p{page_no}.png"
                storage.upload(path, _png_bytes(img), "image/png")
                pd.image_path = path
            pages.append(pd)
            on_progress(page_no, total)
    return pages
