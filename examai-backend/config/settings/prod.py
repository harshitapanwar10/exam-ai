from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F401,F403
from .base import CORS_ALLOWED_ORIGINS, CSRF_TRUSTED_ORIGINS, MSG91_AUTH_KEY, MSG91_TEMPLATE_ID, OTP_PROVIDER, ALLOWED_HOSTS, SECRET_KEY, STORAGE_BACKEND, SUPABASE_SERVICE_ROLE_KEY, SUPABASE_URL, env, env_bool

DEBUG = False

# Render injects the service's public host name into web services; trust it automatically.
_render_host = env("RENDER_EXTERNAL_HOSTNAME", "")
if _render_host:
    if not env("DJANGO_ALLOWED_HOSTS"):
        ALLOWED_HOSTS[:] = []
    if _render_host not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(_render_host)
    if f"https://{_render_host}" not in CSRF_TRUSTED_ORIGINS:
        CSRF_TRUSTED_ORIGINS.append(f"https://{_render_host}")

# Collect EVERY problem so one failed deploy shows the whole to-do list (values are never printed).
_problems = []
if SECRET_KEY.startswith("insecure") or len(SECRET_KEY) < 40:
    _problems.append(
        "DJANGO_SECRET_KEY is missing or too short. It must be at least 40 random letters/numbers with no spaces. "
        "To make one on Windows run: python -c \"import secrets;print(secrets.token_urlsafe(50))\" "
        "and paste the result into Render > Environment. Never share it with anyone."
    )
if not ALLOWED_HOSTS or ALLOWED_HOSTS == ["localhost", "127.0.0.1"]:
    _problems.append("Set DJANGO_ALLOWED_HOSTS in production.")
if not env("CORS_ALLOWED_ORIGINS") or "*" in CORS_ALLOWED_ORIGINS:
    _problems.append("Set CORS_ALLOWED_ORIGINS to the exact website address(es) in production (never '*').")
if STORAGE_BACKEND != "supabase":
    _problems.append("Production must use Supabase Storage (STORAGE_BACKEND=supabase); local disk is not permanent.")
if not env("OTP_PROVIDER"):
    OTP_PROVIDER = "msg91"            # the real SMS provider; without keys, sending a code fails with a clear message
if OTP_PROVIDER not in ("msg91", "demo"):
    _problems.append("OTP_PROVIDER must be msg91 (real SMS) or demo (free, no SMS, code shown on screen) in production.")
if not env("DATABASE_URL"):
    _problems.append("DATABASE_URL is not set on this service (it would silently fall back to localhost). Add it in Render > Environment.")
from config.env import supabase_pooler_user_problem as _pooler_check  # noqa: E402

_fixed_user, _pooler_msg = _pooler_check(DATABASES["default"], SUPABASE_URL)  # noqa: F405
if _fixed_user is None and _pooler_msg:
    _problems.append(_pooler_msg)
if _problems:
    raise ImproperlyConfigured(
        "EXAMAI cannot start in production until these are fixed in Render > Environment:\n  - " + "\n  - ".join(_problems)
    )

if _fixed_user:
    DATABASES["default"]["USER"] = _fixed_user  # noqa: F405 - same login Supabase requires on its pooler; the password is unchanged
DATABASES["default"]["OPTIONS"].setdefault("sslmode", "require")  # noqa: F405

if not env("PROCESS_IN_BACKGROUND_THREAD"):
    PROCESS_IN_BACKGROUND_THREAD = True     # production: never hold a web request open for minutes of OCR

# Redis is optional: without REDIS_URL the cache lives in each web process (fine for one small service).
if not env("REDIS_URL"):
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "examai"}}  # noqa: F405
import logging as _logging  # noqa: E402

from config.env import describe_database as _describe  # noqa: E402

_startup = _logging.getLogger("examai.startup")
if _fixed_user:
    _startup.warning(_pooler_msg)
_startup.warning("Database settings: %s", _describe(DATABASES["default"]))  # noqa: F405 - the password is never logged
if OTP_PROVIDER == "demo":
    _startup.warning("OTP DEMO MODE is ON (OTP_PROVIDER=demo): no SMS is sent and the code is shown on screen. Not real phone verification.")
elif not (MSG91_AUTH_KEY and MSG91_TEMPLATE_ID):
    _startup.warning("SMS not configured (MSG91_AUTH_KEY / MSG91_TEMPLATE_ID): the website runs, but new users cannot register yet.")
if not (SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY):
    _startup.warning("Storage not configured (SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY): the website runs, but uploading papers will fail.")
if not env("REDIS_URL"):
    _startup.warning("REDIS_URL not set: using a per-process cache. Background jobs run inside the web request (no worker needed).")

SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", True)
SECURE_REDIRECT_EXEMPT = [r"^api/v1/health/$"]      # the platform health check must not be redirected
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
