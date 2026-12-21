from rest_framework import serializers

from apps.accounts.models import User
from apps.core.models import AdminActivityLog
from apps.question_papers.models import UploadedPaper
from apps.test_series.models import TestSeries

from .models import ModerationHistory, TestFeedback, UserReport


class ReportCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = UserReport
        fields = ["id", "target_type", "target_id", "reason", "details", "status", "resolution_note", "created_at"]
        read_only_fields = ["id", "status", "resolution_note", "created_at"]
        extra_kwargs = {"details": {"max_length": 2000}}


class HistorySerializer(serializers.ModelSerializer):
    actor = serializers.StringRelatedField()

    class Meta:
        model = ModerationHistory
        fields = ["from_status", "to_status", "note", "actor", "created_at"]


class AdminReportSerializer(serializers.ModelSerializer):
    reporter = serializers.StringRelatedField()
    history = HistorySerializer(many=True, read_only=True)

    class Meta:
        model = UserReport
        fields = ["id", "reporter", "target_type", "target_id", "reason", "details", "status", "resolution_note", "handled_by",
                  "handled_at", "created_at", "history"]
        read_only_fields = fields


class ReportUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=[s for s in UserReport.Status.values if s != "open"])
    note = serializers.CharField(required=False, allow_blank=True, default="", max_length=2000)


class DecisionSerializer(serializers.Serializer):
    approve = serializers.BooleanField()
    note = serializers.CharField(required=False, allow_blank=True, default="", max_length=2000)


class FeedbackSerializer(serializers.ModelSerializer):
    author = serializers.SerializerMethodField()

    class Meta:
        model = TestFeedback
        fields = ["id", "test", "rating", "comment", "author", "created_at"]
        read_only_fields = ["id", "author", "created_at"]

    def get_author(self, o) -> str:
        from apps.leaderboards.services import display_name
        p = getattr(o.user, "profile", None)
        return "Anonymous" if p and not p.show_on_leaderboard else display_name(o.user)


class AdminUserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "username", "email", "phone", "phone_verified", "full_name", "role", "status", "email_verified",
                  "moderator_permissions", "date_joined", "last_login"]
        read_only_fields = fields


class AdminUserUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=User.Status.values, required=False)
    role = serializers.ChoiceField(choices=User.Role.values, required=False)
    moderator_permissions = serializers.ListField(child=serializers.CharField(), required=False)


class AdminPaperSerializer(serializers.ModelSerializer):
    uploaded_by = serializers.StringRelatedField()

    class Meta:
        model = UploadedPaper
        fields = ["id", "title", "uploaded_by", "status", "publication_status", "questions_found", "page_count", "exam_year",
                  "examination", "subject", "created_at"]
        read_only_fields = fields


class AdminTestSerializer(serializers.ModelSerializer):
    created_by = serializers.StringRelatedField()

    class Meta:
        model = TestSeries
        fields = ["id", "title", "created_by", "visibility", "publication_status", "question_count", "moderation_note", "created_at"]
        read_only_fields = fields


class ActivityLogSerializer(serializers.ModelSerializer):
    actor = serializers.StringRelatedField()

    class Meta:
        model = AdminActivityLog
        fields = ["id", "actor", "action", "target_type", "target_id", "details", "ip_address", "created_at"]
        read_only_fields = fields


class ExclusionSerializer(serializers.Serializer):
    user = serializers.UUIDField()
    reason = serializers.CharField(max_length=1000)


class DeleteUserSerializer(serializers.Serializer):
    confirm_username = serializers.CharField(help_text="Re-type the username of the account being deleted")


class LoginEventSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source="user.username", default=None, read_only=True)

    class Meta:
        from apps.accounts.models import LoginEvent
        model = LoginEvent
        fields = ["id", "username", "identifier", "success", "reason", "ip_address", "user_agent", "created_at"]
        read_only_fields = fields


class AdminResultSerializer(serializers.ModelSerializer):
    username = serializers.CharField(source="user.username", read_only=True)
    test_title = serializers.CharField(source="test.title", read_only=True)

    class Meta:
        from apps.results.models import TestResult
        model = TestResult
        fields = ["id", "attempt", "user", "username", "test", "test_title", "score", "max_score", "percentage",
                  "correct_count", "incorrect_count", "unanswered_count", "time_taken_seconds", "created_at"]
        read_only_fields = fields
