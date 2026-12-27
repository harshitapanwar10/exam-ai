"""Independent calculation of arithmetic questions with SAFE code (no eval/exec).

The expression is read from the QUESTION TEXT by EXAMAI itself (not from the AI), evaluated with an AST whitelist in exact fractions,
and compared with the numeric value of every option. An answer is only 'verified by calculation' when exactly one option equals
the computed value. If nothing can be extracted or no option matches, nothing is claimed.
"""
import ast
import math
import operator
import re
from fractions import Fraction

MAX_NODES, MAX_EXP, MAX_ABS = 80, 12, 10 ** 12
_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Mod: operator.mod,
        ast.FloorDiv: operator.floordiv}


def _num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float, Fraction)):
        raise ValueError("not a number")
    f = Fraction(v).limit_denominator(10 ** 9) if isinstance(v, float) else Fraction(v)
    if abs(f) > MAX_ABS * MAX_ABS:
        raise ValueError("number too large")
    return f


def _eval(node, count):
    count[0] += 1
    if count[0] > MAX_NODES:
        raise ValueError("expression too long")
    if isinstance(node, ast.Expression):
        return _eval(node.body, count)
    if isinstance(node, ast.Constant):
        return _num(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        v = _eval(node.operand, count)
        return -v if isinstance(node.op, ast.USub) else v
    if isinstance(node, ast.BinOp):
        a, b = _eval(node.left, count), _eval(node.right, count)
        if isinstance(node.op, ast.Pow):
            if b.denominator != 1 or abs(b) > MAX_EXP or abs(a) > MAX_ABS:
                raise ValueError("power not allowed")
            return a ** int(b)
        fn = _BIN.get(type(node.op))
        if fn is None:
            raise ValueError("operator not allowed")
        if isinstance(node.op, (ast.Div, ast.Mod, ast.FloorDiv)) and b == 0:
            raise ValueError("division by zero")
        return Fraction(fn(a, b))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "sqrt" and len(node.args) == 1 and not node.keywords:
        v = _eval(node.args[0], count)
        if v < 0:
            raise ValueError("negative root")
        r = Fraction(math.isqrt(v.numerator), math.isqrt(v.denominator))
        return r if r * r == v else _num(math.sqrt(float(v)))
    raise ValueError("not allowed")


def safe_eval(expr: str) -> Fraction:
    """-> Fraction. Raises ValueError for anything that is not plain arithmetic."""
    if not isinstance(expr, str) or not expr.strip() or len(expr) > 200:
        raise ValueError("empty or too long")
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except SyntaxError as e:
        raise ValueError("syntax") from e
    return _eval(tree, [0])


# ------------------------------------------------------------------ reading numbers from text
_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_NUM = r"\d+(?:\.\d+)?"


def _clean(text: str) -> str:
    t = (text or "").translate(_DIGITS).replace("−", "-").replace("–", "-").replace("×", "*").replace("✕", "*").replace("÷", "/").replace("^", "**")
    return re.sub(r"(?<=\d),(?=\d)", "", t)                        # 1,00,000 -> 100000


def extract_expression(question_text: str):
    """-> (expression, kind) found in the question text, or None. Deliberately conservative."""
    t = _clean(question_text)
    m = re.search(rf"({_NUM})\s*%\s*(?:of|का|की|के)\s*({_NUM})", t, flags=re.I) or re.search(rf"({_NUM})\s*(?:प्रतिशत)\s*(?:of|का|की|के)?\s*({_NUM})", t)
    if m:
        return f"({m.group(1)}/100)*{m.group(2)}", "percent"
    m = re.search(rf"(?:square\s*root\s*of|√|वर्गमूल)\s*\(?\s*({_NUM})", t, flags=re.I)
    if m:
        return f"sqrt({m.group(1)})", "sqrt"
    # plain arithmetic, e.g. "Simplify: 12 + 15 * 3 - 8"  (needs >=2 numbers and an operator; dates / session years are refused)
    for m in re.finditer(rf"(?<![\w.])(\(*\s*{_NUM}\s*\)*(?:\s*(?:\*\*|[-+*/])\s*\(*\s*{_NUM}\s*\)*)+)(?![\w.])", t):
        cand = m.group(1).strip()
        if re.search(r"\b\d{1,4}\s*-\s*\d{1,2}\s*-\s*\d{1,4}\b", cand) or re.search(r"\b(19|20)\d{2}\s*-\s*\d{2}\b", cand):
            continue                                                 # looks like a date or "2024-25"
        if cand.count("(") != cand.count(")"):
            continue
        return cand, "arithmetic"
    return None


def option_value(text: str):
    """Numeric value of an option text ('₹ 1,200', '45%', '3/4', '12.5 km') or None."""
    t = _clean(text).strip()
    t = re.sub(r"(?i)\b(rs\.?|inr)\b|₹|%", " ", t)
    m = re.match(rf"\s*(-?\s*{_NUM})\s*/\s*({_NUM})\b", t)
    if m and Fraction(m.group(2)) != 0:
        return Fraction(m.group(1).replace(" ", "")) / Fraction(m.group(2))
    m = re.match(rf"\s*(-?\s*{_NUM})", t)
    return Fraction(m.group(1).replace(" ", "")) if m else None


def _equal(a: Fraction, b: Fraction) -> bool:
    return a == b or (b.denominator in (1, 10, 100) and abs(a - b) <= Fraction(1, 200)) or (a != 0 and abs((a - b) / a) < Fraction(1, 10 ** 6))


def matching_options(value: Fraction, options) -> list:
    out = []
    for o in options:
        v = option_value(o.text_en or o.text_hi or "")
        if v is not None and _equal(value, v):
            out.append(o.label)
    return out


def fmt(v: Fraction) -> str:
    return str(v.numerator) if v.denominator == 1 else f"{float(v):.6g}"


def check(q, ai_answer=None, ai_expression=""):
    """-> dict describing the check, or None when the question is not an extractable calculation.
    keys: expression, value, kind, option (the ONE matching option or None), source ('question'|'ai').
    Only source=='question' is independent of the AI."""
    opts = list(q.options.all())
    for text in ((q.text_en or ""), (q.text_hi or "")):
        got = extract_expression(text)
        if got:
            try:
                v = safe_eval(got[0])
            except ValueError:
                continue
            labels = matching_options(v, opts)
            return {"expression": got[0], "value": fmt(v), "kind": got[1], "source": "question", "option": labels[0] if len(labels) == 1 else None,
                    "matches": labels}
    if ai_expression:
        try:
            v = safe_eval(_clean(ai_expression))
        except ValueError:
            return None
        labels = matching_options(v, opts)
        return {"expression": ai_expression[:200], "value": fmt(v), "kind": "ai_expression", "source": "ai",
                "option": labels[0] if len(labels) == 1 else None, "matches": labels}
    return None
