from django.contrib import admin

from .models import Examination


@admin.register(Examination)
class ExaminationAdmin(admin.ModelAdmin):
    list_display = ("name", "authority", "status", "created_at")
    list_filter = ("status",)
    search_fields = ("name", "authority")
