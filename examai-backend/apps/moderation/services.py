from django.db import transaction
from django.utils import timezone

from apps.core.exceptions import Conflict, DomainError, Forbidden
from apps.core.permissions import REVIEW_PAPERS, REVIEW_REPORTS, has_perm, is_full_admin
from apps.core.services import log_admin_action
from apps.notifications.models import Notification
from apps.notifications.services import notify
from apps.question_papers.models import UploadedPaper
from apps.questions.models import Question
from apps.test_series.models import TestSeries
from apps.test_series.services import tests_visible_to

from .models import ModerationHistory, UserReport

T = UserReport.TargetType


def resolve_target(user, target_type, target_id):
    """The reporter must be able to SEE the thing they report (no probing for private objects)."""
    if target_type == T.TEST:
        return tests_visible_to(user).filter(pk=target_id).first()
    if target_type in (T.QUESTION, T.ANSWER):
        from apps.test_series.services import selectable_questions
        from apps.results.models import QuestionResult
        q = Question.objects.filter(pk=target_id).first()
        if q is None:
            return None
        from apps.test_series.models import TestQuestion
        seen = (selectable_questions(user).filter(pk=q.pk).exists() or q.created_by_id == user.pk
                or QuestionResult.objects.filter(result__user=user, question=q).exists()
                or TestQuestion.objects.filter(question=q, test__in=tests_visible_to(user)).exists())
        return q if seen else None
    if target_type == T.PAPER:
        return UploadedPaper.objects.filter(pk=target_id, publication_status="published").first() or \
            UploadedPaper.objects.filter(pk=target_id, uploaded_by=user).first()
    return True


def create_report(user, *, target_type, target_id, reason, details=""):
    if resolve_target(user, target_type, target_id) in (None, False):
        from rest_framework.exceptions import NotFound
        raise NotFound("The reported item was not found.")
    if reason == UserReport.Reason.OTHER and not details.strip():
        raise DomainError("Please describe the problem.", "details_required")
    from django.db import IntegrityError
    try:
        with transaction.atomic():
            return UserReport.objects.create(reporter=user, target_type=target_type, target_id=target_id, reason=reason, details=details)
    except IntegrityError:
        raise Conflict("You already have an open report for this item.", "duplicate_report")


@transaction.atomic
def update_report(report, actor, *, status, note=""):
    if not has_perm(actor, REVIEW_REPORTS):
        raise Forbidden("You cannot review reports.")
    report = UserReport.objects.select_for_update().get(pk=report.pk)
    if report.status in (UserReport.Status.RESOLVED, UserReport.Status.DISMISSED):
        raise Conflict("This report is already closed.", "report_closed")
    if status in (UserReport.Status.RESOLVED, UserReport.Status.DISMISSED) and not note.strip():
        raise DomainError("A note is required to close a report.", "note_required")
    ModerationHistory.objects.create(report=report, actor=actor, from_status=report.status, to_status=status, note=note)
    report.status, report.resolution_note, report.handled_by, report.handled_at = status, note or report.resolution_note, actor, timezone.now()
    report.save()
    log_admin_action(actor, f"report_{status}", "report", report.pk, {"target": f"{report.target_type}:{report.target_id}"})
    if status in (UserReport.Status.RESOLVED, UserReport.Status.DISMISSED):
        notify(report.reporter, Notification.Type.REPORT_UPDATE, f"Your report was {status}", note, {"report": str(report.pk)})
    return report


@transaction.atomic
def review_paper(paper, actor, *, approve, note=""):
    """Makes a paper's questions available to every student (publication), or rejects the request."""
    if not has_perm(actor, REVIEW_PAPERS):
        raise Forbidden("You cannot review papers.")
    paper = UploadedPaper.objects.select_for_update().get(pk=paper.pk)
    P = UploadedPaper.Publication
    if paper.status not in (UploadedPaper.Status.AWAITING_VERIFICATION, UploadedPaper.Status.APPROVED, UploadedPaper.Status.PUBLISHED):
        raise Conflict("The paper has not finished processing.", "paper_not_ready")
    if paper.publication_status == P.PUBLISHED and approve:
        raise Conflict("The paper is already published.", "already_published")
    if not approve and not note.strip():
        raise DomainError("A reason is required when rejecting a paper.", "reason_required")
    if approve and not paper.questions.exists():
        raise DomainError("The paper has no questions.", "no_questions")
    paper.publication_status = P.PUBLISHED if approve else P.REJECTED
    if approve:
        paper.status = UploadedPaper.Status.PUBLISHED
    paper.save()
    log_admin_action(actor, "approve_paper" if approve else "reject_paper", "paper", paper.pk, {"note": note})
    notify(paper.uploaded_by, Notification.Type.SYSTEM, f"Your paper was {'approved' if approve else 'rejected'}", note, {"paper": str(paper.pk)})
    return paper


def set_user_state(actor, target, *, status=None, role=None, moderator_permissions=None):
    from apps.accounts.models import User
    from apps.core.permissions import ALL_PERMISSIONS
    if target.pk == actor.pk:
        raise DomainError("You cannot change your own role or status.", "self_change")
    if target.role == User.Role.SUPERUSER and actor.role != User.Role.SUPERUSER:
        raise Forbidden("Only a superuser can change a superuser.")
    if role is not None:
        if actor.role != User.Role.SUPERUSER and role in (User.Role.ADMINISTRATOR, User.Role.SUPERUSER):
            raise Forbidden("Only a superuser can grant administrator rights.")
        target.role = role
    if moderator_permissions is not None:
        bad = set(moderator_permissions) - ALL_PERMISSIONS
        if bad:
            raise DomainError(f"Unknown permission(s): {sorted(bad)}", "unknown_permission")
        target.moderator_permissions = sorted(set(moderator_permissions))
    if target.role != User.Role.MODERATOR:
        target.moderator_permissions = []
    if status is not None:
        target.status = status
    target.save()
    if status in (User.Status.SUSPENDED, User.Status.DEACTIVATED):
        from apps.accounts.services import blacklist_all_tokens
        blacklist_all_tokens(target)
    log_admin_action(actor, "update_user", "user", target.pk, {"status": status, "role": role, "permissions": moderator_permissions})
    return target


def delete_user(actor, target, confirm_username):
    """Permanently delete an account and its private data. Needs the typed username as confirmation."""
    from django.db.models import ProtectedError

    from apps.accounts.models import User
    from apps.question_papers.services import delete_paper
    if target.pk == actor.pk:
        raise DomainError("You cannot delete your own account here.", "self_change")
    if target.role in (User.Role.SUPERUSER, User.Role.ADMINISTRATOR) and actor.role != User.Role.SUPERUSER:
        raise Forbidden("Only a superuser can delete an administrator.")
    if target.role == User.Role.SUPERUSER and User.objects.filter(role=User.Role.SUPERUSER).count() <= 1:
        raise Conflict("The last superuser cannot be deleted.", "last_superuser")
    if (confirm_username or "").strip().lower() != target.username.lower():
        raise DomainError("Type the account's username to confirm deletion.", "confirmation_required")
    snapshot = {"username": target.username, "phone": target.phone, "role": target.role}
    try:
        with transaction.atomic():
            for paper in list(target.papers.all()):
                delete_paper(paper, actor)                    # also removes stored files
            target.delete()
    except ProtectedError:
        raise Conflict("This user's content is used by other people's tests or results. Deactivate the account instead.",
                       "protected")
    log_admin_action(actor, "delete_user", "user", target.pk, snapshot)


def user_overview(user):
    """Everything an administrator needs to review one account."""
    from apps.results.models import TestResult
    from apps.test_attempts.models import TestAttempt
    papers = list(user.papers.order_by("-created_at").values("id", "title", "status", "questions_found", "created_at")[:50])
    results = list(TestResult.objects.filter(user=user).order_by("-created_at")
                   .values("id", "attempt_id", "test_id", "test__title", "score", "max_score", "percentage", "created_at")[:50])
    return {
        "counts": {"papers": user.papers.count(), "tests_created": user.tests.count(),
                   "attempts": TestAttempt.objects.filter(user=user).count(), "results": TestResult.objects.filter(user=user).count(),
                   "saved_questions": user.saved_questions.count(), "wrong_answers": user.wrong_answers.count()},
        "papers": papers,
        "results": results,
        "recent_logins": list(user.login_events.values("success", "ip_address", "user_agent", "created_at")[:20]),
    }
