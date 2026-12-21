from .base import *  # noqa: F401,F403
from .base import database_from_url, env

# Tests run against a REAL PostgreSQL (same engine as Supabase). SQLite is never used.
DATABASES = {"default": database_from_url(env("DATABASE_URL", "postgresql://postgres@localhost:5545/examai"))}
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]   # speed only; prod uses PBKDF2
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = False
CELERY_BROKER_URL = "memory://"
CELERY_RESULT_BACKEND = "cache+memory://"
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
STORAGE_BACKEND = "memory"
REQUIRE_EMAIL_VERIFICATION = False
SECRET_KEY = "test-secret-key-not-for-production-0123456789"
TESTING = True
OTP_PROVIDER = "memory"
