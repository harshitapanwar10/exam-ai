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
    assert calls[0][2]["headers"]["Authorization"] == "Bearer svc"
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
