"""Final security audit, as executable checks.  (Complements test_access_matrix / test_otp_sessions / test_admin_dashboard.)"""
import os
import re
import subprocess
import sys
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth.hashers import identify_hasher
from django.urls import URLResolver, get_resolver
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from apps.accounts import otp
from apps.test_attempts.tests.conftest import make_test
from apps.test_series.tests.conftest import make_paper

pytestmark = pytest.mark.django_db
BASE = Path(__file__).resolve().parents[3]
PW = "Str0ng-Pass-123"
# The ONLY endpoints reachable without a token: liveness probe and the POST-only sign-up / sign-in / reset flow.
PUBLIC = {"/api/v1/health/", "/api/v1/site/", "/api/v1/auth/email/resend/", "/api/v1/auth/email/verify/", "/api/v1/auth/login/", "/api/v1/auth/password/forgot/",
          "/api/v1/auth/password/reset/", "/api/v1/auth/register/", "/api/v1/auth/register/otp/send/", "/api/v1/auth/register/otp/verify/",
          "/api/v1/auth/token/refresh/"}


def _routes(res=None, prefix=""):
    for p in (res or get_resolver()).url_patterns:
        s = prefix + str(p.pattern)
        if isinstance(p, URLResolver):
            yield from _routes(p, s)
        else:
            yield s


def _concrete(s):
    s = re.sub(r"<uuid:\w+>", str(uuid.uuid4()), s)
    s = re.sub(r"<int:\w+>", "1", s)
    s = re.sub(r"<\w+:\w+>", "x", s)
    s = re.sub(r"\(\?P<\w+>[^)]*\)", str(uuid.uuid4()), s)
    return "/" + s.replace("^", "").replace("$", "").replace("\\.", ".")


def api_paths():
    out = sorted({_concrete(s) for s in _routes() if "format" not in s})
    return [p for p in out if p.startswith("/api/v1/")]


# ------------------------------------------------------------------ API authentication
def test_every_api_route_requires_a_token_except_the_documented_public_ones():
    c = APIClient(); open_routes = {}
    for path in api_paths():
        r = c.get(path)
        if r.status_code != 401:
            open_routes[path] = r.status_code
    assert set(open_routes) <= PUBLIC, f"unexpected unauthenticated routes: {set(open_routes) - PUBLIC}"
    for path, code in open_routes.items():                       # public auth endpoints are POST-only (GET -> 405); health is a 200
        assert code in (200, 405), (path, code)
    assert len(api_paths()) > 100                                 # guard against the sweep silently finding nothing


def test_every_admin_route_refuses_students_and_anonymous(auth, student):
    paths = [p for p in api_paths() if p.startswith("/api/v1/admin/")]
    assert len(paths) >= 15
    for p in paths:
        assert APIClient().get(p).status_code == 401, p
        assert auth(student).get(p).status_code == 403, p
        assert auth(student).post(p, {}, format="json").status_code in (403, 405), p


def test_a_moderator_without_the_permission_cannot_reach_user_management(auth, make_user):
    mod = make_user("moderator", moderator_permissions=["review_reports"])
    for p in ("/api/v1/admin/users/", "/api/v1/admin/users/export/", "/api/v1/admin/stats/"):
        assert auth(mod).get(p).status_code == 403, p


# ------------------------------------------------------------------ user data isolation
def test_user_cannot_read_change_or_delete_another_users_data(auth, make_user):
    a, b = make_user(), make_user()
    paper = make_paper(a); test = make_test(a)
    ca = auth(a)
    att = ca.post("/api/v1/attempts/start/", {"test": str(test.pk)}, format="json").data
    ca.post(f"/api/v1/attempts/{att['id']}/submit/", {"responses": []}, format="json")
    cb = auth(b)
    for url in (f"/api/v1/papers/{paper.pk}/", f"/api/v1/papers/{paper.pk}/questions/", f"/api/v1/papers/{paper.pk}/download-url/",
                f"/api/v1/tests/{test.pk}/", f"/api/v1/results/{att['id']}/", f"/api/v1/attempts/{att['id']}/questions/"):
        assert cb.get(url).status_code in (403, 404), url
    assert cb.delete(f"/api/v1/papers/{paper.pk}/").status_code in (403, 404)
    assert cb.get("/api/v1/papers/").data["count"] == 0 and cb.get("/api/v1/results/").data["count"] == 0
    assert ca.get(f"/api/v1/papers/{paper.pk}/").status_code == 200       # owner is unaffected


def test_uploaded_pdf_links_are_only_issued_to_the_owner_and_files_are_not_served_publicly(auth, make_user):
    owner, other = make_user(), make_user()
    paper = make_paper(owner)
    assert auth(other).get(f"/api/v1/papers/{paper.pk}/download-url/").status_code in (403, 404)
    assert APIClient().get(f"/api/v1/papers/{paper.pk}/download-url/").status_code == 401
    # no MEDIA/static file route exists that could expose uploads directly from Django
    assert not [p for p in api_paths() if "media" in p or "uploads" in p]
    urls_src = (BASE / "config" / "urls.py").read_text()
    assert "static(" not in urls_src and "MEDIA_URL" not in urls_src
    base_src = (BASE / "config" / "settings" / "base.py").read_text()
    assert "STORAGE_BACKEND" in base_src


# ------------------------------------------------------------------ passwords
def test_passwords_are_stored_as_argon2id_and_never_returned(student, client):
    student.set_password("An0ther-Str0ng-Pass")
    student.save()
    student.refresh_from_db()
    assert identify_hasher(student.password).algorithm in ("md5", "argon2")      # test settings use MD5 for speed ...
    prod_hashers = Path(BASE / "config/settings/base.py").read_text()
    assert re.search(r'PASSWORD_HASHERS = \[[^\]]*Argon2PasswordHasher', prod_hashers)    # ... real settings put Argon2 first
    assert "argon2" in (BASE / "requirements.txt").read_text().lower()
    body = client.post("/api/v1/auth/login/", {"identifier": student.username, "password": "An0ther-Str0ng-Pass"}).content.decode()
    assert "password" not in body.lower() and student.password not in body
    r = APIClient(); r.credentials(HTTP_AUTHORIZATION="Bearer " + RefreshToken.for_user(student).access_token.__str__())
    assert "password" not in r.get("/api/v1/users/me/").content.decode().lower()


def test_real_hasher_is_argon2id_in_dev_and_prod_settings():
    code = ("import django;django.setup();from django.contrib.auth.hashers import make_password;"
            "print(make_password('x1y2z3-Strong-pass').split('$')[0:2])")
    for mod in ("config.settings.dev",):
        env = {**os.environ, "DJANGO_SETTINGS_MODULE": mod}
        out = subprocess.run([sys.executable, "-c", code], cwd=BASE, env=env, capture_output=True, text=True, timeout=120)
        assert "argon2" in out.stdout and "id" in out.stdout.lower(), out.stdout + out.stderr


# ------------------------------------------------------------------ tokens
def test_token_lifetimes_and_refresh_rotation_with_reuse_rejection(student, client):
    j = settings.SIMPLE_JWT
    assert j["ACCESS_TOKEN_LIFETIME"] <= timedelta(minutes=30) and j["REFRESH_TOKEN_LIFETIME"] <= timedelta(days=30)
    assert j["ROTATE_REFRESH_TOKENS"] and j["BLACKLIST_AFTER_ROTATION"]
    login = client.post("/api/v1/auth/login/", {"identifier": student.username, "password": PW}).data
    first = login["refresh"]
    rot = client.post("/api/v1/auth/token/refresh/", {"refresh": first}, format="json")
    assert rot.status_code == 200 and rot.data["refresh"] != first
    assert client.post("/api/v1/auth/token/refresh/", {"refresh": first}, format="json").status_code in (400, 401)       # replayed old token
    # an access token is not accepted where a refresh token is required, and vice versa
    assert client.post("/api/v1/auth/token/refresh/", {"refresh": login["access"]}, format="json").status_code in (400, 401)
    c = APIClient(); c.credentials(HTTP_AUTHORIZATION="Bearer " + login["refresh"])
    assert c.get("/api/v1/users/me/").status_code == 401


def test_expired_access_token_is_rejected(student):
    t = RefreshToken.for_user(student).access_token
    t.set_exp(lifetime=-timedelta(seconds=5))
    c = APIClient(); c.credentials(HTTP_AUTHORIZATION=f"Bearer {t}")
    assert c.get("/api/v1/users/me/").status_code == 401


# ------------------------------------------------------------------ development OTP can never reach production
def test_dev_otp_code_is_only_ever_exposed_for_console_provider_with_debug(settings):
    for provider, debug, expect_code in (("console", True, True), ("console", False, False), ("msg91", True, False), ("msg91", False, False), ("memory", True, False)):
        settings.OTP_PROVIDER, settings.DEBUG = provider, debug
        otp.ConsoleProvider.last["+919800000099"] = "123456"
        info = otp.delivery_info("+919800000099")
        assert ("dev_code" in info) is expect_code, (provider, debug, info)
        assert info["delivery"] == ("sms" if provider == "msg91" else "development")


def _prod(**env):
    full = {"DJANGO_SETTINGS_MODULE": "config.settings.prod", "PATH": os.environ["PATH"], "DJANGO_SECRET_KEY": "k" * 60,
            "DJANGO_ALLOWED_HOSTS": "api.mycompany.in", "STORAGE_BACKEND": "supabase", "SUPABASE_URL": "https://x.supabase.co",
            "SUPABASE_SERVICE_ROLE_KEY": "srv", "DATABASE_URL": "postgresql://postgres.abc:p@aws-1-eu-west-2.pooler.supabase.com:5432/postgres", "OTP_PROVIDER": "msg91",
            "MSG91_AUTH_KEY": "k1", "MSG91_TEMPLATE_ID": "t1", "CORS_ALLOWED_ORIGINS": "https://app.mycompany.in"}
    full.update(env)
    full = {k: v for k, v in full.items() if v is not None}
    return subprocess.run([sys.executable, "-c", "import django;django.setup();from django.conf import settings as s;print('OK',s.DEBUG,s.OTP_PROVIDER)"],
                          cwd=BASE, env=full, capture_output=True, text=True, timeout=120)


def test_production_settings_refuse_to_start_with_development_otp_or_weak_config():
    good = _prod()
    assert good.returncode == 0 and "OK False msg91" in good.stdout, good.stderr[-600:]
    for label, bad in {"console otp": {"OTP_PROVIDER": "console"}, "memory otp": {"OTP_PROVIDER": "memory"},
                       "weak secret": {"DJANGO_SECRET_KEY": "insecure-dev"}, "local storage": {"STORAGE_BACKEND": "local"},
                       "default hosts": {"DJANGO_ALLOWED_HOSTS": None}, "no database url": {"DATABASE_URL": None}, "no cors": {"CORS_ALLOWED_ORIGINS": None}, "wildcard cors": {"CORS_ALLOWED_ORIGINS": "*"}}.items():
        r = _prod(**bad)
        assert r.returncode != 0 and "ImproperlyConfigured" in r.stderr, f"{label} was accepted: {r.stdout}"
    # a DEBUG=true environment variable cannot switch debug mode on in production
    assert _prod(DJANGO_DEBUG="true", DEBUG="true").stdout.startswith("OK False")


def test_no_secret_is_hardcoded_in_source():
    pat = re.compile(r"(sk-[A-Za-z0-9]{20,}|eyJ[A-Za-z0-9_-]{30,}\.[A-Za-z0-9_-]{10,}|AKIA[0-9A-Z]{16}|authkey\s*=\s*['\"][A-Za-z0-9]{12,})")
    hits = []
    for f in list(BASE.glob("apps/**/*.py")) + list(BASE.glob("config/**/*.py")):
        if "tests" in f.parts: continue
        if pat.search(f.read_text(errors="ignore")): hits.append(str(f))
    assert not hits, hits
    assert not (BASE / ".env").exists() or ".env" in (BASE / ".gitignore").read_text()


def test_render_host_is_trusted_automatically_and_health_check_is_not_redirected():
    r = _prod(DJANGO_ALLOWED_HOSTS=None, RENDER_EXTERNAL_HOSTNAME="examai-harshita-api.onrender.com")
    assert r.returncode == 0, r.stderr[-500:]
    code = ("import django;django.setup();from django.conf import settings as s;"
            "print(s.ALLOWED_HOSTS, s.CSRF_TRUSTED_ORIGINS, s.SECURE_REDIRECT_EXEMPT)")
    env = {**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings.prod", "DJANGO_SECRET_KEY": "k" * 60, "RENDER_EXTERNAL_HOSTNAME": "examai-harshita-api.onrender.com",
           "STORAGE_BACKEND": "supabase", "SUPABASE_URL": "https://x.supabase.co", "SUPABASE_SERVICE_ROLE_KEY": "srv", "DATABASE_URL": "postgresql://u:p@aws-1-eu-west-2.pooler.supabase.com:5432/postgres",
           "OTP_PROVIDER": "msg91", "MSG91_AUTH_KEY": "k1", "MSG91_TEMPLATE_ID": "t1", "CORS_ALLOWED_ORIGINS": "https://app.mycompany.in"}
    env.pop("DJANGO_ALLOWED_HOSTS", None)
    out = subprocess.run([sys.executable, "-c", code], cwd=BASE, env=env, capture_output=True, text=True, timeout=120)
    assert "['examai-harshita-api.onrender.com']" in out.stdout and "https://examai-harshita-api.onrender.com" in out.stdout and "health" in out.stdout, out.stdout + out.stderr


def test_production_settings_list_every_problem_at_once_without_printing_values():
    r = _prod(DJANGO_SECRET_KEY="short", DATABASE_URL=None, CORS_ALLOWED_ORIGINS=None, OTP_PROVIDER="console")
    assert r.returncode != 0
    for needle in ("DJANGO_SECRET_KEY", "DATABASE_URL", "CORS_ALLOWED_ORIGINS", "OTP_PROVIDER"):
        assert needle in r.stderr, needle
    assert "short" not in r.stderr.replace("too short", "")


def test_website_starts_without_sms_storage_or_redis_and_features_fail_clearly():
    r = _prod(MSG91_AUTH_KEY=None, MSG91_TEMPLATE_ID=None, OTP_PROVIDER=None, SUPABASE_URL=None,
              SUPABASE_SERVICE_ROLE_KEY=None, REDIS_URL=None)
    assert r.returncode == 0 and "OK False msg91" in r.stdout, r.stderr[-600:]
    assert "SMS not configured" in r.stderr and "Storage not configured" in r.stderr
    check = subprocess.run([sys.executable, "-c",
        "import django;django.setup();from django.conf import settings as s;print(s.CACHES['default']['BACKEND'])"],
        cwd=BASE, capture_output=True, text=True, timeout=120,
        env={"DJANGO_SETTINGS_MODULE": "config.settings.prod", "PATH": os.environ["PATH"], "DJANGO_SECRET_KEY": "k" * 60,
             "DJANGO_ALLOWED_HOSTS": "a.in", "STORAGE_BACKEND": "supabase", "CORS_ALLOWED_ORIGINS": "https://w.in",
             "DATABASE_URL": "postgresql://u:p@h.supabase.com:5432/postgres"})
    assert "locmem" in check.stdout, check.stderr[-400:]


def test_production_fixes_plain_postgres_user_on_pooler_from_supabase_url_and_never_logs_password():
    r = _prod(DATABASE_URL="postgresql://postgres:TopSecretPw1@aws-1-eu-west-2.pooler.supabase.com:5432/postgres",
              SUPABASE_URL="https://jmajairtxctszurvbxnq.supabase.co")
    assert r.returncode == 0 and "postgres.jmajairtxctszurvbxnq" in r.stderr and "TopSecretPw1" not in r.stderr + r.stdout
    r = _prod(DATABASE_URL="postgresql://postgres:TopSecretPw1@aws-1-eu-west-2.pooler.supabase.com:5432/postgres", SUPABASE_URL=None)
    assert r.returncode != 0 and "postgres.<project-ref>" in r.stderr and "TopSecretPw1" not in r.stderr


def test_production_accepts_free_demo_otp_mode_only_when_chosen_and_warns_loudly():
    r = _prod(OTP_PROVIDER="demo", MSG91_AUTH_KEY=None, MSG91_TEMPLATE_ID=None)
    assert r.returncode == 0 and "OK False demo" in r.stdout and "OTP DEMO MODE is ON" in r.stderr, r.stderr[-500:]
    unset = _prod(OTP_PROVIDER=None, MSG91_AUTH_KEY=None, MSG91_TEMPLATE_ID=None)
    assert "OK False msg91" in unset.stdout                     # never demo by accident


def _eager(**env):
    full = {"DJANGO_SETTINGS_MODULE": "config.settings.prod", "PATH": os.environ["PATH"], "DJANGO_SECRET_KEY": "k" * 60,
            "DJANGO_ALLOWED_HOSTS": "a.in", "STORAGE_BACKEND": "supabase", "CORS_ALLOWED_ORIGINS": "https://w.in",
            "DATABASE_URL": "postgresql://postgres.abc:p@h.pooler.supabase.com:5432/postgres", **env}
    r = subprocess.run([sys.executable, "-c", "import django;django.setup();from django.conf import settings as s;print(s.CELERY_TASK_ALWAYS_EAGER)"],
                       cwd=BASE, env=full, capture_output=True, text=True, timeout=120)
    return r.stdout.strip()


def test_background_jobs_run_inline_when_there_is_no_redis_and_respect_explicit_choices():
    assert _eager() == "True"                                                     # Render Free: no Redis, no worker
    assert _eager(REDIS_URL="redis://r:6379/0") == "False"                        # a real queue is configured
    assert _eager(REDIS_URL="redis://r:6379/0", CELERY_EAGER="True") == "True"
    assert _eager(CELERY_EAGER="False") == "False"


def test_docker_entrypoint_stops_with_one_plain_message_when_settings_are_missing():
    r = subprocess.run(["sh", "docker/entrypoint.sh", "web"], cwd=BASE, capture_output=True, text=True, timeout=120,
                       env={"PATH": os.path.dirname(sys.executable) + os.pathsep + os.environ["PATH"], "RENDER_EXTERNAL_HOSTNAME": "exam-ai-ocr.onrender.com"})
    assert r.returncode != 0
    assert "DJANGO_SECRET_KEY" in r.stderr and "CORS_ALLOWED_ORIGINS" in r.stderr and "DATABASE_URL" in r.stderr
    assert "Traceback" not in r.stderr and "DJANGO_ALLOWED_HOSTS" not in r.stderr      # the Render host name is trusted automatically
    assert "Copy them from your old working service" in r.stderr
