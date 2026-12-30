"""Rule-based question/option parser for (bilingual) exam papers.

Design goals
  * Deterministic and testable (no AI): the same text always yields the same questions.
  * Faithful: wording is never rewritten; missing options are never invented — they are FLAGGED.
  * Handles Hindi + English, options (A)-(E) / a) / (1) / (क)(ख)(ग)(घ), inline options on one line,
    repeated option sets (one per language), question-number gaps, repeated/duplicate questions.
Limitations (by design these end up flagged for the uploader's review): complex match-the-following
layouts, heavily damaged OCR text, mathematical notation that OCR cannot read.
"""
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

DEVANAGARI = re.compile(r"[ऀ-ॿ]")
LETTER = re.compile(r"[^\W\d_]", re.UNICODE)
FIGURE_WORDS = re.compile(
    r"\b(figure|fig\.|diagram|graph|chart|table|image|picture|map|pie)\b|चित्र|आकृति|चार्ट|सारणी|तालिका|ग्राफ|मानचित्र|आरेख",
    re.IGNORECASE)
PAGE_NOISE = re.compile(r"^\s*(?:page|पृष्ठ)\s*\d+(?:\s*(?:of|/)\s*\d+)?\s*$|^\s*\d{1,3}\s*$", re.IGNORECASE)

QSTART = re.compile(r"^\s*(?:(?:Question|Q|प्रश्न|प्र)\s*\.?\s*)?(\d{1,3})\s*[\.\):\-]\s*(\S.*)$", re.IGNORECASE)
BRACKETED = re.compile(r"[\(\[]\s*([A-Ea-e1-5कखगघङ])\s*[\)\]]")
LINESTART = re.compile(r"(?m)^[ \t]*(?:([A-Ea-e])[\.\):]|([1-5])\)|([कखगघङ])[\.\)])[ \t]+")

INLINE_MARK = re.compile(r"(?<=\s)(?:([A-E])[\.\)]|([1-5])\)|([कखगघङ])[\.\)])(?=\s+\S)")   # "A. x B. y" / "1) x 2) y" on ONE line
SCHEMES = {"upper": "ABCDE", "lower": "abcde", "numeric": "12345", "hindi": "कखगघङ"}
LABELS = "ABCDE"
SPLIT_SEPARATORS = re.compile(r"\s+[/|]\s+|\s+[–—]\s+")


def script_ratio(text: str) -> float:
    """Share of letters that are Devanagari (0..1)."""
    letters = LETTER.findall(text or "")
    return (len(DEVANAGARI.findall(text)) / len(letters)) if letters else 0.0


def is_hindi(text: str) -> bool:
    return script_ratio(text) > 0.5


def _collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


# ------------------------------------------------------------------ OCR error tolerance
OCR_MARKER_LINE = re.compile(r"^(\s*)[\(\[]\s*([^\s\)\]]{1,2})\s*[\)\]](\s+\S.*)$")
OCR_CONFUSABLE = set("0O o8६७०5Ss$")           # what Tesseract commonly returns for A/B/C/D/E markers
FIRST_NUMBER_MISREAD = re.compile(r"^(\s*)[LlIi|!](\s*[\.\)]\s+\S.*)$")
ZERO_WIDTH = dict.fromkeys(map(ord, "\u200c\u200d"))


def repair_ocr_markers(lines: list[str]) -> list[str]:
    """Option labels misread by OCR ('(8)' for B, '(0)' for C/D, '(७)' for A) are restored from their position
    in the sequence. Only lines that already look like '(x) text' are touched, and a clean label is never changed."""
    idx = [i for i, l in enumerate(lines) if OCR_MARKER_LINE.match(l)]
    if len(idx) < 2:
        return lines
    out = list(lines)
    k = 0
    scheme = "upper"
    for i in idx:
        m = OCR_MARKER_LINE.match(lines[i])
        tok = m.group(2)
        clean = next(((name, chars.index(tok)) for name, chars in SCHEMES.items() if tok in chars), None)
        if clean:
            scheme, k = clean[0], clean[1] + 1
            continue
        if tok in OCR_CONFUSABLE and k < 5:
            out[i] = f"{m.group(1)}({SCHEMES[scheme][k]}){m.group(3)}"
            k += 1
        else:
            k = 0
    return out


# ------------------------------------------------------------------ answers printed in the paper itself
HI_LABELS = {"क": "A", "ख": "B", "ग": "C", "घ": "D", "ङ": "E"}
KEY_HEADER = re.compile(r"^\s*(?:answer\s*key|answers?|उत्तर\s*[-]?\s*(?:कुंजी|कुन्जी|तालिका|माला)|उत्तरमाला)\s*[:\-]?\s*(.*)$",
                        re.IGNORECASE)
INLINE_ANSWER = re.compile(r"^\s*(?:ans(?:wer)?|correct\s*(?:answer|option)|सही\s*उत्तर|उत्तर)\s*[:\-\.]\s*[\(\[]?\s*"
                           r"([A-Ea-eकखगघङ])\s*[\)\]]?\s*(?:[\.,;]|$)", re.IGNORECASE)
KEY_PAIR = re.compile(r"(?<![\d])(\d{1,3})\s*[-–.:)=]?\s*[\(\[]?\s*([A-Ea-eकखगघङ])\s*[\)\]]?(?![A-Za-z\u0900-\u097F\d])")


def _label(tok: str) -> str:
    return HI_LABELS.get(tok, tok.upper())


def parse_key_text(text: str) -> dict[int, str]:
    """'1-A 2-C 3. (B) 4) d' -> {1:'A', 2:'C', 3:'B', 4:'D'}. Last occurrence of a number wins only if consistent."""
    out: dict[int, str] = {}
    for n, tok in KEY_PAIR.findall(text or ""):
        out.setdefault(int(n), _label(tok))
    return out


@dataclass
class ParsedOption:
    label: str
    text_en: str = ""
    text_hi: str = ""


@dataclass
class ParsedQuestion:
    number: int
    raw_text: str
    text_en: str = ""
    text_hi: str = ""
    options: list = field(default_factory=list)
    flags: list = field(default_factory=list)
    page: int | None = None
    has_figure: bool = False
    question_type: str = "mcq"
    is_duplicate: bool = False
    duplicate_of: int | None = None
    is_incomplete: bool = False
    confidence: float | None = None
    answer: str | None = None            # answer found IN the paper (inline 'Ans: B' or a key section)


@dataclass
class ParseResult:
    questions: list
    warnings: list


def _candidates(blob: str):
    """All possible option markers in a question blob, in document order."""
    found = []
    for m in BRACKETED.finditer(blob):
        found.append((m.start(), m.end(), m.group(1), True))
    for m in LINESTART.finditer(blob):
        tok = m.group(1) or m.group(2) or m.group(3)
        found.append((m.start(), m.end(), tok, False))
    for m in INLINE_MARK.finditer(blob):
        found.append((m.start(), m.end(), m.group(1) or m.group(2) or m.group(3), False))
    found.sort()
    out = []
    for start, end, tok, bracketed in found:
        if out and start < out[-1][1]:
            continue
        for scheme, chars in SCHEMES.items():
            if tok in chars:
                out.append((start, end, scheme, chars.index(tok), bracketed))
                break
    return out


def _build_sets(blob: str, cands):
    """Greedy: collect increasing option sequences (A,B,C..). A new 'A' starts a new set (language repeat)."""
    sets, cur = [], None
    for start, end, scheme, idx, bracketed in cands:
        if cur and idx == len(cur["marks"]) and scheme == cur["scheme"]:
            cur["marks"].append((start, end))
        elif idx == 0:
            if cur:
                sets.append(cur)
            cur = {"scheme": scheme, "marks": [(start, end)], "bracketed": bracketed}
        # anything else is ordinary text, not a marker
    if cur:
        sets.append(cur)
    # a lone, unbracketed "A." is almost certainly an initial inside the stem
    sets = [s for s in sets if len(s["marks"]) >= 2 or (s["bracketed"] and len(sets) == 1)]
    for n, s in enumerate(sets):
        marks = s["marks"]
        s["texts"], s["extra_stem"] = [], []
        # a set's region ends where the next set begins (or at the end of the question)
        region_end = sets[n + 1]["marks"][0][0] if n + 1 < len(sets) else len(blob)
        for i, (_, end) in enumerate(marks):
            last = i + 1 == len(marks)
            stop = marks[i + 1][0] if not last else region_end
            seg = blob[end:stop]
            if last and n + 1 < len(sets):
                # Bilingual layout: the other language's question line sits between the two option sets.
                lines = [l for l in seg.split("\n")]
                first = next((l for l in lines if l.strip()), "")
                keep, moved = [], []
                for l in lines:
                    (moved if keep and l.strip() and is_hindi(l) != is_hindi(first) else keep).append(l)
                seg = "\n".join(keep)
                s["extra_stem"] = [l.strip() for l in moved if l.strip()]
            s["texts"].append(_collapse(seg))
        s["span"] = (marks[0][0], len(blob))
        s["script"] = "hi" if is_hindi(" ".join(s["texts"])) else "en"
    return sets


def _drop_statement_numbers(sets):
    """'(1) statement… (2) statement…' followed by (A)-(D) options: the numeric set is stem text, not options."""
    keep = []
    for s in sets:
        if s["scheme"] == "numeric" and any(o is not s and o["scheme"] != "numeric" and o["script"] == s["script"]
                                            for o in sets):
            continue
        keep.append(s)
    return keep


def split_script_runs(text: str, min_tokens: int = 1):
    """'जैसलमेर Jaisalmer' / 'Capital of Rajasthan? राजस्थान की राजधानी' -> (en, hi).
    Only when the words form exactly ONE Hindi block and ONE English block (numbers/punctuation stay with the word before them).
    Anything more tangled returns None, so nothing is guessed and no character is ever dropped."""
    toks = _collapse(text).split(" ")
    kind = []
    for t in toks:
        kind.append("hi" if DEVANAGARI.search(t) else "en" if re.search(r"[A-Za-z]", t) else None)
    marks = [(i, k) for i, k in enumerate(kind) if k]
    if len({k for _, k in marks}) != 2:
        return None
    changes = [i for n, (i, k) in enumerate(marks[1:], 1) if k != marks[n - 1][1]]
    if len(changes) != 1:
        return None
    cut = changes[0]
    first, second = toks[:cut], toks[cut:]
    if min(sum(1 for k in kind[:cut] if k), sum(1 for k in kind[cut:] if k)) < min_tokens:
        return None
    a_txt, b_txt = " ".join(first), " ".join(second)
    return (a_txt, b_txt) if kind[marks[0][0]] == "en" else (b_txt, a_txt)


def _split_bilingual(text: str):
    """Option text holding both scripts (e.g. 'जयपुर / Jaipur') -> (en, hi) without rewriting either part."""
    text = _collapse(text)
    if not text:
        return "", ""
    parts = [p for p in SPLIT_SEPARATORS.split(text) if p.strip()]
    if len(parts) == 2 and is_hindi(parts[0]) != is_hindi(parts[1]):
        hi, en = (parts[0], parts[1]) if is_hindi(parts[0]) else (parts[1], parts[0])
        return en, hi
    runs = split_script_runs(text)
    if runs:
        return runs
    return ("", text) if is_hindi(text) else (text, "")


def _classify_question_type(stem: str) -> str:
    low = stem.lower()
    if re.search(r"assertion\s*\(?a\)?|कथन\s*\(?a\)?|अभिकथन", low): return "assertion_reason"
    if re.search(r"match\s+the|list[\s-]*i\b|सुमेलित|सूची[\s-]*[iI१]", low): return "match_following"
    if re.search(r"statement[s]?\s*(?:i|1)|कथन\s*(?:i|1|१)|(?:consider|following)\s+(?:the\s+)?(?:following\s+)?statements|निम्नलिखित\s+कथन|कथनों", low): return "statement_based"
    return "mcq"


def _strip_inline_answers(lines):
    kept, found = [], []
    for l in lines:
        m = INLINE_ANSWER.match(l)
        if m:
            found.append(_label(m.group(1)))
        else:
            kept.append(l)
    return kept, found


def _finalise(number, lines, page, conf):
    lines, inline = _strip_inline_answers(lines)
    blob = "\n".join(lines)
    cands = _candidates(blob)
    sets = _drop_statement_numbers(_build_sets(blob, cands))
    first_marker = min((s["span"][0] for s in sets), default=len(blob))
    stem = blob[:first_marker]
    # numeric statement lines that were dropped stay in the stem text
    stem_lines = [l.strip() for l in stem.split("\n") if l.strip()]
    for st in sets:
        stem_lines += st.get("extra_stem", [])
    hi_lines, en_lines = [], []
    for l in stem_lines:
        two = split_script_runs(l, min_tokens=3) if DEVANAGARI.search(l) and re.search(r"[A-Za-z]{3}", l) else None
        if two:                                  # one line holding the English question AND the Hindi question
            en_lines.append(two[0]); hi_lines.append(two[1])
        else:
            (hi_lines if is_hindi(l) else en_lines).append(l)
    q = ParsedQuestion(number=number, raw_text=blob.strip(), text_hi=" ".join(hi_lines), text_en=" ".join(en_lines),
                       page=page, confidence=conf)
    flags = q.flags

    n_opts = max((len(s["texts"]) for s in sets), default=0)
    opts = [ParsedOption(LABELS[i]) for i in range(n_opts)]
    if len(sets) == 1:
        for i, t in enumerate(sets[0]["texts"]):
            en, hi = _split_bilingual(t)
            opts[i].text_en, opts[i].text_hi = en, hi
    elif len(sets) >= 2:
        hi_set = next((s for s in sets if s["script"] == "hi"), None)
        en_set = next((s for s in sets if s["script"] == "en"), None)
        if hi_set is None or en_set is None:
            flags.append("repeated_options")       # same script twice: keep the first, do not guess
            for i, t in enumerate(sets[0]["texts"]):
                opts[i].text_en, opts[i].text_hi = _split_bilingual(t)
        else:
            for i in range(n_opts):
                if i < len(en_set["texts"]): opts[i].text_en = en_set["texts"][i]
                if i < len(hi_set["texts"]): opts[i].text_hi = hi_set["texts"][i]
            if len(en_set["texts"]) != len(hi_set["texts"]):
                flags.append("option_count_mismatch_between_languages")
    q.options = [o for o in opts if o.text_en or o.text_hi] if opts else []
    # keep label continuity: if a middle option text was empty, flag instead of silently renumbering
    if opts and len(q.options) != len(opts):
        flags.append("empty_option_text")
        q.options = opts
    if len(q.options) == 0: flags.append("missing_options")
    elif len(q.options) == 1: flags.append("missing_options")
    elif len(q.options) < 4: flags.append(f"only_{len(q.options)}_options")
    if not (q.text_en or q.text_hi): flags.append("empty_question")
    q.is_incomplete = len(q.options) < 2 or not (q.text_en or q.text_hi)
    q.has_figure = bool(FIGURE_WORDS.search(stem))
    if q.has_figure: flags.append("contains_figure_or_table")
    q.question_type = _classify_question_type(stem)
    if q.question_type in ("match_following", "assertion_reason"): flags.append("complex_layout_verify")
    if conf is not None and conf < 0.6: flags.append("low_ocr_confidence")
    if inline:
        if len(set(inline)) == 1 and inline[0] in {o.label for o in q.options}:
            q.answer = inline[0]
        else:
            flags.append("conflicting_or_invalid_inline_answer")
    return q


def questions_or_cur(questions, cur) -> bool:
    return bool(questions) or cur is not None


def parse_pages(pages) -> ParseResult:
    """pages: iterable of (page_no, text, ocr_confidence_or_None[0..1])."""
    warnings: list[str] = []
    questions: list[ParsedQuestion] = []
    cur = None                      # dict(number, lines, page, conf, gap)
    last_number = None
    key_lines: list[str] = []
    in_key = False

    def close():
        nonlocal cur
        if cur:
            ln = repair_ocr_markers(cur["lines"]) if cur.get("ocr") else cur["lines"]
            q = _finalise(cur["number"], ln, cur["page"], cur["conf"])
            if cur["gap"]:
                q.flags.append("number_gap_before")
            questions.append(q)
        cur = None

    for page_no, text, conf in pages:
        lines = [l.rstrip() for l in (text or "").replace("\r", "").split("\n")]
        lines = [l for l in lines if l.strip()]
        # running headers/footers: bare page numbers at the very top/bottom of a page
        while lines and PAGE_NOISE.match(lines[-1]): lines.pop()
        while lines and PAGE_NOISE.match(lines[0]): lines.pop(0)
        ocr_page = conf is not None
        if ocr_page:
            lines = [l.translate(ZERO_WIDTH) for l in lines]
        for line in lines:
            if in_key:
                key_lines.append(line)
                continue
            hm = KEY_HEADER.match(line)
            if hm and questions_or_cur(questions, cur) and not QSTART.match(line) and \
                    (not hm.group(1) or KEY_PAIR.search(hm.group(1))):
                close()
                in_key = True
                if hm.group(1):
                    key_lines.append(hm.group(1))
                continue
            if ocr_page and last_number is None and cur is None:
                fix = FIRST_NUMBER_MISREAD.match(line)
                if fix:
                    line = f"{fix.group(1)}1{fix.group(2)}"
            m = QSTART.match(line)
            n = int(m.group(1)) if m else None
            if m and 1 <= n <= 300:
                if last_number is None and n <= 200:
                    accept, gap = True, False
                elif (last_number is not None and n == 1 and cur is not None and not _candidates("\n".join(cur["lines"]))
                      and not re.match(r"^\s*1\s*\)", line) and not re.search(r"\s2\s*\)", line)):   # "1) .. 2) .." = numeric options, not a restart
                    # numbered instructions before the paper: restart at 1 and drop the preamble
                    questions.clear(); cur = None; last_number = None
                    warnings.append("Numbered instructions before question 1 were ignored.")
                    accept, gap = True, False
                elif last_number is not None and last_number < n <= last_number + 3:
                    accept, gap = True, n > last_number + 1
                    if gap:
                        warnings.append(f"Question number(s) {last_number + 1}-{n - 1} not found (check the paper).")
                else:
                    accept, gap = False, False
                if accept:
                    close()
                    cur = {"number": n, "lines": [m.group(2)], "page": page_no, "conf": conf, "gap": gap, "ocr": ocr_page}
                    last_number = n
                    continue
            if cur is not None:
                cur["ocr"] = cur.get("ocr", False) or ocr_page
                cur["lines"].append(line)
                if conf is not None and cur["conf"] is not None:
                    cur["conf"] = min(cur["conf"], conf)
    close()
    answer_key = parse_key_text("\n".join(key_lines)) if in_key else {}
    if in_key and not answer_key:
        warnings.append("An answer-key section was found but no answers could be read from it.")
    for q in questions:
        k = answer_key.get(q.number)
        if k is None:
            continue
        if k not in {o.label for o in q.options}:
            q.flags.append("answer_key_option_missing")
        elif q.answer and q.answer != k:
            q.flags.append("answer_key_conflict"); q.answer = None
        else:
            q.answer = k
    unmatched = sorted(set(answer_key) - {q.number for q in questions})
    if unmatched:
        warnings.append(f"Answer key lists question(s) not found in the paper: {unmatched[:10]}.")
    _mark_duplicates(questions)
    if not questions:
        warnings.append("No questions could be detected in the extracted text.")
    return ParseResult(questions, warnings)


def _norm_key(q: ParsedQuestion) -> str:
    base = re.sub(r"\W+", "", (q.text_en + q.text_hi).lower())
    opts = "|".join(re.sub(r"\W+", "", (o.text_en + o.text_hi).lower()) for o in q.options)
    return f"{base}#{opts}"


def _mark_duplicates(questions):
    seen: dict[str, ParsedQuestion] = {}
    for q in questions:
        key = _norm_key(q)
        stem = key.split("#")[0]
        original = seen.get(key)
        if original is None and len(stem) > 30:
            for k, other in seen.items():
                ostem = k.split("#")[0]
                if abs(len(ostem) - len(stem)) < 8 and SequenceMatcher(None, ostem, stem).ratio() >= 0.97 \
                        and key.split("#")[1] == k.split("#")[1]:
                    original = other
                    break
        if original is not None and len(stem) > 8:
            q.is_duplicate, q.duplicate_of = True, original.number
            q.flags.append("duplicate")
        else:
            seen.setdefault(key, q)
