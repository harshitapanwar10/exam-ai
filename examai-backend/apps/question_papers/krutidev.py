"""Hindi 'Kruti Dev 010' (legacy, font-encoded) <-> Unicode Devanagari.

Kruti Dev is NOT Unicode: the PDF stores plain Latin letters (e.g. "Hkkjr") and only the Kruti Dev FONT draws them as
Devanagari ("भारत"). So the text must be re-mapped, not merely re-fonted.

What is implemented
  * krutidev_to_unicode(): ordered longest-match table + the two re-ordering rules the legacy encoding needs
    (the short-i matra 'f' is typed BEFORE its consonant; the reph 'Z' is typed AFTER its syllable).
  * unicode_to_krutidev(): the reverse (same table, same two rules).
  * looks_like_krutidev(): font-name detection for PDF spans, plus a text heuristic.
  * devanagari_quality(): flags impossible Devanagari sequences so a wrong conversion is DETECTED (the pipeline then
    falls back to OCR of the rendered page instead of trusting it).

Honest limits: the table covers the standard Kruti Dev 010 keyboard (vowels, consonants, half forms, matras, common conjuncts
such as क्ष ज्ञ त्र श्र द्य त्त). Rare special glyphs of the font are not mapped; digits are kept as ASCII on purpose
(question numbers). No font file is bundled or needed: the conversion works on the stored text. A page whose conversion looks
invalid is OCR'd instead.
"""
import re

# ---------------------------------------------------------------- Kruti -> Unicode table (longest match wins)
_K2U = {
    # independent vowels
    "vkS": "औ", "vks": "ओ", "vk": "आ", "v%": "अः", "va": "अं", "v": "अ", "bZ": "ई", "b": "इ", "m": "उ", "Å": "ऊ",
    ",s": "ऐ", ",": "ए", "_": "ऋ",
    # matras
    "kS": "ौ", "ks": "ो", "k": "ा", "h": "ी", "q": "ु", "w": "ू", "`": "ृ", "s": "े", "S": "ै", "a": "ं", "¡": "ँ", "%": "ः",
    "~": "्", "+": "़",
    # consonants: full form, then half (with halant)
    "[k": "ख", "[": "ख्", "?k": "घ", "?": "घ्", "Hk": "भ", "H": "भ्", "Fk": "थ", "F": "थ्", "/k": "ध", "/": "ध्",
    ".k": "ण", "'k": "श", "'": "श्", "\"k": "ष", "\"": "ष्", "{k": "क्ष", "{": "क्ष्",
    "d": "क", "D": "क्", "x": "ग", "X": "ग्", "p": "च", "P": "च्", "N": "छ", "t": "ज", "T": "ज्", ">": "झ",
    "V": "ट", "B": "ठ", "M": "ड", "<": "ढ", "r": "त", "R": "त्", "n": "द", "u": "न", "U": "न्",
    "i": "प", "I": "प्", "Q": "फ", "¶": "फ्", "c": "ब", "C": "ब्", "e": "म", "E": "म्",
    ";": "य", "¸": "य्", "j": "र", "y": "ल", "Y": "ल्", "o": "व", "O": "व्", "l": "स", "L": "स्", "g": "ह",
    # conjunct glyphs
    "K": "ज्ञ", "=": "त्र", "J": "श्र", "|": "द्य", "Ùk": "त्त", "Ù": "त्त्", "ç": "प्र", "Ø": "क्र",
    # signs / punctuation
    "z": "्र", "A": "।", "¼": "(", "½": ")",
}
_KEYS = sorted(_K2U, key=len, reverse=True)
_K2U_RE = re.compile("|".join(re.escape(k) for k in _KEYS))

_CONS = "कखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसह"
_MATRAS = "ािीुूृेैोौंँः"
_HALANT, _NUKTA = "्", "़"


def _dot(m_prev, m_next):
    return "." if (m_prev.isdigit() or not m_next or m_next.isspace() or m_next.isdigit()) else "ण्"


def krutidev_to_unicode(text: str) -> str:
    """Convert Kruti Dev 010 encoded text to Unicode Devanagari."""
    if not text:
        return text
    out, i, n = [], 0, len(text)
    while i < n:
        ch = text[i]
        if ch == ".":                                              # '.k' = ण ; a lone '.' is usually a full stop
            if text[i + 1:i + 2] == "k":
                out.append("ण"); i += 2
            else:
                out.append(_dot(text[i - 1] if i else "", text[i + 1] if i + 1 < n else "")); i += 1
            continue
        if ch in "ABCDE" and (i == 0 or text[i - 1] in " \t\n(¼[") and text[i + 1:i + 2] in ("-", ".", ")", "½", "]"):
            out.append(ch); i += 1                                  # an English option label such as "A-" or "(B)" stays as typed
            continue
        m = _K2U_RE.match(text, i)
        if m:
            out.append(_K2U[m.group()]); i = m.end()
        else:
            out.append(ch); i += 1
    s = "".join(out)
    s = _move_short_i(s)
    s = _move_reph(s)
    return s.replace("ाे", "ो").replace("ाै", "ौ").replace("अा", "आ")


def _cluster_end(s: str, i: int) -> int:
    """Index just after the conjunct starting at s[i] (consonant [nukta] {halant consonant [nukta]})."""
    j = i + 1
    while True:
        if j < len(s) and s[j] == _NUKTA:
            j += 1
        if j + 1 < len(s) and s[j] == _HALANT and s[j + 1] in _CONS:
            j += 2
            continue
        if j < len(s) and s[j] == _HALANT and s[j + 1:j + 2] == "र":     # rakar already folded in ("्र")
            j += 2
            continue
        return j


def _move_short_i(s: str) -> str:
    """Kruti types 'f' (ि) before the consonant it belongs to; Unicode puts the matra after the whole conjunct."""
    chars, out, i = s, [], 0
    while i < len(chars):
        if chars[i] == "f":
            j = i + 1
            if j < len(chars) and chars[j] in _CONS:
                end = _cluster_end(chars, j)
                out.append(chars[j:end] + "ि"); i = end
                continue
            out.append("ि"); i += 1
            continue
        out.append(chars[i]); i += 1
    return "".join(out)


def _move_reph(s: str) -> str:
    """Kruti types the reph sign 'Z' AFTER the syllable; Unicode writes र् BEFORE the conjunct it sits on."""
    res = list(s)
    i = 0
    while i < len(res):
        if res[i] == "Z":
            j = i - 1
            while j >= 0 and res[j] in _MATRAS:
                j -= 1
            if j < 0 or res[j] not in _CONS + _NUKTA:
                res[i] = "र्"; i += 1                       # nothing to attach to: keep readable
                continue
            if res[j] == _NUKTA:
                j -= 1
            start = j
            while start >= 2 and res[start - 1] == _HALANT and res[start - 2] in _CONS:
                start -= 2
            del res[i]
            res[start:start] = ["र", _HALANT]
            i += 1
            continue
        i += 1
    return "".join(res)


# ---------------------------------------------------------------- Unicode -> Kruti
_U2K_FULL = {"क": "d", "ख": "[k", "ग": "x", "घ": "?k", "च": "p", "छ": "N", "ज": "t", "झ": ">", "ट": "V", "ठ": "B", "ड": "M", "ढ": "<",
             "ण": ".k", "त": "r", "थ": "Fk", "द": "n", "ध": "/k", "न": "u", "प": "i", "फ": "Q", "ब": "c", "भ": "Hk", "म": "e",
             "य": ";", "र": "j", "ल": "y", "व": "o", "श": "'k", "ष": "\"k", "स": "l", "ह": "g"}
_U2K_HALF = {"क": "D", "ख": "[", "ग": "X", "घ": "?", "च": "P", "ज": "T", "ण": ".", "त": "R", "थ": "F", "ध": "/", "न": "U", "प": "I",
             "फ": "¶", "ब": "C", "भ": "H", "म": "E", "य": "¸", "ल": "Y", "व": "O", "श": "'", "ष": "\"", "स": "L"}
_U2K_CONJ = [("क्ष", "{k", "{"), ("ज्ञ", "K", "K"), ("त्र", "=", "=~"), ("श्र", "J", "J"), ("द्य", "|", "|"), ("त्त", "Ùk", "Ù")]
_U2K_VOWEL = {"औ": "vkS", "ओ": "vks", "आ": "vk", "अं": "va", "अः": "v%", "अ": "v", "ई": "bZ", "इ": "b", "उ": "m", "ऊ": "Å", "ऐ": ",s",
              "ए": ",", "ऋ": "_"}
_U2K_MATRA = {"ा": "k", "ी": "h", "ु": "q", "ू": "w", "ृ": "`", "े": "s", "ै": "S", "ो": "ks", "ौ": "kS", "ं": "a", "ँ": "¡", "ः": "%"}
_U2K_PUNCT = {"।": "A", "(": "¼", ")": "½"}


def unicode_to_krutidev(text: str) -> str:
    """Convert Unicode Devanagari to Kruti Dev 010 encoded text (for use with the Kruti Dev font)."""
    if not text:
        return text
    out, i, n = [], 0, len(text)
    while i < n:
        ch = text[i]
        v = next((k for k in ("औ", "ओ", "आ", "ई", "इ", "उ", "ऊ", "ऐ", "ए", "ऋ", "अं", "अः", "अ") if text.startswith(k, i)), None)
        if v:
            out.append(_U2K_VOWEL[v]); i += len(v); continue
        if ch in _CONS:
            # reph: र् followed by a consonant is written after the syllable
            reph = text.startswith("र्", i) and i + 2 < n and text[i + 2] in _CONS
            if reph:
                i += 2
            # collect the conjunct: units separated by halant
            units = []
            while i < n and text[i] in _CONS:
                unit, j = text[i], i + 1
                conj = next((c for c in _U2K_CONJ if text.startswith(c[0], i)), None)
                if conj:
                    unit, j = conj[0], i + len(conj[0])
                nukta = j < n and text[j] == _NUKTA
                if nukta:
                    j += 1
                i = j
                if i < n and text[i] == _HALANT and not text.startswith("्र", i):
                    units.append((unit, True, nukta)); i += 1
                    if i < n and text[i] in _CONS:
                        continue
                    units[-1] = (unit, True, nukta); break
                units.append((unit, False, nukta))
                break
            rakar = False
            if i < n and text.startswith("्र", i):
                rakar = True; i += 2
            short_i = False
            tail = []
            while i < n and text[i] in _MATRAS:
                if text[i] == "ि":
                    short_i = True
                else:
                    tail.append(_U2K_MATRA[text[i]])
                i += 1
            if i < n and text[i] == "ि":                        # (ि is not in _MATRAS so handle here too)
                short_i = True; i += 1
            body = []
            for k, (unit, half, nukta) in enumerate(units):
                conj = next((c for c in _U2K_CONJ if c[0] == unit), None)
                if conj:
                    code = conj[2] if (half or (k < len(units) - 1)) else conj[1]
                elif half or k < len(units) - 1:
                    code = _U2K_HALF.get(unit, _U2K_FULL[unit] + "~")
                else:
                    code = _U2K_FULL[unit]
                body.append(code + ("+" if nukta else ""))
            s = "".join(body) + ("z" if rakar else "")
            s = ("f" if short_i else "") + s + "".join(tail) + ("Z" if reph else "")
            out.append(s)
            continue
        if ch in _U2K_PUNCT:
            out.append(_U2K_PUNCT[ch]); i += 1; continue
        out.append(ch); i += 1
    return "".join(out)


# ---------------------------------------------------------------- detection + quality check
_KRUTI_FONT = re.compile(r"kruti|krutidev|kruti\s*dev|devlys|dev-?lys|\bkd\b", re.I)
_KRUTI_WORDS = re.compile(r"(?:\b(?:gS|ds|esa|dk|dh|ls|ij|vkSj|dks|gSa|fd|ugha|gksrk|gksrh|rFkk)\b)")


def is_krutidev_font(name: str) -> bool:
    return bool(name and _KRUTI_FONT.search(name))


def looks_like_krutidev(text: str) -> bool:
    """Text-only guess (used when no font names are available): many very common Kruti function words and no Devanagari."""
    if not text or re.search(r"[\u0900-\u097F]", text):
        return False
    return len(_KRUTI_WORDS.findall(text)) >= 3


def devanagari_quality(text: str) -> float:
    """Share (0..1) of Devanagari 'syllables' that are well formed. Low = the conversion produced impossible sequences."""
    marks = set(_MATRAS + _HALANT + _NUKTA + "ि")
    deva = [c for c in text if "\u0900" <= c <= "\u097F" and c != "।"]
    if len(deva) < 6:
        return 1.0
    bad, prev = 0, " "
    for c in deva:
        if c in marks and (prev in marks and not (prev == _NUKTA or prev == _HALANT or c in "ंँः")) :
            bad += 1
        elif c in marks and prev not in _CONS + _NUKTA + "".join(marks) and prev not in "अआइईउऊऋएऐओऔ":
            bad += 1
        prev = c
    return max(0.0, 1.0 - bad / len(deva))
