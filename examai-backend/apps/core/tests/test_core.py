import pytest
from django.test import override_settings

from apps.core import permissions as P
from apps.core.storage import MemoryStorage, StorageError, SupabaseStorage, get_storage

pytestmark = pytest.mark.django_db


def test_health_endpoint_is_public_and_leaks_nothing(client):
    r = client.get("/api/v1/health/")
    assert r.status_code == 200 and r.data["checks"]["database"] == "ok"
    assert "SECRET" not in str(r.data).upper() and "password" not in str(r.data).lower()


def test_error_format_is_consistent(client, auth, student):
    r = client.get("/api/v1/users/me/")
    assert set(r.data["error"]) == {"code", "message", "details"}
    r = auth(student).get("/api/v1/examinations/00000000-0000-0000-0000-000000000000/")
    assert r.status_code == 404 and r.data["error"]["code"] == "not_found"


def test_role_permission_matrix(make_user):
    student, admin, sup = make_user("student"), make_user("administrator"), make_user("superuser")
    mod = make_user("moderator", moderator_permissions=[P.VERIFY_ANSWERS])
    assert not P.has_perm(student, P.VERIFY_ANSWERS)
    assert P.has_perm(mod, P.VERIFY_ANSWERS) and not P.has_perm(mod, P.MANAGE_USERS)
    assert all(P.has_perm(admin, c) and P.has_perm(sup, c) for c in P.ALL_PERMISSIONS)
    assert not P.has_perm(None, P.VIEW_STATS)


def test_memory_storage_roundtrip_and_signed_url():
    s = get_storage()
    assert isinstance(s, MemoryStorage)
    s.upload("a/b.pdf", b"data", "application/pdf")
    assert s.download("a/b.pdf") == b"data" and s.exists("a/b.pdf")
    assert "a/b.pdf" in s.signed_url("a/b.pdf")
    s.delete("a/b.pdf")
    assert not s.exists("a/b.pdf")
    with pytest.raises(StorageError):
        s.download("a/b.pdf")


@override_settings(SUPABASE_URL="", SUPABASE_SERVICE_ROLE_KEY="")
def test_supabase_storage_refuses_to_run_unconfigured():
    with pytest.raises(StorageError):
        SupabaseStorage()


@override_settings(SUPABASE_URL="https://x.supabase.co", SUPABASE_SERVICE_ROLE_KEY="svc", SUPABASE_STORAGE_BUCKET="b")
def test_supabase_storage_http_contract(monkeypatch):
    """Verifies the exact REST calls (URL, auth header, payload) without hitting the network."""
    calls = []

    class R:
        status_code = 200
        content = b"bytes"
        def json(self): return {"signedURL": "/object/sign/b/p.pdf?token=abc"}

    monkeypatch.setattr("requests.post", lambda url, **kw: calls.append(("post", url, kw)) or R())
    monkeypatch.setattr("requests.get", lambda url, **kw: calls.append(("get", url, kw)) or R())
    s = SupabaseStorage()
    s.upload("papers/u 1/x.pdf", b"%PDF", "application/pdf")
    assert calls[0][1] == "https://x.supabase.co/storage/v1/object/b/papers/u%201/x.pdf"
    assert calls[0][2]["headers"]["apikey"] == "svc" and "Authorization" not in calls[0][2]["headers"]   # new-style (non-JWT) key: apikey header only
    url = s.signed_url("p.pdf", 60)
    assert url == "https://x.supabase.co/storage/v1/object/sign/b/p.pdf?token=abc"
    assert calls[1][2]["json"] == {"expiresIn": 60}
    assert s.download("p.pdf") == b"bytes"


def test_local_storage_blocks_path_traversal(tmp_path):
    from apps.core.storage import LocalStorage
    with override_settings(LOCAL_STORAGE_ROOT=tmp_path):
        s = LocalStorage()
        s.upload("ok/file.txt", b"1", "text/plain")
        assert s.download("ok/file.txt") == b"1"
        with pytest.raises(StorageError):
            s.upload("../escape.txt", b"x", "text/plain")


def test_enable_rls_command_locks_tables(db):
    from django.core.management import call_command
    from django.db import connection
    with connection.cursor() as c:
        c.execute("DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='anon') "
                  "THEN CREATE ROLE anon NOLOGIN; END IF; END $$")
    call_command("enable_rls")
    with connection.cursor() as c:
        c.execute("select relrowsecurity from pg_class where relname='accounts_user'")
        assert c.fetchone()[0] is True
        c.execute("select has_table_privilege('anon','accounts_user','SELECT')")
        assert c.fetchone()[0] is False


def test_seed_reference_data_is_idempotent():
    from django.core.management import call_command
    from apps.examinations.models import Examination
    call_command("seed_reference_data")
    n = Examination.objects.count()
    assert n > 5
    call_command("seed_reference_data")
    assert Examination.objects.count() == n


def test_openapi_schema_is_valid_with_no_warnings():
    """Swagger must stay clean: fails on any drf-spectacular warning or error."""
    import io
    from django.core.management import call_command
    out = io.StringIO()
    call_command("spectacular", "--validate", "--fail-on-warn", "--file", "/dev/null", stderr=out)


def test_doctor_command_reports_ok_on_a_migrated_database(db, capsys):
    from django.core.management import call_command
    call_command("doctor")
    out = capsys.readouterr().out
    assert "[ OK ] database" in out and "[ OK ] migrations" in out and "[ OK ] cache" in out


# --------------------------------------------------------------- database diagnosis (deployment help)
def test_database_url_mistakes_give_plain_messages():
    import pytest
    from django.core.exceptions import ImproperlyConfigured
    from config.env import database_from_url
    for bad, word in (("postgresql://postgres.abc:[Pa%40ss]@aws-1.pooler.supabase.com:5432/postgres", "square brackets"),
                      ("postgresql://postgres.abc:[YOUR-PASSWORD]@aws-1.pooler.supabase.com:5432/postgres", "template"),
                      ("postgresql://postgres.abc:Pa@ss:w/rd#1@aws-1.pooler.supabase.com:5432/postgres", "could not be read")):
        with pytest.raises(ImproperlyConfigured) as e:
            database_from_url(bad)
        assert word in str(e.value) and "Pa%40ss" not in str(e.value) and "Pa@ss" not in str(e.value)       # never echoes the password


def test_database_url_with_encoded_special_characters_and_quotes_parses():
    from config.env import database_from_url, describe_database
    d = database_from_url('  "postgresql://postgres.jmaj:Pa%40ss%3Aw%2Frd%231@aws-1-eu-west-2.pooler.supabase.com:5432/postgres"  ', ssl_require=True)
    assert d["USER"] == "postgres.jmaj" and d["PASSWORD"] == "Pa@ss:w/rd#1" and d["PORT"] == 5432 and d["OPTIONS"]["sslmode"] == "require"
    assert "Pa@ss" not in describe_database(d) and "password_length=12" in describe_database(d)


def test_classify_db_error_returns_actionable_hints():
    from apps.core.dbdiag import HINTS, classify_db_error
    cases = {'FATAL:  password authentication failed for user "postgres.x"': "wrong_password",
             "FATAL:  Tenant or user not found": "wrong_user_or_host",
             'could not translate host name "x" to address: Name or service not known': "host_not_found",
             "connection timeout expired": "timeout",
             'database "foo" does not exist': "database_missing", "something strange": "other"}
    for msg, code in cases.items():
        assert classify_db_error(Exception(msg)) == code
        assert HINTS[code]


def test_health_reports_hint_without_secrets_when_database_is_down(client, monkeypatch):
    from django.db import connection
    def boom(*a, **k):
        raise Exception('FATAL:  password authentication failed for user "postgres.x" password=SuperSecret1')
    monkeypatch.setattr(connection, "cursor", boom)
    r = client.get("/api/v1/health/")
    assert r.status_code == 503 and r.json()["checks"]["database"] == "error" and r.json()["database_problem"] == "wrong_password"
    assert "SuperSecret1" not in r.content.decode() and "Supabase" in r.json()["hint"]


def test_root_url_answers_instead_of_404(client):
    r = client.get("/")
    assert r.status_code == 200 and r.json()["health"] == "/api/v1/health/"


def test_health_is_ok_on_migrated_database(db, client):
    r = client.get("/api/v1/health/")
    assert r.status_code == 200 and r.json()["checks"]["migrations"] == "ok"


def test_health_lists_optional_services_without_secrets(client, settings):
    settings.MSG91_AUTH_KEY = settings.MSG91_TEMPLATE_ID = ""
    settings.SUPABASE_URL = settings.SUPABASE_SERVICE_ROLE_KEY = ""
    settings.OTP_PROVIDER, settings.STORAGE_BACKEND = "msg91", "supabase"
    body = client.get("/api/v1/health/").json()
    assert body["optional_services"]["sms_otp"] == "not_configured" and body["optional_services"]["file_storage"] == "not_configured"


def test_unencoded_hash_or_question_mark_in_password_is_detected():
    import pytest
    from django.core.exceptions import ImproperlyConfigured
    from config.env import database_from_url
    for bad in ("postgresql://postgres.abc:Pass#word1@aws-1.pooler.supabase.com:5432/postgres",
                "postgresql://postgres.abc:Pass?word1@aws-1.pooler.supabase.com:5432/postgres"):
        with pytest.raises(ImproperlyConfigured) as e:
            database_from_url(bad)
        assert ("cut off" in str(e.value) or "could not be read" in str(e.value)) and "Pass" not in str(e.value)


def test_plain_postgres_user_on_supabase_pooler_is_detected_and_fixed_without_touching_password():
    from config.env import database_from_url, supabase_pooler_user_problem
    db = database_from_url("postgresql://postgres:Secret1@aws-1-eu-west-2.pooler.supabase.com:5432/postgres")
    user, msg = supabase_pooler_user_problem(db, "https://jmajairtxctszurvbxnq.supabase.co")
    assert user == "postgres.jmajairtxctszurvbxnq" and "Secret1" not in msg
    user, msg = supabase_pooler_user_problem(db, "")          # no project ref known -> clear error instead of guessing
    assert user is None and "postgres.<project-ref>" in msg
    ok = database_from_url("postgresql://postgres.abc:x@aws-1.pooler.supabase.com:5432/postgres")
    assert supabase_pooler_user_problem(ok, "") == (None, None)
    direct = database_from_url("postgresql://postgres:x@db.abc.supabase.co:5432/postgres")
    assert supabase_pooler_user_problem(direct, "") == (None, None)


def test_pooler_auth_failure_with_plain_user_gets_the_specific_hint(settings):
    from apps.core.dbdiag import HINTS, classify_db_error
    settings.DATABASES = {"default": {"HOST": "aws-1-eu-west-2.pooler.supabase.com", "USER": "postgres"}}
    assert classify_db_error(Exception('FATAL: password authentication failed for user "postgres"')) == "pooler_user_format"
    settings.DATABASES = {"default": {"HOST": "aws-1-eu-west-2.pooler.supabase.com", "USER": "postgres.abc"}}
    assert classify_db_error(Exception('FATAL: password authentication failed for user "postgres.abc"')) == "wrong_password"
    assert "postgres.<project-ref>" in HINTS["pooler_user_format"]


def test_health_reports_ocr_engine_state(client, monkeypatch):
    from apps.core import views
    views._ocr_status.cache_clear()
    monkeypatch.setattr("shutil.which", lambda name: None)
    assert client.get("/api/v1/health/").json()["optional_services"]["ocr"] == "not_installed"
    views._ocr_status.cache_clear()
    monkeypatch.undo()
    assert client.get("/api/v1/health/").json()["optional_services"]["ocr"] == "ready"      # this machine has Tesseract with eng+hin
    views._ocr_status.cache_clear()
