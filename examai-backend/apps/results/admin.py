from django.contrib import admin

from .models import QuestionResult, TestResult


class QRInline(admin.TabularInline):
    model = QuestionResult
    extra = 0
    can_delete = False
    readonly_fields = [f.name for f in QuestionResult._meta.fields]

    def has_add_permission(self, request, obj=None): return False


@admin.register(TestResult)
class TestResultAdmin(admin.ModelAdmin):
    list_display = ["test", "user", "score", "max_score", "percentage", "created_at"]
    readonly_fields = [f.name for f in TestResult._meta.fields]
    inlines = [QRInline]

    def has_add_permission(self, request): return False
