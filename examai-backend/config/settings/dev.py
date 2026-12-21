from .base import *  # noqa: F401,F403
from .base import env

DEBUG = True
EMAIL_BACKEND = env("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
REQUIRE_EMAIL_VERIFICATION = False
STORAGE_BACKEND = env("STORAGE_BACKEND", "local")     # local disk is allowed ONLY in development
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
CELERY_TASK_ALWAYS_EAGER = env("CELERY_EAGER", "true").lower() == "true"   # run tasks inline without Redis
