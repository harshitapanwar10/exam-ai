import pytest

from apps.core.models import AdminActivityLog
from apps.examinations.models import Examination
from apps.examinations.services import seed_default_examinations
from apps.subjects.models import Subject, Topic

pytestmark = pytest.mark.django_db


def test_seed_is_idempotent():
    n = seed_default_examinations()
    assert n >= 9 and seed_default_examinations() == 0
    assert Examination.objects.filter(name="Patwar").exists()


def test_anonymous_blocked_student_can_read_not_write(client, auth, student):
    Examination.objects.create(name="RPSC")
    assert client.get("/api/v1/examinations/").status_code == 401
    c = auth(student)
    assert c.get("/api/v1/examinations/").data["count"] == 1
    assert c.post("/api/v1/examinations/", {"name": "New"}).status_code == 403
    ex = Examination.objects.first()
    assert c.patch(f"/api/v1/examinations/{ex.pk}/", {"name": "x"}).status_code == 403
    assert c.delete(f"/api/v1/examinations/{ex.pk}/").status_code == 403


def test_admin_crud_and_audit_log(auth, admin_user):
    c = auth(admin_user)
    r = c.post("/api/v1/examinations/", {"name": "REET", "authority": "BSER"})
    assert r.status_code == 201 and r.data["slug"] == "reet"
    pk = r.data["id"]
    assert c.patch(f"/api/v1/examinations/{pk}/", {"description": "Teacher eligibility"}).status_code == 200
    assert c.delete(f"/api/v1/examinations/{pk}/").status_code == 204
    actions = list(AdminActivityLog.objects.order_by("created_at").values_list("action", flat=True))
    assert actions == ["create_examination", "update_examination", "delete_examination"]


def test_duplicate_name_case_insensitive_and_unique_slug(auth, admin_user):
    c = auth(admin_user)
    assert c.post("/api/v1/examinations/", {"name": "CET"}).status_code == 201
    assert c.post("/api/v1/examinations/", {"name": "cet"}).status_code == 400
    assert c.post("/api/v1/examinations/", {"name": "C.E.T"}).status_code == 201
    assert Examination.objects.filter(slug__startswith="cet").count() == 2


def test_students_do_not_see_inactive_exams(auth, student, admin_user):
    Examination.objects.create(name="Old", status="inactive")
    Examination.objects.create(name="Live")
    assert auth(student).get("/api/v1/examinations/").data["count"] == 1
    assert auth(admin_user).get("/api/v1/examinations/").data["count"] == 2


def test_moderator_needs_explicit_taxonomy_permission(auth, make_user):
    plain = make_user("moderator", moderator_permissions=["review_papers"])
    allowed = make_user("moderator", moderator_permissions=["manage_taxonomy"])
    assert auth(plain).post("/api/v1/examinations/", {"name": "A"}).status_code == 403
    assert auth(allowed).post("/api/v1/examinations/", {"name": "A"}).status_code == 201


def test_search_filter_pagination(auth, admin_user):
    for i in range(25):
        Examination.objects.create(name=f"Exam {i:02d}", status="active" if i % 2 else "inactive")
    c = auth(admin_user)
    r = c.get("/api/v1/examinations/?page_size=10")
    assert r.data["count"] == 25 and len(r.data["results"]) == 10 and r.data["next"]
    assert c.get("/api/v1/examinations/?search=Exam 07").data["count"] == 1
    assert c.get("/api/v1/examinations/?status=inactive").data["count"] == 13
    assert len(c.get("/api/v1/examinations/?page_size=1000").data["results"]) == 25    # capped at max


def test_subjects_and_topics_hierarchy(auth, admin_user):
    c = auth(admin_user)
    ex = c.post("/api/v1/examinations/", {"name": "RSSB"}).data["id"]
    s = c.post("/api/v1/subjects/", {"name": "Rajasthan GK", "examination": ex})
    assert s.status_code == 201
    assert c.post("/api/v1/subjects/", {"name": "rajasthan gk", "examination": ex}).status_code == 400
    t = c.post("/api/v1/topics/", {"name": "Folk Dances", "subject": s.data["id"]})
    assert t.status_code == 201 and t.data["subject_name"] == "Rajasthan GK"
    assert c.post("/api/v1/topics/", {"name": "FOLK DANCES", "subject": s.data["id"]}).status_code == 400
    assert c.get(f"/api/v1/subjects/?examination={ex}").data["count"] == 1
    assert c.get(f"/api/v1/topics/?subject__examination={ex}").data["count"] == 1


def test_protected_delete_returns_409_not_500(auth, admin_user):
    ex = Examination.objects.create(name="LDC")
    subj = Subject.objects.create(name="Hindi", examination=ex)
    Topic.objects.create(name="Grammar", subject=subj)
    c = auth(admin_user)
    assert c.delete(f"/api/v1/examinations/{ex.pk}/").status_code == 409
    assert c.delete(f"/api/v1/subjects/{subj.pk}/").status_code == 409
    assert c.delete(f"/api/v1/subjects/{subj.pk}/").data["error"]["code"] == "protected"


def test_student_cannot_modify_taxonomy(auth, student):
    ex = Examination.objects.create(name="Police")
    c = auth(student)
    assert c.post("/api/v1/subjects/", {"name": "GK", "examination": str(ex.pk)}).status_code == 403
    assert c.get("/api/v1/subjects/").status_code == 200
