from django.contrib import admin

from .models import AnswerHistory, AnswerReference, CorrectAnswer, Question, QuestionOption


class OptionInline(admin.TabularInline):
    model = QuestionOption
    extra = 0


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = ["id", "paper", "question_number", "subject", "verification_status", "is_duplicate"]
    list_filter = ["verification_status", "origin", "is_duplicate", "is_incomplete"]
    search_fields = ["text_en", "text_hi"]
    inlines = [OptionInline]


@admin.register(CorrectAnswer)
class CorrectAnswerAdmin(admin.ModelAdmin):
    list_display = ["question", "correct_option", "verification_status", "answer_source"]
    list_filter = ["verification_status", "answer_source"]


admin.site.register(AnswerReference)
admin.site.register(AnswerHistory)
