import io

import pymupdf
import pytest
from PIL import Image
from rest_framework.exceptions import ValidationError

from apps.question_papers import validators as v

from . import factories as f


def png(w=400, h=400):
    b = io.BytesIO(); Image.new("RGB", (w, h), "white").save(b, "PNG"); return b.getvalue()


def test_valid_pdf_and_images():
    assert v.validate_one("a.pdf", f.make_pdf(f.EN_QUESTIONS)) == "pdf"
    assert v.validate_one("a.PNG", png()) == "png"
    assert v.validate_one("a.jpeg", f.make_image(f.EN_QUESTIONS, "jpg")) == "jpg"


@pytest.mark.parametrize("name,data,msg", [
    ("a.exe", b"MZ....", "only PDF"),
    ("a.pdf", b"", "empty"),
    ("a.pdf", b"not a pdf at all", "does not match"),
    ("a.png", b"%PDF-1.4 fake", "does not match"),
    ("a.pdf", b"%PDF-1.4\n garbage", "not a readable PDF"),
    ("a.png", b"\x89PNG\r\n\x1a\nbroken", "not a valid image"),
    ("noext", b"%PDF-", "only PDF"),
])
def test_rejects_bad_files(name, data, msg):
    with pytest.raises(ValidationError) as e:
        v.validate_one(name, data)
    assert msg in str(e.value.detail)


def test_rejects_oversize(settings):
    settings.MAX_UPLOAD_BYTES = 100
    with pytest.raises(ValidationError, match="limit"):
        v.validate_one("a.png", png())


def test_rejects_tiny_image():
    with pytest.raises(ValidationError, match="too small"):
        v.validate_one("a.png", png(50, 50))


def test_rejects_active_content_pdf():
    doc = pymupdf.open(); page = doc.new_page(); page.insert_text((50, 50), "hi")
    data = doc.tobytes().replace(b"endobj", b"endobj\n<< /S /JavaScript /JS (app.alert(1)) >>\nendobj", 1)
    with pytest.raises(ValidationError, match="active content"):
        v.validate_one("a.pdf", data)


def test_rejects_encrypted_pdf():
    doc = pymupdf.open(); doc.new_page().insert_text((50, 50), "secret")
    data = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y")
    with pytest.raises(ValidationError, match="password"):
        v.validate_one("a.pdf", data)


def test_rejects_too_many_pages(settings):
    settings.MAX_PDF_PAGES = 2
    doc = pymupdf.open()
    for _ in range(3): doc.new_page()
    with pytest.raises(ValidationError, match="pages"):
        v.validate_one("a.pdf", doc.tobytes())


def test_set_rules(settings):
    pdf = f.make_pdf(f.EN_QUESTIONS)
    with pytest.raises(ValidationError, match="at least one"):
        v.validate_upload_set([])
    with pytest.raises(ValidationError, match="not a mix"):
        v.validate_upload_set([("a.pdf", pdf), ("b.png", png())])
    with pytest.raises(ValidationError, match="not a mix"):
        v.validate_upload_set([("a.pdf", pdf), ("b.pdf", pdf)])
    assert v.validate_upload_set([("a.png", png()), ("b.jpg", f.make_image(f.EN_QUESTIONS, "jpg"))]) == ["png", "jpg"]
    settings.MAX_FILES_PER_PAPER = 1
    with pytest.raises(ValidationError, match="At most"):
        v.validate_upload_set([("a.png", png()), ("b.png", png())])


def test_safe_filename_blocks_traversal():
    assert v.safe_filename("../../etc/passwd") == "passwd"
    assert "/" not in v.safe_filename("a/b\\c d.pdf")
