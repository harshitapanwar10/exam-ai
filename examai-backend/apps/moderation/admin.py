from django.contrib import admin

from .models import ModerationHistory, TestFeedback, UserReport

admin.site.register(UserReport)
admin.site.register(ModerationHistory)
admin.site.register(TestFeedback)
