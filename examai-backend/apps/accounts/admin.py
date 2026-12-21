from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin

from .models import StudentProfile, User


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    list_display = ("email", "username", "full_name", "role", "status", "email_verified", "date_joined", "last_login")
    list_filter = ("role", "status", "email_verified")
    search_fields = ("email", "username", "full_name")
    ordering = ("-date_joined",)
    fieldsets = DjangoUserAdmin.fieldsets + (
        ("EXAMAI", {"fields": ("full_name", "role", "status", "email_verified", "moderator_permissions")}),)
    add_fieldsets = DjangoUserAdmin.add_fieldsets + (
        (None, {"fields": ("email", "full_name", "role")}),)


@admin.register(StudentProfile)
class StudentProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "preferred_language", "preparation_status", "show_on_leaderboard")
    search_fields = ("user__email", "display_name")
