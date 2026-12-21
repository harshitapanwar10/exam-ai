"""Tiny environment helpers (no extra dependency)."""
import os
from urllib.parse import parse_qs, unquote, urlparse

from django.core.exceptions import ImproperlyConfigured

_TRUE = {"1", "true", "yes", "on"}


def env(name, default=None, required=False):
    value = os.environ.get(name, default)
    if required and (value is None or value == ""):
        raise ImproperlyConfigured(f"Environment variable {name} is required.")
    return value


def env_bool(name, default=False):
    value = os.environ.get(name)
    return default if value is None else value.strip().lower() in _TRUE


def env_int(name, default=0):
    value = os.environ.get(name)
    return default if value in (None, "") else int(value)


def env_float(name, default=0.0):
    value = os.environ.get(name)
    return default if value in (None, "") else float(value)


def env_list(name, default=""):
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


def database_from_url(url, *, ssl_require=False, pooler=False):
    """Parse postgres://user:pass@host:port/db?sslmode=... into a Django DATABASES entry.

    pooler=True is for Supabase's *transaction* pooler (port 6543): it does not support
    server-side prepared statements or server-side cursors, so both are disabled.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("postgres", "postgresql"):
        raise ImproperlyConfigured("DATABASE_URL must be a PostgreSQL URL (Supabase PostgreSQL).")
    options = {}
    query = parse_qs(parsed.query)
    sslmode = query.get("sslmode", ["require" if ssl_require else ""])[0]
    if sslmode:
        options["sslmode"] = sslmode
    if pooler:
        options["prepare_threshold"] = None
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": unquote(parsed.path.lstrip("/")),
        "USER": unquote(parsed.username or ""),
        "PASSWORD": unquote(parsed.password or ""),
        "HOST": parsed.hostname or "localhost",
        "PORT": parsed.port or 5432,
        "CONN_MAX_AGE": env_int("DB_CONN_MAX_AGE", 60),
        "CONN_HEALTH_CHECKS": True,
        "DISABLE_SERVER_SIDE_CURSORS": pooler,
        "OPTIONS": options,
    }
