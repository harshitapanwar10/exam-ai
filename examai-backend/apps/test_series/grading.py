"""The ONE place that decides whether a question can be graded, and with which answer.

A question is 'gradable' only when it has a chosen option and the answer is not disputed / unresolved.
  * trusted (source supported / officially verified / corrected)  -> always gradable
  * AI-suggested                                                   -> gradable only if the test allows unverified answers
  * needs manual verification / disputed / no answer              -> void (nobody gains or loses marks)
"""
from apps.questions.models import CorrectAnswer

Status = CorrectAnswer.Status


def usable_answer(question, allow_unverified: bool):
    """-> CorrectAnswer or None."""
    ans = getattr(question, "answer", None)
    if ans is None or not ans.correct_option:
        return None
    if ans.verification_status in ans.TRUSTED:
        return ans
    if ans.verification_status in (Status.AI_SUGGESTED, Status.AI_AGREEMENT) and allow_unverified:
        return ans
    return None


def basis_of(answer) -> str:
    return "none" if answer is None else ("verified" if answer.verification_status in answer.TRUSTED else "unverified")
