import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from apps.examinations.models import Examination
from apps.subjects.models import Subject

from . import factories as f

pytestmark = pytest.mark.django_db
URL = "/api/v1/papers/"


def post(c, files, capture, **data):
    with capture(execute=True):
        return c.post(URL, {"title": "My paper", **data, "files": files}, format="multipart")


def pdf(name="a.pdf", qs=f.EN_QUESTIONS):
    return SimpleUploadedFile(name, f.make_pdf(qs), content_type="application/pdf")


def test_upload_requires_auth(client):
    assert client.post(URL, {"title": "x", "files": [pdf()]}, format="multipart").status_code == 401


def test_upload_process_and_list(auth, student, django_capture_on_commit_callbacks):
    c = auth(student)
    r = post(c, [pdf()], django_capture_on_commit_callbacks)
    assert r.status_code == 201, r.data
    pid = r.data["id"]
    assert r.data["status"] in ("uploaded", "queued")            # the upload call returns before OCR runs
    d = c.get(f"{URL}{pid}/").data
    assert d["status"] == "awaiting_verification" and d["questions_found"] == 3
    assert c.get(f"{URL}{pid}/status/").data["progress_percent"] == 100
    assert c.get(URL).data["count"] == 1
    qs = c.get(f"{URL}{pid}/questions/").data["results"]
    assert len(qs) == 3 and len(qs[0]["options"]) == 4
    assert c.get(f"{URL}{pid}/download-url/").data["files"][0]["url"]


def test_upload_hindi_scanned_and_immediate_questions(auth, student, django_capture_on_commit_callbacks):
    c = auth(student)
    r = post(c, [SimpleUploadedFile("s.pdf", f.make_scanned_pdf(f.HI_QUESTIONS))], django_capture_on_commit_callbacks)
    d = c.get(f"{URL}{r.data['id']}/").data
    assert d["status"] == "awaiting_verification" and d["extraction_method"] == "ocr"
    q = c.get(f"{URL}{r.data['id']}/questions/").data["results"][0]
    assert "राजस्थान" in q["text_hi"]


def test_upload_multiple_images(auth, student, django_capture_on_commit_callbacks):
    imgs = [SimpleUploadedFile("1.png", f.make_image(f.EN_QUESTIONS[:2])), SimpleUploadedFile("2.png", f.make_image(f.EN_QUESTIONS[2:]))]
    r = post(auth(student), imgs, django_capture_on_commit_callbacks)
    assert r.status_code == 201 and r.data["page_count"] == 2


@pytest.mark.parametrize("name,data", [("a.txt", b"hello"), ("a.pdf", b"fake"), ("a.exe", b"MZ")])
def test_upload_rejects_bad_files(auth, student, django_capture_on_commit_callbacks, name, data):
    r = post(auth(student), [SimpleUploadedFile(name, data)], django_capture_on_commit_callbacks)
    assert r.status_code == 400 and r.json()["error"]["code"]


def test_upload_requires_title_and_files(auth, student):
    c = auth(student)
    assert c.post(URL, {"files": [pdf()]}, format="multipart").status_code == 400
    assert c.post(URL, {"title": "x"}, format="multipart").status_code == 400


def test_upload_duplicate_is_409(auth, student, django_capture_on_commit_callbacks):
    c = auth(student)
    data = f.make_pdf(f.EN_QUESTIONS)
    assert post(c, [SimpleUploadedFile("a.pdf", data)], django_capture_on_commit_callbacks).status_code == 201
    r = post(c, [SimpleUploadedFile("a.pdf", data)], django_capture_on_commit_callbacks)
    assert r.status_code == 409 and r.json()["error"]["code"] == "duplicate_upload"


def test_exam_subject_mismatch_rejected(auth, student, django_capture_on_commit_callbacks):
    e1, e2 = Examination.objects.create(name="E1"), Examination.objects.create(name="E2")
    s = Subject.objects.create(examination=e1, name="GK")
    r = post(auth(student), [pdf()], django_capture_on_commit_callbacks, examination=str(e2.pk), subject=str(s.pk))
    assert r.status_code == 400


def test_upload_rate_limited(auth, student, settings):
    from rest_framework.settings import api_settings
    from apps.core import throttles
    rates = dict(api_settings.DEFAULT_THROTTLE_RATES); rates["upload"] = "2/min"
    settings.REST_FRAMEWORK = {**settings.REST_FRAMEWORK, "DEFAULT_THROTTLE_RATES": rates}
    from rest_framework.throttling import SimpleRateThrottle
    SimpleRateThrottle.THROTTLE_RATES = rates
    c = auth(student)
    codes = [c.post(URL, {"title": "x", "files": [SimpleUploadedFile("a.txt", b"x")]}, format="multipart").status_code for _ in range(4)]
    assert 429 in codes


def test_isolation_between_users_and_reviewer_access(auth, student, make_user, moderator, django_capture_on_commit_callbacks):
    r = post(auth(student), [pdf()], django_capture_on_commit_callbacks)
    pid = r.data["id"]
    other = auth(make_user("student"))
    assert other.get(URL).data["count"] == 0
    for method, suffix in (("get", ""), ("delete", ""), ("get", "status/"), ("get", "questions/"), ("get", "download-url/"),
                           ("post", "confirm/"), ("post", "reprocess/")):
        assert getattr(other, method)(f"{URL}{pid}/{suffix}").status_code == 404, (method, suffix)
    assert auth(moderator).get(f"{URL}{pid}/").status_code == 200


def test_confirm_patch_reprocess_delete_over_http(auth, student, django_capture_on_commit_callbacks):
    c = auth(student)
    pid = post(c, [pdf()], django_capture_on_commit_callbacks).data["id"]
    assert c.patch(f"{URL}{pid}/", {"title": "Renamed", "exam_year": 2023}, format="json").data["title"] == "Renamed"
    assert c.patch(f"{URL}{pid}/", {"status": "published"}, format="json").data["status"] == "awaiting_verification"
    assert c.post(f"{URL}{pid}/confirm/", {}, format="json").data["status"] == "approved"
    assert c.post(f"{URL}{pid}/reprocess/", {}, format="json").status_code == 409
    with django_capture_on_commit_callbacks(execute=True):
        assert c.post(f"{URL}{pid}/reprocess/", {"force": True}, format="json").status_code == 202
    assert c.delete(f"{URL}{pid}/").status_code == 204
    assert c.get(f"{URL}{pid}/").status_code == 404


def test_answer_key_by_student_is_source_supported_even_with_official_url(auth, student, django_capture_on_commit_callbacks):
    c = auth(student)
    pid = post(c, [pdf()], django_capture_on_commit_callbacks).data["id"]
    r = c.post(f"{URL}{pid}/answer-key/", {"text": "1-A 2-A 3-A", "reference": {
        "source_title": "RPSC key", "source_url": "https://rpsc.rajasthan.gov.in/key.pdf"}}, format="json")
    assert r.status_code == 200 and r.data["applied"] == [1, 2, 3] and r.data["official"] is False
    q = c.get(f"{URL}{pid}/questions/").data["results"][0]
    assert q["answer"]["verification_status"] == "source_supported"


def test_answer_key_by_admin_with_official_source_is_officially_verified(auth, admin_user, student, django_capture_on_commit_callbacks):
    pid = post(auth(student), [pdf()], django_capture_on_commit_callbacks).data["id"]
    r = auth(admin_user).post(f"{URL}{pid}/answer-key/", {"answers": {"1": "A", "2": "b"}, "reference": {
        "source_title": "RPSC key", "source_url": "https://rpsc.rajasthan.gov.in/key.pdf"}}, format="json")
    assert r.data["official"] is True and r.data["applied"] == [1, 2]
    q = auth(admin_user).get(f"{URL}{pid}/questions/").data["results"][1]
    assert q["answer"]["verification_status"] == "officially_verified" and q["answer"]["correct_option"] == "B"
    # a non-official URL from an admin must NOT yield official verification
    r2 = auth(admin_user).post(f"{URL}{pid}/answer-key/", {"answers": {"3": "A"}, "reference": {
        "source_title": "blog", "source_url": "https://blog.example.com/k"}}, format="json")
    assert r2.data["official"] is False
    q3 = auth(admin_user).get(f"{URL}{pid}/questions/").data["results"][2]
    assert q3["answer"]["verification_status"] == "source_supported"


def test_answer_key_validation(auth, student, django_capture_on_commit_callbacks):
    c = auth(student)
    pid = post(c, [pdf()], django_capture_on_commit_callbacks).data["id"]
    assert c.post(f"{URL}{pid}/answer-key/", {}, format="json").status_code == 400
    assert c.post(f"{URL}{pid}/answer-key/", {"text": "nothing here"}, format="json").status_code == 400
    r = c.post(f"{URL}{pid}/answer-key/", {"text": "1-A 99-B"}, format="json")
    assert r.data["applied"] == [1] and r.data["skipped"][0]["question_number"] == 99
