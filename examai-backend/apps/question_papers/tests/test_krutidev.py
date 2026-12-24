"""Kruti Dev 010 <-> Unicode, detection, and the whole upload pipeline on a Kruti Dev encoded PDF.

NOTE: these strings are the way the Kruti Dev 010 keyboard types the words; there is no Kruti Dev font in the test
environment, so the *visual* result in a real PDF is not tested - only the text mapping and the pipeline around it.
"""
import pymupdf
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.question_papers import extraction, krutidev as kd

from . import factories as f
from .test_pipeline import upload

WORDS = {"Hkkjr": "भारत", "jktLFkku": "राजस्थान", "iz'u": "प्रश्न", "fnYyh": "दिल्ली", "ljdkj": "सरकार", "dk;kZy;": "कार्यालय",
         "fo|ky;": "विद्यालय", "dkSu": "कौन", "gSa": "हैं", "esa": "में", "foKku": "विज्ञान", "bfrgkl": "इतिहास", "Hkwxksy": "भूगोल",
         "ukxfjd": "नागरिक", "laLd`fr": "संस्कृति", "lw;Z": "सूर्य", "/keZ": "धर्म", "lEiw.kZ": "सम्पूर्ण", "izkFkZuk": "प्रार्थना",
         "fLFkr": "स्थित", "lIrkg": "सप्ताह", "fe=": "मित्र", "mÙkj": "उत्तर", "Jh": "श्री", "'kS{kf.kd": "शैक्षणिक", "fØ;k": "क्रिया",
         "ijh{kk": "परीक्षा", "izR;sd": "प्रत्येक"}


@pytest.mark.parametrize("legacy,expected", WORDS.items())
def test_krutidev_to_unicode_words(legacy, expected):
    assert kd.krutidev_to_unicode(legacy) == expected


@pytest.mark.parametrize("legacy,expected", WORDS.items())
def test_unicode_to_krutidev_round_trips(legacy, expected):
    back = kd.unicode_to_krutidev(expected)
    assert kd.krutidev_to_unicode(back) == expected          # the reverse converter is consistent with the forward one


def test_english_option_labels_digits_and_full_stops_survive():
    out = kd.krutidev_to_unicode("1. jktLFkku dh jkt/kkuh D;k gS\\ A- t;iqj B- tks/kiqj (C) dksVk")
    assert out.startswith("1. राजस्थान की राजधानी क्या है") and "A- जयपुर" in out and "B- जोधपुर" in out and "(C) कोटा" in out
    assert "5.ण्" not in kd.krutidev_to_unicode("5. vkt")


def test_detection_by_font_name_and_by_text():
    assert kd.is_krutidev_font("KrutiDev010") and kd.is_krutidev_font("Kruti Dev 010") and not kd.is_krutidev_font("Mangal")
    assert kd.looks_like_krutidev("Hkkjr dh jkt/kkuh D;k gS vkSj ds esa") and not kd.looks_like_krutidev("Capital of India is New Delhi")
    assert not kd.looks_like_krutidev("भारत की राजधानी")


def test_quality_check_flags_impossible_sequences():
    assert kd.devanagari_quality("भारत की राजधानी क्या है") == 1.0
    assert kd.devanagari_quality("ा्ीभारत ाीुाा") < 0.85


class FakePage:
    def __init__(self, spans): self.spans = spans
    def get_text(self, kind="text"):
        return {"blocks": [{"type": 0, "lines": [{"spans": [{"font": fnt, "text": t} for fnt, t in line]} for line in self.spans]}]}


def test_only_kruti_dev_spans_are_converted_english_stays():
    page = FakePage([[("KrutiDev010", "jktLFkku"), ("Times", " (Rajasthan)")]])
    assert extraction._krutidev_page_text(page, "auto", "") == "राजस्थान (Rajasthan)"
    assert extraction._krutidev_page_text(page, "unicode", "") is None              # user says: normal Unicode text, do not convert


def kruti_pdf():
    lines = ["1. jktLFkku dh jkt/kkuh D;k gS\\", "(A) t;iqj", "(B) tks/kiqj", "(C) mnS;iqj", "(D) dksVk",
             "2. Hkkjr dk jk'Vzh; if{k;ksa esa dkSu lk gS\\", "(A) eksj", "(B) dkSvk", "(C) rksrk", "(D) dcwrj"]
    doc = pymupdf.open(); page = doc.new_page(); y = 72
    for ln in lines:
        page.insert_text((60, y), ln, fontsize=12); y += 20
    return doc.tobytes()


def test_kruti_dev_pdf_is_detected_converted_and_saved_as_unicode_hindi(student, django_capture_on_commit_callbacks):
    p = upload(student, "kruti.pdf", kruti_pdf(), django_capture_on_commit_callbacks)
    assert p.status == "awaiting_verification", p.error_message
    assert p.extraction_method == "text"                                            # no OCR needed
    assert any("Kruti Dev 010" in str(w) for w in p.warnings)
    q = list(p.questions.order_by("question_number"))
    assert len(q) == 2 and "राजस्थान की राजधानी क्या है" in q[0].text_hi
    assert [o.text_hi for o in q[0].options.order_by("label")][:2] == ["जयपुर", "जोधपुर"]
    assert q[0].options.order_by("label")[0].text_hi == "जयपुर"
    page = p.extracted_pages[0]
    assert page["encoding"] == "krutidev" and "jktLFkku" in page["original_text"]    # the original encoded text is preserved


def test_forced_unicode_mode_leaves_the_text_alone(student, django_capture_on_commit_callbacks):
    p = upload(student, "kruti.pdf", kruti_pdf(), django_capture_on_commit_callbacks, text_encoding="unicode")
    assert not any("Kruti Dev 010" in str(w) for w in p.warnings)
    assert all(pg.get("encoding", "") == "" for pg in p.extracted_pages)
