from django.contrib import admin

from .models import PaperFile, UploadedPaper


class PaperFileInline(admin.TabularInline):
    model = PaperFile
    extra = 0
    readonly_fields = ["storage_path", "sha256", "size"]


@admin.register(UploadedPaper)
class UploadedPaperAdmin(admin.ModelAdmin):
    list_display = ("title", "uploaded_by", "status", "publication_status", "questions_found", "created_at")
    list_filter = ("status", "publication_status", "is_previous_year", "examination")
    search_fields = ("title", "uploaded_by__email")
    readonly_fields = ("extracted_pages", "content_hash", "task_id")
    inlines = [PaperFileInline]
