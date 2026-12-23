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
    url = (url or "").strip().strip("\"'").strip()
    if "YOUR-PASSWORD" in url.upper() or "YOUR-DATABASE-PASSWORD" in url.upper():
        raise ImproperlyConfigured("DATABASE_URL still contains the template text [YOUR-PASSWORD]. Replace it (and the square brackets) with your real database password.")
    try:
        parsed = urlparse(url)
        parsed.hostname, parsed.port  # noqa: B018 - force validation
    except ValueError:
        raise ImproperlyConfigured(
            "DATABASE_URL could not be read. Common causes: square brackets [ ] left around the password, or a password containing "
            "@ : / ? # % that is not percent-encoded (write @ as %40, : as %3A, / as %2F, ? as %3F, # as %23, % as %25).") from None
    if parsed.scheme not in ("postgres", "postgresql"):
        raise ImproperlyConfigured("DATABASE_URL must be a PostgreSQL URL (Supabase PostgreSQL).")
    if "[" in (parsed.netloc.split("@")[0] if "@" in parsed.netloc else ""):
        raise ImproperlyConfigured("DATABASE_URL contains square brackets [ ] in the password part. Remove them: Supabase shows [YOUR-PASSWORD] only as a placeholder.")
    if parsed.fragment or (parsed.query and "=" not in parsed.query):
        raise ImproperlyConfigured(
            "DATABASE_URL looks cut off: the password contains # or ? which is not percent-encoded. "
            "Write # as %23 and ? as %3F (easiest: reset the password in Supabase to letters and numbers only).")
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


def describe_database(db):
    """Safe, secret-free description of a DATABASES entry for logs (never includes the password)."""
    pw = db.get("PASSWORD") or ""
    return (f"host={db.get('HOST')} port={db.get('PORT')} user={db.get('USER')} name={db.get('NAME')} "
            f"sslmode={db.get('OPTIONS', {}).get('sslmode', '-')} password_length={len(pw)}")


def supabase_pooler_user_problem(db, supabase_url=""):
    """Supabase's pooler (*.pooler.supabase.com) only accepts the user `postgres.<project-ref>`; plain `postgres` is refused
    with 'password authentication failed'. Returns (fixed_user_or_None, message_or_None). Never touches the password."""
    host, user = str(db.get("HOST") or "").lower(), db.get("USER") or ""
    if not host.endswith(".pooler.supabase.com") or "." in user:
        return None, None
    ref = (urlparse(supabase_url or "").hostname or "").split(".")[0] if (supabase_url or "").strip() else ""
    if ref and ref != "localhost":
        return f"{user}.{ref}", f"DATABASE_URL user was '{user}' but the Supabase pooler needs '{user}.{ref}'; using that (fix DATABASE_URL to remove this warning)."
    return None, ("DATABASE_URL uses the Supabase pooler with user 'postgres'. The pooler needs 'postgres.<project-ref>' "
                  "(copy the whole string again from Supabase > Connect > Session pooler).")
