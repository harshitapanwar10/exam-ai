"""Separate Admin Panel: admin-only login, role permissions on every admin endpoint, website settings, system health, password reset command."""
import io

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.accounts.models import User
from apps.core.models import SiteSettings

pytestmark = pytest.mark.django_db
PW = "Str0ng-Pass-123"


def login(client, user, **extra):
    return client.post("/api/v1/auth/login/", {"identifier": user.username, "password": PW, **extra}, format="json")


# ---------------------------------------------------------------- login
def test_admin_login_accepts_staff_and_refuses_students_without_tokens(client, student, admin_user, moderator):
    ok = login(client, admin_user, admin_only=True)
    assert ok.status_code == 200 and ok.json()["access"] and ok.json()["user"]["role"] == "administrator"
    assert login(client, moderator, admin_only=True).status_code == 200
    bad = login(client, student, admin_only=True)
    assert bad.status_code == 403 and "access" not in bad.json() and "refresh" not in bad.json()
    assert bad.json().get("code", bad.json().get("error", {}).get("code", "")) in ("not_an_administrator", "") or "administrator login" in str(bad.json())
    assert login(client, student).status_code == 200                      # the normal student login is unchanged (backward compatible)
    assert login(client, admin_user).status_code == 200                   # ... and admins may still use it
    assert client.post("/api/v1/auth/login/", {"identifier": admin_user.username, "password": "wrong-password-1", "admin_only": True}, format="json").status_code == 401


# ---------------------------------------------------------------- permissions
ADMIN_GETS = ["/api/v1/admin/users/", "/api/v1/admin/papers/", "/api/v1/admin/tests/", "/api/v1/admin/results/", "/api/v1/admin/activity-logs/",
              "/api/v1/admin/stats/", "/api/v1/admin/site-settings/", "/api/v1/admin/system/", "/api/v1/ai/engine/"]


@pytest.mark.parametrize("url", ADMIN_GETS)
def test_admin_endpoints_are_closed_to_anonymous_and_students(client, auth, student, url):
    assert client.get(url).status_code == 401
    assert auth(student).get(url).status_code == 403


@pytest.mark.parametrize("url", ["/api/v1/admin/site-settings/", "/api/v1/admin/system/", "/api/v1/ai/engine/"])
def test_full_admin_only_screens_refuse_moderators(auth, moderator, admin_user, url):
    assert auth(moderator).get(url).status_code == 403
    assert auth(admin_user).get(url).status_code == 200


def test_students_cannot_change_site_settings_or_engine(auth, student):
    c = auth(student)
    assert c.patch("/api/v1/admin/site-settings/", {"registration_open": False}, format="json").status_code == 403
    assert c.patch("/api/v1/ai/engine/", {"default_mode": "fast"}, format="json").status_code == 403
    assert not SiteSettings.get().announcement and SiteSettings.get().registration_open


# ---------------------------------------------------------------- website settings
def test_site_info_is_public_and_admin_can_change_it_and_it_is_logged(client, auth, admin_user):
    pub = client.get("/api/v1/site/").json()
    assert pub == {"registration_open": True, "announcement": "", "free_for_students": True}
    r = auth(admin_user).patch("/api/v1/admin/site-settings/", {"announcement": "  Mock test on Sunday  ", "registration_open": False}, format="json")
    assert r.status_code == 200 and r.json()["announcement"] == "Mock test on Sunday"
    assert client.get("/api/v1/site/").json()["registration_open"] is False
    from apps.core.models import AdminActivityLog
    assert AdminActivityLog.objects.filter(action="site_settings_changed", actor=admin_user).exists()
    assert auth(admin_user).patch("/api/v1/admin/site-settings/", {"announcement": "x" * 301}, format="json").status_code == 400


def test_closing_registration_blocks_sign_up_but_not_login(client, student):
    s = SiteSettings.get()
    s.registration_open = False
    s.save()
    r = client.post("/api/v1/auth/register/otp/send/", {"phone": "+919876543210"}, format="json")
    assert r.status_code == 403 and "paused" in str(r.json())
    r2 = client.post("/api/v1/auth/register/", {"verification_token": "t", "username": "newone", "full_name": "N", "password": PW, "password_confirm": PW}, format="json")
    assert r2.status_code in (400, 403)
    assert login(client, student).status_code == 200


# ---------------------------------------------------------------- system health
def test_system_health_shows_status_and_never_secrets(auth, admin_user, student, settings):
    settings.SUPABASE_SERVICE_ROLE_KEY, settings.AI_API_KEY = "SUPER-SECRET-SERVICE-KEY", "SECRET-AI-KEY-123"
    d = auth(admin_user).get("/api/v1/admin/system/")
    body = d.content.decode()
    assert d.status_code == 200 and "SECRET" not in body and settings.SECRET_KEY not in body
    j = d.json()
    assert j["database"]["ok"] is True and j["pending_migrations"] == 0 and j["free_only_mode"] is True and j["free_only_locked_by_server"] is True
    assert j["counts"]["users_by_role"]["student"] == 1 and j["optional_services"]["ai_key"] is True


# ---------------------------------------------------------------- admin password setup/reset (env based, no shell needed)
def run(monkeypatch, **env):
    for k in ("BOOTSTRAP_ADMIN_USERNAME", "BOOTSTRAP_ADMIN_PASSWORD", "BOOTSTRAP_ADMIN_RESET_PASSWORD", "BOOTSTRAP_ADMIN_EMAIL"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    out = io.StringIO()
    call_command("bootstrap_admin", stdout=out)
    return out.getvalue()


def test_bootstrap_creates_the_first_super_admin_only_when_none_exists(monkeypatch):
    out = run(monkeypatch, BOOTSTRAP_ADMIN_USERNAME="owner", BOOTSTRAP_ADMIN_PASSWORD="A-Long-Secret-Pass-1")
    u = User.objects.get(username="owner")
    assert "created" in out and u.role == "superuser" and u.check_password("A-Long-Secret-Pass-1") and "A-Long-Secret-Pass-1" not in out
    out = run(monkeypatch, BOOTSTRAP_ADMIN_USERNAME="second", BOOTSTRAP_ADMIN_PASSWORD="Another-Long-Pass-22")
    assert "already exists" in out and not User.objects.filter(username="second").exists()


def test_reset_sets_a_new_password_for_an_existing_admin_and_changes_nothing_else(monkeypatch, make_user, student):
    adm = make_user("superuser", username="owner", is_staff=True, is_superuser=True)
    before = User.objects.count()
    out = run(monkeypatch, BOOTSTRAP_ADMIN_USERNAME="owner", BOOTSTRAP_ADMIN_PASSWORD="Brand-New-Secret-77", BOOTSTRAP_ADMIN_RESET_PASSWORD="yes")
    adm.refresh_from_db()
    assert "was reset" in out and "Brand-New-Secret-77" not in out
    assert adm.check_password("Brand-New-Secret-77") and not adm.check_password(PW) and adm.role == "superuser"
    assert User.objects.count() == before and User.objects.filter(pk=student.pk).exists()


def test_reset_refuses_students_unknown_names_and_weak_passwords(monkeypatch, make_user, student):
    make_user("superuser", username="owner", is_staff=True, is_superuser=True)
    with pytest.raises(CommandError):
        run(monkeypatch, BOOTSTRAP_ADMIN_USERNAME=student.username, BOOTSTRAP_ADMIN_PASSWORD="Brand-New-Secret-77", BOOTSTRAP_ADMIN_RESET_PASSWORD="yes")
    with pytest.raises(CommandError):
        run(monkeypatch, BOOTSTRAP_ADMIN_USERNAME="nobody", BOOTSTRAP_ADMIN_PASSWORD="Brand-New-Secret-77", BOOTSTRAP_ADMIN_RESET_PASSWORD="yes")
    with pytest.raises(CommandError):
        run(monkeypatch, BOOTSTRAP_ADMIN_USERNAME="owner", BOOTSTRAP_ADMIN_PASSWORD="short", BOOTSTRAP_ADMIN_RESET_PASSWORD="yes")
    student.refresh_from_db()
    assert student.check_password(PW)                                     # the student's password was never touched
    out = run(monkeypatch, BOOTSTRAP_ADMIN_USERNAME="owner", BOOTSTRAP_ADMIN_PASSWORD="Brand-New-Secret-77")        # no reset flag -> no change
    assert "already exists" in out and User.objects.get(username="owner").check_password(PW)
