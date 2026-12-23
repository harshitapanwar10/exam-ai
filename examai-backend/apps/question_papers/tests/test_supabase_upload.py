"""Paper upload through the REAL SupabaseStorage class against a strict fake of the Supabase Storage HTTP API.

The fake reproduces the two mistakes that gave "Storage upload failed (400)":
  * new-style secret keys (sb_secret_...) are not JWTs and are refused when sent as `Authorization: Bearer`;
  * uploading to a bucket that does not exist is refused ("Bucket not found", HTTP 400).
"""
import json

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from apps.core.storage import StorageError, SupabaseStorage

from . import factories as f

pytestmark = pytest.mark.django_db
BASE = "https://proj.supabase.co/storage/v1"


class FakeResp:
    def __init__(self, status, body=None, content=b""):
        self.status_code, self._body, self.content = status, body, content
        self.text = json.dumps(body) if body is not None else ""

    def json(self):
        if self._body is None:
            raise ValueError
        return self._body


class FakeSupabase:
    def __init__(self, key, buckets=()):
        self.key, self.buckets, self.objects, self.log = key, set(buckets), {}, []

    def _auth(self, headers):
        bearer = headers.get("Authorization", "")
        if bearer and bearer != f"Bearer {self.key}":
            return FakeResp(400, {"statusCode": "400", "error": "InvalidJWT", "message": "Invalid Compact JWS"})
        if bearer and not self.key.startswith("eyJ"):
            return FakeResp(400, {"statusCode": "400", "error": "InvalidJWT", "message": "Invalid Compact JWS"})
        if headers.get("apikey") != self.key:
            return FakeResp(401, {"message": "Invalid API key"})
        return None

    def post(self, url, headers=None, data=None, json=None, **kw):
        self.log.append(("POST", url.replace(BASE, "")))
        if (bad := self._auth(headers)):
            return bad
        if url == f"{BASE}/bucket":
            assert json["public"] is False                              # a bucket is only ever created private
            self.buckets.add(json["id"]); return FakeResp(200, {"name": json["id"]})
        if "/object/sign/" in url:
            return FakeResp(200, {"signedURL": "/object/sign/x?token=t"})
        bucket, _, path = url.split("/object/", 1)[1].partition("/")
        if bucket not in self.buckets:
            return FakeResp(400, {"statusCode": "404", "error": "Bucket not found", "message": "Bucket not found"})
        self.objects[(bucket, path)] = data; return FakeResp(200, {"Key": f"{bucket}/{path}"})

    def get(self, url, headers=None, **kw):
        if (bad := self._auth(headers)):
            return bad
        bucket, _, path = url.split("/object/", 1)[1].partition("/")
        from urllib.parse import unquote
        return FakeResp(200, content=self.objects[(bucket, unquote(path))]) if (bucket, unquote(path)) in self.objects else FakeResp(404, {"message": "Object not found"})

    def delete(self, url, headers=None, **kw):
        return FakeResp(200, {})

    def head(self, url, headers=None, **kw):
        return FakeResp(200)


def install(monkeypatch, fake):
    monkeypatch.setattr("requests.post", fake.post)
    monkeypatch.setattr("requests.get", fake.get)
    monkeypatch.setattr("requests.delete", fake.delete)
    monkeypatch.setattr("requests.head", fake.head)


def upload(auth, student, capture):
    c = auth(student)
    with capture(execute=True):
        return c, c.post("/api/v1/papers/", {"title": "Test paper", "files": [SimpleUploadedFile("a.pdf", f.make_pdf(f.EN_QUESTIONS), content_type="application/pdf")]}, format="multipart")


@pytest.mark.parametrize("key", ["sb_secret_NEWSTYLEKEY123", "eyJhbGciOi.legacyjwt.sig"])
def test_pdf_upload_works_with_new_and_legacy_keys_and_creates_missing_private_bucket(monkeypatch, auth, student, django_capture_on_commit_callbacks, key):
    fake = FakeSupabase(key)                                            # bucket does NOT exist yet
    install(monkeypatch, fake)
    with override_settings(STORAGE_BACKEND="supabase", SUPABASE_URL="https://proj.supabase.co", SUPABASE_SERVICE_ROLE_KEY=key,
                           SUPABASE_STORAGE_BUCKET="question-papers"):
        c, r = upload(auth, student, django_capture_on_commit_callbacks)
        assert r.status_code == 201, r.data
        assert "question-papers" in fake.buckets and len(fake.objects) >= 1
        assert c.get(f"/api/v1/papers/{r.data['id']}/").data["status"] == "awaiting_verification"   # processing could download it again


def test_upload_error_names_the_real_cause_without_leaking_the_key(monkeypatch, caplog):
    key = "sb_secret_TOPSECRETVALUE"
    fake = FakeSupabase("sb_secret_DIFFERENT")                          # wrong project / wrong key
    install(monkeypatch, fake)
    with override_settings(SUPABASE_URL="https://proj.supabase.co", SUPABASE_SERVICE_ROLE_KEY=key, SUPABASE_STORAGE_BUCKET="b"):
        with pytest.raises(StorageError) as e:
            SupabaseStorage().upload("p/x.pdf", b"%PDF", "application/pdf")
    assert "rejected the secret key" in str(e.value.detail) or "400" in str(e.value.detail)
    assert "TOPSECRETVALUE" not in str(e.value.detail) and "TOPSECRETVALUE" not in caplog.text
    assert "bucket=b" in caplog.text and "reason=" in caplog.text           # diagnosable from the Render logs


def test_render_free_flow_supabase_storage_no_redis_typed_pdf_becomes_questions(monkeypatch, settings, auth, student, django_capture_on_commit_callbacks):
    settings.CELERY_TASK_ALWAYS_EAGER = False
    """Upload -> Supabase Storage -> (queue unreachable) -> inline processing -> extracted MCQs saved and listed."""
    from apps.question_papers.tasks import process_paper_task
    monkeypatch.setattr(process_paper_task, "delay", lambda *a, **k: (_ for _ in ()).throw(ConnectionError("Error 111 connecting to localhost:6379")))
    key = "sb_secret_FLOWKEY"
    install(monkeypatch, FakeSupabase(key, buckets={"question-papers"}))
    with override_settings(STORAGE_BACKEND="supabase", SUPABASE_URL="https://proj.supabase.co", SUPABASE_SERVICE_ROLE_KEY=key,
                           SUPABASE_STORAGE_BUCKET="question-papers"):
        c, r = upload(auth, student, django_capture_on_commit_callbacks)
        assert r.status_code == 201, r.data
        d = c.get(f"/api/v1/papers/{r.data['id']}/").data
        assert d["status"] == "awaiting_verification" and d["questions_found"] == 3 and not d.get("error_message")
        qs = c.get(f"/api/v1/papers/{r.data['id']}/questions/").data["results"]
        assert len(qs) == 3 and all(len(q["options"]) == 4 for q in qs)
