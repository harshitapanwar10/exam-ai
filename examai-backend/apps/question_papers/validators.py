"""Upload validation: extension + magic bytes + size + deep content checks. The client-declared
Content-Type is never trusted."""
import io
import re

from django.conf import settings
from rest_framework.exceptions import ValidationError

PDF_MAGIC = b"%PDF-"
JPEG_MAGIC = b"\xff\xd8\xff"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
ALLOWED_EXT = {"pdf": "application/pdf", "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png"}
MAX_PIXELS = 100_000_000
# PDFs able to run code or open external programs are rejected outright
DANGEROUS_PDF_TOKENS = (b"/JavaScript", b"/JS ", b"/Launch", b"/EmbeddedFile", b"/RichMedia")


def safe_filename(name: str) -> str:
    name = (name or "paper").replace("\\", "/").split("/")[-1]
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._") or "paper"
    return name[:100]


def sniff(data: bytes) -> str | None:
    if data.startswith(PDF_MAGIC): return "pdf"
    if data.startswith(JPEG_MAGIC): return "jpg"
    if data.startswith(PNG_MAGIC): return "png"
    return None


def validate_one(upload_name: str, data: bytes) -> str:
    """Return the canonical format ('pdf'|'jpg'|'png') or raise ValidationError."""
    ext = upload_name.rsplit(".", 1)[-1].lower() if "." in upload_name else ""
    if ext not in ALLOWED_EXT:
        raise ValidationError(f"'{upload_name}': only PDF, JPG, JPEG and PNG files are accepted.")
    if not data:
        raise ValidationError(f"'{upload_name}' is empty.")
    if len(data) > settings.MAX_UPLOAD_BYTES:
        raise ValidationError(f"'{upload_name}' exceeds the {settings.MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit.")
    kind = sniff(data)
    expected = "jpg" if ext in ("jpg", "jpeg") else ext
    if kind != expected:
        raise ValidationError(f"'{upload_name}': file content does not match its extension.")
    if kind == "pdf":
        _check_pdf(upload_name, data)
    else:
        _check_image(upload_name, data)
    return kind


def _check_pdf(name, data):
    if any(tok in data for tok in DANGEROUS_PDF_TOKENS):
        raise ValidationError(f"'{name}' contains active content (scripts/attachments) and was rejected.")
    import pymupdf
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception:
        raise ValidationError(f"'{name}' is not a readable PDF.")
    try:
        if doc.needs_pass or doc.is_encrypted:
            raise ValidationError(f"'{name}' is password protected.")
        if doc.page_count < 1:
            raise ValidationError(f"'{name}' has no pages.")
        if doc.page_count > settings.MAX_PDF_PAGES:
            raise ValidationError(f"'{name}' has {doc.page_count} pages; the limit is {settings.MAX_PDF_PAGES}.")
    finally:
        doc.close()


def _check_image(name, data):
    from PIL import Image
    try:
        img = Image.open(io.BytesIO(data))
        img.verify()
        img = Image.open(io.BytesIO(data))
        w, h = img.size
    except Exception:
        raise ValidationError(f"'{name}' is not a valid image.")
    if w * h > MAX_PIXELS:
        raise ValidationError(f"'{name}' is too large in pixels.")
    if w < 200 or h < 200:
        raise ValidationError(f"'{name}' is too small to read (minimum 200x200 pixels).")


def validate_upload_set(files: list[tuple[str, bytes]]) -> list[str]:
    """files = [(filename, bytes)]. Returns formats in the same order."""
    if not files:
        raise ValidationError("Upload at least one file.")
    if len(files) > settings.MAX_FILES_PER_PAPER:
        raise ValidationError(f"At most {settings.MAX_FILES_PER_PAPER} files per paper.")
    kinds = [validate_one(n, d) for n, d in files]
    if "pdf" in kinds and len(files) > 1:
        raise ValidationError("Upload either a single PDF or several images, not a mix.")
    return kinds
