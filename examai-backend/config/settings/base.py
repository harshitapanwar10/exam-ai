"""Base settings shared by every environment. Secrets come ONLY from environment variables."""
from datetime import timedelta
from pathlib import Path

import os

from config.env import database_from_url, env, env_bool, env_float, env_int, env_list

BASE_DIR = Path(__file__).resolve().parent.parent.parent

SECRET_KEY = env("DJANGO_SECRET_KEY", "insecure-dev-key-change-me")
DEBUG = False
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # third party
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "django_filters",
    "corsheaders",
    "drf_spectacular",
    # project apps
    "apps.core",
    "apps.accounts",
    "apps.examinations",
    "apps.subjects",
    "apps.question_papers",
    "apps.questions",
    "apps.ai_services",
    "apps.references",
    "apps.test_series",
    "apps.test_attempts",
    "apps.results",
    "apps.analytics",
    "apps.leaderboards",
    "apps.notifications",
    "apps.moderation",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.debug",
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]},
}]

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LANGUAGE_CODE = "en"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

# ---------------------------------------------------------------- database (Supabase PostgreSQL)
DATABASES = {"default": database_from_url(
    env("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/examai"),
    ssl_require=env_bool("DB_SSL_REQUIRE", False),
    pooler=env_bool("DB_USE_POOLER", False),
)}

# ---------------------------------------------------------------- cache / celery (Redis)
REDIS_URL = env("REDIS_URL", "redis://localhost:6379/0")
CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL}}
CELERY_BROKER_URL = REDIS_URL
CELERY_RESULT_BACKEND = REDIS_URL
# No worker/Redis (e.g. Render Free)? Jobs then run inside the web request. Explicit CELERY_EAGER wins; otherwise eager only when REDIS_URL is not set.
CELERY_TASK_ALWAYS_EAGER = env_bool("CELERY_EAGER", not os.environ.get("REDIS_URL"))
# When jobs run inside the web server (no worker), finish them in a background thread so a long OCR job cannot hit the request timeout.
PROCESS_IN_BACKGROUND_THREAD = env_bool("PROCESS_IN_BACKGROUND_THREAD", False)
CELERY_BROKER_CONNECTION_TIMEOUT = 5
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = False
CELERY_BROKER_TRANSPORT_OPTIONS = {"socket_connect_timeout": 2, "max_retries": 1}
CELERY_TASK_IGNORE_RESULT = True                       # task progress lives in the database, not in Celery results
CELERY_RESULT_BACKEND_TRANSPORT_OPTIONS = {"retry_policy": {"max_retries": 1, "interval_start": 0, "interval_step": 0.2}}
CELERY_TASK_PUBLISH_RETRY_POLICY = {"max_retries": 1, "interval_start": 0, "interval_step": 0.2, "interval_max": 0.5}
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_TIME_LIMIT = env_int("CELERY_TASK_TIME_LIMIT", 60 * 30)
CELERY_TASK_SOFT_TIME_LIMIT = env_int("CELERY_TASK_SOFT_TIME_LIMIT", 60 * 25)
CELERY_TIMEZONE = "UTC"
CELERY_BEAT_SCHEDULE = {
    "auto-submit-expired-attempts": {"task": "test_attempts.auto_submit_expired", "schedule": 60.0},
}

# ---------------------------------------------------------------- DRF / JWT / docs
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["apps.accounts.authentication.ActiveUserJWTAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PAGINATION_CLASS": "apps.core.pagination.StandardPagination",
    "DEFAULT_FILTER_BACKENDS": [
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ],
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": env("THROTTLE_ANON", "60/min"),
        "user": env("THROTTLE_USER", "600/min"),
        "auth": env("THROTTLE_AUTH", "10/min"),
        "password_reset": env("THROTTLE_PASSWORD_RESET", "5/hour"),
        "upload": env("THROTTLE_UPLOAD", "20/hour"),
        "ai": env("THROTTLE_AI", "30/min"),
    },
    "EXCEPTION_HANDLER": "apps.core.exceptions.api_exception_handler",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
}
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=env_int("JWT_ACCESS_MINUTES", 15)),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=env_int("JWT_REFRESH_DAYS", 7)),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "AUTH_HEADER_TYPES": ("Bearer",),
}
SPECTACULAR_SETTINGS = {
    "TITLE": "EXAMAI API",
    "DESCRIPTION": "Backend for the EXAMAI AI-powered Rajasthan competitive examination platform.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    "SECURITY": [{"jwtAuth": []}],
    "ENUM_NAME_OVERRIDES": {n: f"config.api_enums.{n}" for n in (
        "UserRoleEnum", "UserStatusEnum", "ProfileLanguageEnum", "PaperStatusEnum", "PaperPublicationEnum", "TestPublicationEnum",
        "TestLanguageEnum", "AnswerStatusEnum", "OptionLabelEnum", "AttemptStatusEnum", "AIJobStatusEnum", "ReportStatusEnum",
        "QuestionVerificationEnum")},
}

# ---------------------------------------------------------------- CORS (never allow-all)
CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS", "http://localhost:3000,http://localhost:5173")
CORS_ALLOW_CREDENTIALS = False
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS", "")

# ---------------------------------------------------------------- email / frontend links
EMAIL_BACKEND = env("EMAIL_BACKEND", "django.core.mail.backends.smtp.EmailBackend")
EMAIL_HOST = env("EMAIL_HOST", "localhost")
EMAIL_PORT = env_int("EMAIL_PORT", 587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "EXAMAI <no-reply@examai.local>")
FRONTEND_URL = env("FRONTEND_URL", "http://localhost:3000")
REQUIRE_EMAIL_VERIFICATION = env_bool("REQUIRE_EMAIL_VERIFICATION", True)

PASSWORD_HASHERS = [      # Argon2id first; PBKDF2 stays so any pre-existing hashes still verify and get upgraded on login
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

# ---------------------------------------------------------------- mobile OTP (MSG91)
OTP_PROVIDER = env("OTP_PROVIDER", "console")            # msg91 | console (dev only)
MSG91_AUTH_KEY = env("MSG91_AUTH_KEY", "")
MSG91_TEMPLATE_ID = env("MSG91_TEMPLATE_ID", "")
OTP_LENGTH = env_int("OTP_LENGTH", 6)
OTP_TTL_SECONDS = env_int("OTP_TTL_SECONDS", 300)
OTP_RESEND_COOLDOWN_SECONDS = env_int("OTP_RESEND_COOLDOWN_SECONDS", 60)
OTP_MAX_ATTEMPTS = env_int("OTP_MAX_ATTEMPTS", 5)
OTP_MAX_PER_PHONE_PER_HOUR = env_int("OTP_MAX_PER_PHONE_PER_HOUR", 5)
OTP_MAX_PER_IP_PER_HOUR = env_int("OTP_MAX_PER_IP_PER_HOUR", 20)
OTP_VERIFIED_TOKEN_SECONDS = env_int("OTP_VERIFIED_TOKEN_SECONDS", 900)
EMAIL_VERIFICATION_MAX_AGE = env_int("EMAIL_VERIFICATION_MAX_AGE", 60 * 60 * 48)
PASSWORD_RESET_TIMEOUT = env_int("PASSWORD_RESET_TIMEOUT", 60 * 60)

# ---------------------------------------------------------------- Supabase storage
STORAGE_BACKEND = env("STORAGE_BACKEND", "supabase")          # supabase | local (dev only) | memory (tests)
SUPABASE_URL = env("SUPABASE_URL", "")
SUPABASE_SERVICE_ROLE_KEY = env("SUPABASE_SERVICE_ROLE_KEY", "")   # server-side ONLY, never sent to clients
SUPABASE_STORAGE_BUCKET = env("SUPABASE_STORAGE_BUCKET", "question-papers")
SIGNED_URL_TTL_SECONDS = env_int("SIGNED_URL_TTL_SECONDS", 300)
LOCAL_STORAGE_ROOT = BASE_DIR / "var" / "storage"

# ---------------------------------------------------------------- uploads / document processing
MAX_UPLOAD_BYTES = env_int("MAX_UPLOAD_BYTES", 25 * 1024 * 1024)
MAX_FILES_PER_PAPER = env_int("MAX_FILES_PER_PAPER", 40)
REFERENCE_MAX_BYTES = env_int("REFERENCE_MAX_BYTES", 50 * 1024 * 1024)      # reference-library upload/download limit (Supabase free file limit is 50 MB)
REFERENCE_OCR_MAX_PAGES = env_int("REFERENCE_OCR_MAX_PAGES", 40)            # scanned pages OCR-ed per document (free server is slow); the rest is reported
MAX_PDF_PAGES = env_int("MAX_PDF_PAGES", 300)
OCR_LANGUAGES = env("OCR_LANGUAGES", "hin+eng")
OCR_DPI = env_int("OCR_DPI", 200)
PDF_TEXT_MIN_CHARS = env_int("PDF_TEXT_MIN_CHARS", 40)      # below this a PDF page is treated as scanned

# ---------------------------------------------------------------- AI (provider is swappable)
AI_PROVIDER = (env("AI_PROVIDER", "gemini") or "gemini").strip().strip("'\"").lower() or "gemini"                 # gemini | anthropic | openai
AI_MODEL = (env("AI_MODEL", "") or "").strip().strip("'\"").removeprefix("models/")   # tolerate copy-paste of "models/xyz"
AI_API_KEY = "".join((env("AI_API_KEY", "") or "").split()).strip("'\"")   # pasted keys often carry spaces/newlines/quotes
AI_BASE_URL = env("AI_BASE_URL", "")                         # openai-compatible endpoints
AI_WEB_SEARCH = env_bool("AI_WEB_SEARCH", True)             # grounding/search gives real source URLs
# One key per provider so several can answer the same question (multi-AI mode). All optional; AI_API_KEY above keeps working
# as the key of AI_PROVIDER. Keys live only in the server environment (Render), never in the database or the browser.
def _key(name):
    return "".join((env(name, "") or "").split()).strip("'\"")


GEMINI_API_KEY, OPENAI_API_KEY, ANTHROPIC_API_KEY = _key("GEMINI_API_KEY"), _key("OPENAI_API_KEY"), _key("ANTHROPIC_API_KEY")
GEMINI_MODEL, OPENAI_MODEL, ANTHROPIC_MODEL = [(env(n, "") or "").strip().removeprefix("models/") for n in ("GEMINI_MODEL", "OPENAI_MODEL", "ANTHROPIC_MODEL")]
OPENAI_BASE_URL = env("OPENAI_BASE_URL", "")
# FREE_ONLY_MODE (default ON): paid providers (OpenAI, Anthropic) NEVER receive a request, even if their keys are set. To allow them the
# owner must set FREE_ONLY_MODE=False in Render AND an administrator must switch "free only" off on the AI Decision Engine page.
FREE_ONLY_MODE = env_bool("FREE_ONLY_MODE", True)
# Optional free open-source route: any OpenAI-compatible service that has a free tier (e.g. Groq, OpenRouter ":free" models, a self-hosted
# Ollama). EXAMAI cannot verify that service's terms: you declare it free by configuring it. The model name is required (never guessed).
FREEAI_API_KEY, FREEAI_MODEL, FREEAI_BASE_URL = _key("FREEAI_API_KEY"), (env("FREEAI_MODEL", "") or "").strip(), (env("FREEAI_BASE_URL", "") or "").strip()
YOUTUBE_API_KEY = _key("YOUTUBE_API_KEY")
AI_TIMEOUT_SECONDS = env_int("AI_TIMEOUT_SECONDS", 90)
AI_DAILY_LIMITS = {                                        # per user, per feature-group, per 24h
    "student": env_int("AI_DAILY_LIMIT_STUDENT", 40),
    "moderator": env_int("AI_DAILY_LIMIT_MODERATOR", 300),
    "administrator": env_int("AI_DAILY_LIMIT_ADMIN", 1000),
    "superuser": env_int("AI_DAILY_LIMIT_ADMIN", 1000),
}
AI_PAPER_ANSWER_LIMIT_PER_DAY = env_int("AI_PAPER_ANSWER_LIMIT_PER_DAY", 30)   # answer jobs per user per 24h (every click counts); the provider's own free quota is the real cap
AI_ANSWER_BATCH_SIZE = env_int("AI_ANSWER_BATCH_SIZE", 5)
# ---- free online evidence for answers (see apps/ai_services/search.py)
# auto = we search ourselves (Wikipedia, plus Tavily if a key is set) and give the snippets to the model; Claude keeps its own web search.
AI_SEARCH_MODE = (env("AI_SEARCH_MODE", "auto") or "auto").strip().lower()          # auto | retrieval | grounding | off
AI_SEARCH_WIKIPEDIA = env_bool("AI_SEARCH_WIKIPEDIA", True)                          # free, no key, no card
TAVILY_API_KEY = "".join((env("TAVILY_API_KEY", "") or "").split()).strip("'\"")     # OPTIONAL: Tavily free plan (1,000 credits/month, no card)
AI_TAVILY_MONTHLY_BUDGET = env_int("AI_TAVILY_MONTHLY_BUDGET", 900)                  # stop before the free 1,000 credits are used up
AI_SEARCH_MAX_QUERIES_PER_JOB = env_int("AI_SEARCH_MAX_QUERIES_PER_JOB", 300)
AI_SEARCH_CACHE_DAYS = env_int("AI_SEARCH_CACHE_DAYS", 7)
AI_GOOGLE_GROUNDING = env_bool("AI_GOOGLE_GROUNDING", True)     # use Google Search grounding too when the key/model supports it (probed once per hour)
OFFICIAL_ANSWER_DOMAINS = ["rpsc.rajasthan.gov.in", "rssb.rajasthan.gov.in", "rajasthan.gov.in", "ncert.nic.in"]

# ---------------------------------------------------------------- exam engine / rankings
EXAM_SUBMIT_GRACE_SECONDS = env_int("EXAM_SUBMIT_GRACE_SECONDS", 10)   # network latency allowance

# ---------------------------------------------------------------- logging
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"std": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "std"}},
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")},
}
