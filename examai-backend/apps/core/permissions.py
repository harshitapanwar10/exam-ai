"""Role-based access control.

Roles: student < moderator < administrator < superuser.
Administrators/superusers hold every permission. Moderators hold ONLY the permission codes
stored on their own account (``User.moderator_permissions``), so staff can be scoped precisely.
"""
from rest_framework.permissions import BasePermission

# permission codes
REVIEW_PAPERS = "review_papers"
EDIT_QUESTIONS = "edit_questions"
VERIFY_ANSWERS = "verify_answers"
REVIEW_REPORTS = "review_reports"
MODERATE_TESTS = "moderate_tests"
VIEW_AI_LOGS = "view_ai_logs"
MANAGE_TAXONOMY = "manage_taxonomy"
MANAGE_USERS = "manage_users"
VIEW_STATS = "view_stats"
MANAGE_LEADERBOARD = "manage_leaderboard"

ALL_PERMISSIONS = {REVIEW_PAPERS, EDIT_QUESTIONS, VERIFY_ANSWERS, REVIEW_REPORTS, MODERATE_TESTS,
                   VIEW_AI_LOGS, MANAGE_TAXONOMY, MANAGE_USERS, VIEW_STATS, MANAGE_LEADERBOARD}
DEFAULT_MODERATOR_PERMISSIONS = [REVIEW_PAPERS, EDIT_QUESTIONS, VERIFY_ANSWERS, REVIEW_REPORTS, MODERATE_TESTS]

FULL_ACCESS_ROLES = {"administrator", "superuser"}
STAFF_ROLES = FULL_ACCESS_ROLES | {"moderator"}


def has_perm(user, code: str) -> bool:
    if not user or not user.is_authenticated:
        return False
    if user.role in FULL_ACCESS_ROLES:
        return True
    if user.role == "moderator":
        return code in (user.moderator_permissions or [])
    return False


def is_staff_role(user) -> bool:
    return bool(user and user.is_authenticated and user.role in STAFF_ROLES)


def is_full_admin(user) -> bool:
    return bool(user and user.is_authenticated and user.role in FULL_ACCESS_ROLES)


def require_perm(code: str):
    """Build a DRF permission class requiring a role permission code."""
    class _Perm(BasePermission):
        message = "You do not have permission to perform this action."

        def has_permission(self, request, view):
            return has_perm(request.user, code)

    _Perm.__name__ = f"Require_{code}"
    return _Perm


class IsFullAdmin(BasePermission):
    message = "Administrator access required."

    def has_permission(self, request, view):
        return is_full_admin(request.user)


class IsStaffRole(BasePermission):
    def has_permission(self, request, view):
        return is_staff_role(request.user)
