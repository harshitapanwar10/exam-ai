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
if not (SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY):
    _problems.append("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required in production.")
if OTP_PROVIDER != "msg91" or not (MSG91_AUTH_KEY and MSG91_TEMPLATE_ID):
    _problems.append("Production needs OTP_PROVIDER=msg91 with MSG91_AUTH_KEY and MSG91_TEMPLATE_ID.")
if not env("DATABASE_URL"):
    _problems.append("DATABASE_URL is not set on this service (it would silently fall back to localhost). Add it in Render > Environment.")
if _problems:
    raise ImproperlyConfigured(
        "EXAMAI cannot start in production until these are fixed in Render > Environment:\n  - " + "\n  - ".join(_problems)
    )

DATABASES["default"]["OPTIONS"].setdefault("sslmode", "require")  # noqa: F405
import logging as _logging  # noqa: E402

from config.env import describe_database as _describe  # noqa: E402

_logging.getLogger("examai.startup").warning("Database settings: %s", _describe(DATABASES["default"]))  # noqa: F405 - the password is never logged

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
