from django.contrib import admin

from .models import Subject, Topic


@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
    list_display = ("name", "examination", "created_at")
    list_filter = ("examination",)
    search_fields = ("name", "name_hi")


@admin.register(Topic)
class TopicAdmin(admin.ModelAdmin):
    list_display = ("name", "subject", "created_at")
    list_filter = ("subject__examination",)
    search_fields = ("name", "name_hi")
