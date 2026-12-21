"""Create the FIRST Super Admin from environment variables (for hosts without a shell, e.g. a Render free/starter web service).

Runs on every deploy but does nothing unless BOOTSTRAP_ADMIN_USERNAME and BOOTSTRAP_ADMIN_PASSWORD are set AND no superuser exists yet.
After the first login, change the password in the app and delete BOOTSTRAP_ADMIN_PASSWORD from the host's environment.
"""
import os

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import StudentProfile, User


class Command(BaseCommand):
    help = "Create the first Super Admin from BOOTSTRAP_ADMIN_* environment variables (no-op if one exists)."

    def handle(self, *a, **o):
        username = os.environ.get("BOOTSTRAP_ADMIN_USERNAME", "").strip()
        password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")
        if not username or not password:
            self.stdout.write("bootstrap_admin: BOOTSTRAP_ADMIN_USERNAME/PASSWORD not set - skipped.")
            return
        if User.objects.filter(role=User.Role.SUPERUSER).exists():
            self.stdout.write("bootstrap_admin: a Super Admin already exists - skipped (you can remove BOOTSTRAP_ADMIN_PASSWORD now).")
            return
        email = os.environ.get("BOOTSTRAP_ADMIN_EMAIL", "").strip() or f"{username}@admin.invalid"
        try:
            validate_password(password)
        except ValidationError as e:
            raise CommandError("BOOTSTRAP_ADMIN_PASSWORD is too weak: " + " ".join(e.messages))
        if len(password) < 12:
            raise CommandError("BOOTSTRAP_ADMIN_PASSWORD must be at least 12 characters.")
        if User.objects.filter(username__iexact=username).exists():
            raise CommandError(f"username '{username}' is already taken by a normal account; choose another BOOTSTRAP_ADMIN_USERNAME.")
        phone = os.environ.get("BOOTSTRAP_ADMIN_PHONE", "").strip() or None
        if phone:
            from apps.accounts.otp import normalize_phone
            phone = normalize_phone(phone)
        u = User.objects.create_user(username=username, email=email, password=password,
                                     full_name=os.environ.get("BOOTSTRAP_ADMIN_NAME", "Super Admin"), role=User.Role.SUPERUSER,
                                     is_staff=True, is_superuser=True, email_verified=True, phone=phone, phone_verified=bool(phone))
        StudentProfile.objects.get_or_create(user=u)
        self.stdout.write(self.style.SUCCESS(f"bootstrap_admin: Super Admin '{username}' created. Log in, then remove BOOTSTRAP_ADMIN_PASSWORD from the environment."))
