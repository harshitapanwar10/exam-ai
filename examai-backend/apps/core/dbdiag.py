"""Turn a raw database exception into a short, secret-free hint a beginner can act on."""
from django.conf import settings

HINTS = {
    "database_url_not_set": "DATABASE_URL is missing on this service (the app is trying localhost). Add DATABASE_URL in Render > Environment.",
    "wrong_password": "The database refused the password. Reset the database password in Supabase, then paste it into DATABASE_URL (encode @ as %40).",
    "pooler_user_format": "You are using the Supabase pooler but the user is plain 'postgres'. It must be postgres.<project-ref> (e.g. postgres.jmajairtxctszurvbxnq). Copy the whole string again from Supabase > Connect > Session pooler.",
    "wrong_user_or_host": "Supabase pooler says 'tenant or user not found': the user must be postgres.<project-ref> and the host must be the pooler host shown in Supabase > Connect.",
    "host_not_found": "The database host name cannot be found. Re-copy the host from Supabase > Connect > Session pooler.",
    "timeout": "The database did not answer in time (network blocked, or the Supabase project is paused). Open Supabase and check the project is Active.",
    "connection_refused": "The database refused the connection. Check host and port (Session pooler: port 5432).",
    "ssl": "SSL problem talking to the database. Leave DB_SSL_REQUIRE unset or True and do not add sslmode=disable.",
    "database_missing": "The database name is wrong. For Supabase it is 'postgres'.",
    "too_many_connections": "Supabase says too many connections. Lower WEB_CONCURRENCY or use fewer instances.",
    "other": "Unknown database error. Open Render > Logs and find the line starting 'health: database check failed'.",
}


def classify_db_error(exc):
    m = f"{type(exc).__name__}: {exc}".lower()
    host = str(settings.DATABASES["default"].get("HOST", "")).lower()
    if "password authentication failed" in m or "authentication failed" in m:
        db = settings.DATABASES["default"]
        if str(db.get("HOST", "")).lower().endswith(".pooler.supabase.com") and "." not in (db.get("USER") or ""):
            return "pooler_user_format"
        return "wrong_password"
    if "tenant or user not found" in m or "no such user" in m:
        return "wrong_user_or_host"
    if "could not translate host" in m or "name or service not known" in m or "nodename nor servname" in m or "temporary failure in name resolution" in m:
        return "host_not_found"
    if "timeout" in m or "timed out" in m:
        return "timeout"
    if "connection refused" in m:
        return "database_url_not_set" if host in ("localhost", "127.0.0.1", "") else "connection_refused"
    if "ssl" in m:
        return "ssl"
    if "database" in m and "does not exist" in m:
        return "database_missing"
    if "too many" in m and "connection" in m:
        return "too_many_connections"
    return "other"
