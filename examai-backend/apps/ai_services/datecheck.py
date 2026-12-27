"""Current-affairs guard: facts that change over time are not 'verified' unless a DATED source supports them."""
import re
from datetime import date

from django.utils import timezone

_EN = re.compile(r"\b(recently|currently|current(?:ly)? (?:chief|president|prime|governor|minister|chairman|holder)|latest|newly|incumbent|"
                 r"as of|this year|last year|announced|appointed|inaugurated|launched|won the|elected|sworn)\b", re.I)
_HI = re.compile(r"(हाल ही|हाल में|वर्तमान|नवीनतम|ताज़ा|ताजा|नियुक्त|घोषित|उद्घाटन|निर्वाचित|शपथ)")
_YEAR = re.compile(r"\b(20[0-3]\d)\b")


def years_in(q):
    ys = [int(y) for t in (q.text_en, q.text_hi) for y in _YEAR.findall(t or "")]
    ys += [int(y) for o in q.options.all() for t in (o.text_en, o.text_hi) for y in _YEAR.findall(t or "")]
    return ys


def time_sensitive(q) -> bool:
    text = f"{q.text_en or ''} {q.text_hi or ''}"
    if _EN.search(text) or _HI.search(text):
        return True
    return any(int(y) >= timezone.now().year - 2 for y in _YEAR.findall(text))        # asks about a recent year


def _parse(d):
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", d or "")
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None
    except ValueError:
        return None


def assess(q, support, docs, today=None):
    """-> None for timeless questions, else {"time_sensitive": True, "ok": bool, "note": str, "source_dates": {url: iso}}.
    ok means: at least one SUPPORTING source carries a publication date that is recent enough for this question."""
    if not time_sensitive(q):
        return None
    today = today or timezone.now().date()
    by_url = {d.get("url"): _parse(d.get("date")) for d in docs or []}
    dates = {r["url"]: by_url.get(r["url"]) for r in support or [] if r.get("url")}
    dated = {u: d for u, d in dates.items() if d}
    ys = years_in(q)
    need_year = max(ys) if ys else None
    good = [u for u, d in dated.items() if (d.year >= need_year if need_year else (today - d).days <= 400) and d <= today]
    if good:
        return {"time_sensitive": True, "ok": True, "source_dates": {u: dated[u].isoformat() for u in good},
                "note": "Current-affairs question: a supporting source dated " + max(dated[u] for u in good).isoformat() + " was found."}
    return {"time_sensitive": True, "ok": False, "source_dates": {u: d.isoformat() for u, d in dated.items()},
            "note": ("Current-affairs question: facts may have changed and no supporting source with a recent publication date was found, "
                     "so this answer is NOT marked verified. Please check it against a dated official source.")}
