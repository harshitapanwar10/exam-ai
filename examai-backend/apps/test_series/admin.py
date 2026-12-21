from django.contrib import admin

from .models import TestQuestion, TestSeries


class TQInline(admin.TabularInline):
    model = TestQuestion
    extra = 0
    raw_id_fields = ["question"]


@admin.register(TestSeries)
class TestSeriesAdmin(admin.ModelAdmin):
    list_display = ["title", "created_by", "visibility", "publication_status", "question_count", "attempt_count"]
    list_filter = ["visibility", "publication_status", "kind"]
    search_fields = ["title"]
    inlines = [TQInline]
