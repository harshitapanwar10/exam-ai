import csv
import io

import pytest

from apps.accounts.models import LoginEvent, User
from apps.core.models import AdminActivityLog
from apps.question_papers.models import UploadedPaper
from apps.test_attempts.tests.conftest import make_test
from apps.test_series.tests.conftest import make_paper

pytestmark = pytest.mark.django_db
AD = "/api/v1/admin/"


def test_stats_have_registrations_totals_and_active_users(auth, admin_user, make_user, client):
    u = make_user(phone="+919800000001")
    client.post("/api/v1/auth/login/", {"identifier": u.username, "password": "Str0ng-Pass-123"})
    client.post("/api/v1/auth/login/", {"identifier": u.username, "password": "bad-bad-bad1"})
    r = auth(admin_user).get(AD + "stats/").data
    assert r["users"]["total"] >= 2 and r["users"]["active"] >= 1
    assert sum(x["count"] for x in r["registrations"]["daily_last_30_days"]) == r["users"]["total"]
    assert r["registrations"]["monthly_last_12_months"]
    assert set(r["totals"]) == {"uploaded_papers", "extracted_questions", "test_series", "attempts"}
    assert r["failed_logins_last_24h"] == 1


def test_search_by_phone_name_username(auth, admin_user, make_user):
    make_user(phone="+919811122233", username="searchme", full_name="Zorro Findable")
    c = auth(admin_user)
    for q in ("9811122233", "searchme", "Zorro"):
        assert [x["username"] for x in c.get(AD + "users/", {"search": q}).data["results"]] == ["searchme"]


def test_user_overview_shows_uploads_and_results(auth, admin_user, student):
    make_paper(student)
    r = auth(admin_user).get(f"{AD}users/{student.pk}/overview/")
    assert r.status_code == 200 and r.data["counts"]["papers"] == 1 and r.data["papers"][0]["title"]
    assert "results" in r.data and "recent_logins" in r.data


def test_overview_denied_to_students_and_moderators_without_perm(auth, student, make_user):
    other = make_user()
    assert auth(student).get(f"{AD}users/{other.pk}/overview/").status_code == 403
    mod = make_user("moderator", moderator_permissions=["review_reports"])
    assert auth(mod).get(f"{AD}users/{other.pk}/overview/").status_code == 403


def test_csv_export_is_filtered_and_formula_safe(auth, admin_user, make_user, student):
    make_user(username="evil_user", full_name="=HYPERLINK(\"http://x\")", phone="+919800000002")
    c = auth(admin_user)
    r = c.get(AD + "users/export/", {"search": "evil_user"})
    assert r.status_code == 200 and r["Content-Type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert rows[0][:3] == ["id", "username", "full_name"] and len(rows) == 2
    assert rows[1][2].startswith("'=") and "password" not in ",".join(rows[0])
    assert AdminActivityLog.objects.filter(action="export_users").exists()
    assert auth(student).get(AD + "users/export/").status_code == 403


def test_delete_user_requires_confirmation_and_removes_data(auth, admin_user, make_user, student):
    victim = make_user(username="to_delete")
    make_paper(victim)
    c = auth(admin_user)
    assert c.delete(f"{AD}users/{victim.pk}/", {}, format="json").status_code == 400
    assert c.delete(f"{AD}users/{victim.pk}/", {"confirm_username": "wrong"}, format="json").status_code == 400
    assert User.objects.filter(pk=victim.pk).exists()
    assert c.delete(f"{AD}users/{victim.pk}/", {"confirm_username": "TO_DELETE"}, format="json").status_code == 204
    assert not User.objects.filter(pk=victim.pk).exists() and not UploadedPaper.objects.filter(uploaded_by_id=victim.pk).exists()
    assert AdminActivityLog.objects.filter(action="delete_user").exists()


def test_delete_user_guards(auth, admin_user, make_user, student):
    su = make_user("superuser")
    adm = auth(admin_user)
    assert adm.delete(f"{AD}users/{admin_user.pk}/", {"confirm_username": admin_user.username}, format="json").json()["error"]["code"] == "self_change"
    assert adm.delete(f"{AD}users/{su.pk}/", {"confirm_username": su.username}, format="json").status_code == 403
    other_admin = make_user("administrator")
    assert adm.delete(f"{AD}users/{other_admin.pk}/", {"confirm_username": other_admin.username}, format="json").status_code == 403
    assert auth(student).delete(f"{AD}users/{admin_user.pk}/", {"confirm_username": admin_user.username}, format="json").status_code == 403
    mod = make_user("moderator", moderator_permissions=["manage_users"])
    assert auth(mod).delete(f"{AD}users/{student.pk}/", {"confirm_username": student.username}, format="json").status_code == 403
    assert auth(su).delete(f"{AD}users/{other_admin.pk}/", {"confirm_username": other_admin.username}, format="json").status_code == 204


def test_login_history_admin_only(auth, admin_user, student, client):
    client.post("/api/v1/auth/login/", {"identifier": student.username, "password": "Str0ng-Pass-123"})
    client.post("/api/v1/auth/login/", {"identifier": "ghost", "password": "nope-nope-1"})
    c = auth(admin_user)
    assert c.get(AD + "login-history/").data["count"] == 2
    bad = c.get(AD + "login-history/", {"success": "false"}).data["results"]
    assert len(bad) == 1 and bad[0]["identifier"] == "ghost" and bad[0]["username"] is None
    assert auth(student).get(AD + "login-history/").status_code == 403
    assert LoginEvent.objects.count() == 2


def test_admin_paper_management_filter_questions_delete(auth, admin_user, student, make_user):
    paper = make_paper(student)
    other = make_paper(make_user())
    c = auth(admin_user)
    ids = [p["id"] for p in c.get(AD + "papers/", {"uploaded_by": str(student.pk)}).data["results"]]
    assert ids == [str(paper.pk)]
    qs = c.get(f"{AD}papers/{paper.pk}/questions/")
    assert qs.status_code == 200 and isinstance(qs.data, list)
    assert c.delete(f"{AD}papers/{paper.pk}/").status_code == 204
    assert UploadedPaper.objects.filter(pk=other.pk).exists() and not UploadedPaper.objects.filter(pk=paper.pk).exists()
    assert auth(student).delete(f"{AD}papers/{other.pk}/").status_code == 403


def test_admin_results_monitor(auth, admin_user, student):
    assert auth(admin_user).get(AD + "results/").status_code == 200
    assert auth(student).get(AD + "results/").status_code == 403
