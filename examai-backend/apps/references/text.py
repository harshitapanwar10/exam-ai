"""Chunking and matching helpers for the reference library (pure functions, unit tested)."""
import math
import re

from apps.ai_services.search import _EN_STOP, _HI_STOP, is_devanagari, norm

CHUNK_CHARS = 900
OVERLAP_CHARS = 160
CHAPTER_RE = re.compile(r"^\s*(?:अध्याय|इकाई|पाठ|खण्ड|खंड|Chapter|CHAPTER|Unit|UNIT|Lesson)\s*[-–:.]?\s*(?:[0-9०-९]+|[IVXivx]+)\b.{0,100}$")


def split_paragraphs(text: str):
    parts = [re.sub(r"[ \t]+", " ", p).strip() for p in re.split(r"\n\s*\n|\n(?=[•\-–]\s)", text or "")]
    out = []
    for p in parts:                                   # PDFs often have one long block with single newlines: re-split on sentence ends
        if len(p) <= CHUNK_CHARS:
            out.append(p)
        else:
            out += [s for s in re.split(r"(?<=[.!?\u0964])\s+", p.replace("\n", " ")) if s.strip()]
    return [p for p in out if p]


def chunk_page(text: str, start_chapter: str = ""):
    """-> ([(chapter, chunk_text)], chapter_at_end_of_page). A chapter heading applies to the text AFTER it."""
    chapter, chunks, cur, cur_chapter = start_chapter, [], "", start_chapter
    for block in re.split(r"\n\s*\n", text or ""):
        head = next((l for l in block.split("\n") if CHAPTER_RE.match(l)), None)
        if head:
            if cur.strip():
                chunks.append((cur_chapter, cur.strip())); cur = ""
            chapter = re.sub(r"\s+", " ", head).strip()[:200]
        for para in split_paragraphs(block):
            if cur and len(cur) + len(para) + 1 > CHUNK_CHARS:
                chunks.append((cur_chapter, cur.strip()))
                cur = cur[-OVERLAP_CHARS:] if len(cur) > OVERLAP_CHARS else ""
            if not cur:
                cur_chapter = chapter
            cur = (cur + " " + para).strip()
    if cur.strip():
        chunks.append((cur_chapter, cur.strip()))
    return chunks, chapter


def keywords(text: str, limit: int = 8):
    stop = _HI_STOP if is_devanagari(text or "") else _EN_STOP
    words = [w for w in norm(text).split() if len(w) >= 3 and w not in stop and not w.isdigit()]
    return list(dict.fromkeys(words))[:limit]


def score_chunk(search_text: str, kws: list[str]) -> float:
    """TF-IDF-like: every keyword counts once plus a little for repeats; longer (rarer) words weigh more."""
    padded = f" {search_text} "
    total, hits = 0.0, 0
    for k in kws:
        n = padded.count(k)
        if n:
            hits += 1
            total += (1 + math.log(n)) * (1 + min(len(k), 10) / 10)
    return total if hits >= min(2, len(kws)) else 0.0
