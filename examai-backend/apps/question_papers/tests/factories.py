"""Builds REAL documents (PDF with text layer, scanned image-only PDF, JPG/PNG) for tests - English and Hindi."""
import io

import pymupdf
from PIL import Image

FREE_SERIF = "/usr/share/fonts/truetype/freefont/FreeSerif.ttf"
CSS = f"@font-face{{font-family:FS;src:url({FREE_SERIF})}} body{{font-family:FS;font-size:18pt}}"

EN_QUESTIONS = [
    ("Which city is the capital of Rajasthan?", ["Jaipur", "Jodhpur", "Udaipur", "Kota"]),
    ("Which river flows through Kota?", ["Chambal", "Luni", "Banas", "Sabarmati"]),
    ("Who wrote the Indian Constitution drafting report?", ["Ambedkar", "Nehru", "Patel", "Gandhi"]),
]
HI_QUESTIONS = [
    ("राजस्थान की राजधानी क्या है?", ["जयपुर", "जोधपुर", "उदयपुर", "कोटा"]),
    ("भारत का राष्ट्रीय पक्षी कौन सा है?", ["मोर", "कौआ", "तोता", "कबूतर"]),
    ("राजस्थान का सबसे बड़ा जिला कौन सा है?", ["जैसलमेर", "बीकानेर", "जयपुर", "बाड़मेर"]),
]


def _html(questions):
    out = []
    for i, (q, opts) in enumerate(questions, 1):
        out.append(f"<p>{i}. {q}</p>")
        out += [f"<p>({l}) {o}</p>" for l, o in zip("ABCD", opts)]
    return "<div>" + "".join(out) + "</div>"


def make_pdf(questions, *, pages=1) -> bytes:
    """Text-layer PDF (shaped Devanagari via HarfBuzz when needed). Questions are split across pages."""
    doc = pymupdf.open()
    chunk = max(1, -(-len(questions) // pages))
    for p in range(pages):
        part = questions[p * chunk:(p + 1) * chunk]
        if not part:
            break
        page = doc.new_page()
        number_offset = p * chunk
        html = _html(part)
        if number_offset:      # keep question numbering continuous across pages
            import re
            html = re.sub(r"<p>(\d+)\. ", lambda m: f"<p>{int(m.group(1)) + number_offset}. ", html)
        page.insert_htmlbox(pymupdf.Rect(40, 40, 555, 800), html, css=CSS)
    data = doc.tobytes()
    doc.close()
    return data


def render_png(questions, dpi=200) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_htmlbox(pymupdf.Rect(40, 40, 555, 800), _html(questions), css=CSS)
    data = page.get_pixmap(dpi=dpi).tobytes("png")
    doc.close()
    return data


def make_image(questions, fmt="png") -> bytes:
    img = Image.open(io.BytesIO(render_png(questions))).convert("RGB")
    buf = io.BytesIO()
    img.save(buf, "JPEG" if fmt in ("jpg", "jpeg") else "PNG")
    return buf.getvalue()


def make_scanned_pdf(questions) -> bytes:
    """A PDF with NO text layer (only an embedded picture) so the OCR path must be used."""
    png = render_png(questions)
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_image(page.rect, stream=png)
    data = doc.tobytes()
    doc.close()
    return data
