from django.contrib import admin

from .models import StudentResponse, TestAttempt


@admin.register(TestAttempt)
class TestAttemptAdmin(admin.ModelAdmin):
    list_display = ["test", "user", "attempt_number", "status", "started_at", "submitted_at"]
    list_filter = ["status"]
    raw_id_fields = ["test", "user"]
    readonly_fields = [f.name for f in TestAttempt._meta.fields]

    def has_add_permission(self, request): return False
