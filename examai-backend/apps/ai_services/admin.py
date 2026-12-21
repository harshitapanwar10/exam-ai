from django.contrib import admin

from .models import AIJob, AIProcessingLog


@admin.register(AIProcessingLog)
class AILogAdmin(admin.ModelAdmin):
    list_display = ["created_at", "feature", "provider", "model", "status", "user", "latency_ms"]
    list_filter = ["feature", "provider", "status"]
    readonly_fields = [f.name for f in AIProcessingLog._meta.fields]

    def has_add_permission(self, request): return False


@admin.register(AIJob)
class AIJobAdmin(admin.ModelAdmin):
    list_display = ["created_at", "paper", "status", "processed", "total", "requested_by"]
    list_filter = ["status"]
