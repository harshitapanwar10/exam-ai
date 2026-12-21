import pytest

from apps.core.models import AdminActivityLog
from apps.leaderboards.models import LeaderboardExclusion
from apps.moderation.models import ModerationHistory, UserReport
from apps.test_attempts.tests.conftest import make_test, tq_ids
from apps.test_series.tests.conftest import make_paper

pytestmark = pytest.mark.django_db
AD = "/api/v1/admin/"
A = "/api/v1/attempts/"


def finish(c, test):
    a = c.post(A + "start/", {"test": str(test.pk)}, format="json").data
    c.post(f"{A}{a['id']}/submit/", {}, format="json")


# ------------------------------------------------------------------ access control for every admin endpoint
ADMIN_GETS = ["users/", "papers/", "tests/", "reports/", "ai-logs/", "activity-logs/", "stats/", "leaderboard-exclusions/"]


@pytest.mark.parametrize("path", ADMIN_GETS)
def test_admin_api_requires_staff(client, auth, student, admin_user, path):
    assert client.get(AD + path).status_code == 401
    assert auth(student).get(AD + path).status_code == 403
    assert auth(admin_user).get(AD + path).status_code == 200


def test_moderator_sees_only_assigned_admin_areas(auth, make_user):
    mod = make_user("moderator", moderator_permissions=["review_reports", "view_stats"])
    c = auth(mod)
    assert c.get(AD + "reports/").status_code == 200 and c.get(AD + "stats/").status_code == 200
    for p in ("users/", "papers/", "tests/", "ai-logs/", "leaderboard-exclusions/", "activity-logs/"):
        assert c.get(AD + p).status_code == 403, p


# ------------------------------------------------------------------ user management
def test_user_management_rules(auth, student, make_user, admin_user):
    adm = auth(admin_user)
    r = adm.patch(f"{AD}users/{student.pk}/state/", {"status": "suspended"}, format="json")
    assert r.status_code == 200 and r.data["status"] == "suspended"
    assert auth(student).get("/api/v1/users/me/").status_code == 401                 # suspended users lose access at once
    assert adm.patch(f"{AD}users/{admin_user.pk}/state/", {"status": "suspended"}, format="json").json()["error"]["code"] == "self_change"
    assert adm.patch(f"{AD}users/{student.pk}/state/", {}, format="json").status_code == 400
    assert adm.patch(f"{AD}users/{student.pk}/state/", {"role": "superuser"}, format="json").status_code == 403    # admin cannot mint superusers
    m = adm.patch(f"{AD}users/{student.pk}/state/", {"status": "active", "role": "moderator", "moderator_permissions": ["review_reports"]}, format="json")
    assert m.data["role"] == "moderator" and m.data["moderator_permissions"] == ["review_reports"]
    assert adm.patch(f"{AD}users/{student.pk}/state/", {"moderator_permissions": ["fly"]}, format="json").json()["error"]["code"] == "unknown_permission"
    back = adm.patch(f"{AD}users/{student.pk}/state/", {"role": "student"}, format="json")
    assert back.data["moderator_permissions"] == []                                  # permissions never outlive the moderator role
    su = make_user("superuser")
    assert adm.patch(f"{AD}users/{su.pk}/state/", {"status": "suspended"}, format="json").status_code == 403
    assert auth(su).patch(f"{AD}users/{student.pk}/state/", {"role": "administrator"}, format="json").status_code == 200
    assert AdminActivityLog.objects.filter(action="update_user", actor=admin_user).exists()


def test_user_search_and_filter(auth, student, admin_user):
    c = auth(admin_user)
    assert str(student.pk) in [u["id"] for u in c.get(f"{AD}users/?search={student.email}").data["results"]]
    assert c.get(AD + "users/?role=administrator").data["count"] == 1
    assert "password" not in str(c.get(f"{AD}users/{student.pk}/").data)


# ------------------------------------------------------------------ paper + test review
def test_paper_review(auth, student, admin_user, moderator):
    paper = make_paper(student, 3)
    r = auth(admin_user).post(f"{AD}papers/{paper.pk}/review/", {"approve": False}, format="json")
    assert r.json()["error"]["code"] == "reason_required"
    r = auth(moderator).post(f"{AD}papers/{paper.pk}/review/", {"approve": True, "note": "good"}, format="json")
    assert r.status_code == 200 and r.data["publication_status"] == "published" and r.data["status"] == "published"
    assert auth(admin_user).post(f"{AD}papers/{paper.pk}/review/", {"approve": True}, format="json").json()["error"]["code"] == "already_published"
    assert student.notifications.filter(title="Your paper was approved").exists()
    assert AdminActivityLog.objects.filter(action="approve_paper").exists()
    busy = make_paper(student, 1, status="processing")
    assert auth(admin_user).post(f"{AD}papers/{busy.pk}/review/", {"approve": True}, format="json").json()["error"]["code"] == "paper_not_ready"


def test_approved_paper_questions_become_selectable_for_other_students(auth, student, make_user, admin_user):
    paper = make_paper(student, 3)
    other = make_user("student"); c = auth(other)
    assert c.post("/api/v1/tests/generate/", {"count": 3}, format="json").status_code == 400
    auth(admin_user).post(f"{AD}papers/{paper.pk}/review/", {"approve": True}, format="json")
    assert c.post("/api/v1/tests/generate/", {"count": 3}, format="json").status_code == 201


def test_test_review_flow(auth, student, moderator, make_user):
    test = make_test(student, n=3, answers=("A", None, None), visibility="public", status="draft")
    c = auth(student)
    assert c.post(f"/api/v1/tests/{test.pk}/publish/").data["test"]["publication_status"] == "pending_approval"
    mod = auth(moderator)
    assert mod.get(AD + "tests/?publication_status=pending_approval").data["count"] == 1
    assert mod.post(f"{AD}tests/{test.pk}/review/", {"approve": False}, format="json").json()["error"]["code"] == "reason_required"
    assert mod.post(f"{AD}tests/{test.pk}/review/", {"approve": True, "note": "ok"}, format="json").data["publication_status"] == "published"
    assert AdminActivityLog.objects.filter(action="approve_test", actor=moderator).exists()
    assert mod.post(f"{AD}tests/{test.pk}/review/", {"approve": True}, format="json").status_code == 409


# ------------------------------------------------------------------ reports
def test_report_lifecycle_and_privacy(auth, student, make_user, moderator):
    test = make_test(student, visibility="public")
    q = test.test_questions.first().question
    other = make_user("student"); c = auth(other)
    r = c.post("/api/v1/reports/", {"target_type": "question", "target_id": str(q.pk), "reason": "wrong_answer", "details": "key is B"}, format="json")
    assert r.status_code == 201 and r.data["status"] == "open"
    dup = c.post("/api/v1/reports/", {"target_type": "question", "target_id": str(q.pk), "reason": "wrong_answer"}, format="json")
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "duplicate_report"
    assert c.post("/api/v1/reports/", {"target_type": "other", "target_id": str(q.pk), "reason": "other"}, format="json").json()["error"]["code"] == "details_required"
    secret = make_test(make_user("student"))                                       # private test of someone else
    assert c.post("/api/v1/reports/", {"target_type": "test", "target_id": str(secret.pk), "reason": "other", "details": "x"}, format="json").status_code == 404
    assert c.get("/api/v1/reports/").data["count"] == 1 and auth(student).get("/api/v1/reports/").data["count"] == 0
    m = auth(moderator); rid = r.data["id"]
    assert m.get(AD + "reports/?status=open").data["count"] == 1
    assert m.post(f"{AD}reports/{rid}/handle/", {"status": "reviewing"}, format="json").data["status"] == "reviewing"
    assert m.post(f"{AD}reports/{rid}/handle/", {"status": "resolved"}, format="json").json()["error"]["code"] == "note_required"
    done = m.post(f"{AD}reports/{rid}/handle/", {"status": "resolved", "note": "Key fixed"}, format="json").data
    assert done["status"] == "resolved" and [h["to_status"] for h in done["history"]] == ["reviewing", "resolved"]
    assert m.post(f"{AD}reports/{rid}/handle/", {"status": "dismissed", "note": "x"}, format="json").json()["error"]["code"] == "report_closed"
    assert other.notifications.filter(type="report_update").exists()
    assert ModerationHistory.objects.count() == 2
    assert c.post(f"{AD}reports/{rid}/handle/", {"status": "resolved", "note": "x"}, format="json").status_code == 403
    assert c.post("/api/v1/reports/", {"target_type": "question", "target_id": str(q.pk), "reason": "wrong_answer"}, format="json").status_code == 201   # new report allowed once closed


def test_report_validation(auth, student):
    c = auth(student)
    assert c.post("/api/v1/reports/", {"target_type": "nope", "target_id": "x", "reason": "other"}, format="json").status_code == 400
    assert c.post("/api/v1/reports/", {}, format="json").status_code == 400


# ------------------------------------------------------------------ feedback
def test_feedback_requires_finished_attempt_and_upserts(auth, student, make_user):
    test = make_test(student, visibility="public")
    u = make_user("student", first_name="Asha"); c = auth(u)
    fb = {"test": str(test.pk), "rating": 4, "comment": "Good"}
    assert c.post("/api/v1/feedback/", fb, format="json").json()["error"]["code"] == "attempt_required"
    finish(c, test)
    assert c.post("/api/v1/feedback/", fb, format="json").status_code == 201
    assert c.post("/api/v1/feedback/", {**fb, "rating": 2}, format="json").status_code == 200
    for bad in (0, 6, "x"):
        assert c.post("/api/v1/feedback/", {**fb, "rating": bad}, format="json").status_code == 400
    rows = c.get(f"/api/v1/feedback/?test={test.pk}").data["results"]
    assert len(rows) == 1 and rows[0]["rating"] == 2 and rows[0]["author"] == "Asha" and "email" not in str(rows[0])
    u.profile.show_on_leaderboard = False; u.profile.save()
    assert c.get(f"/api/v1/feedback/?test={test.pk}").data["results"][0]["author"] == "Anonymous"
    assert auth(make_user("student")).post("/api/v1/feedback/", fb, format="json").status_code == 409


# ------------------------------------------------------------------ stats, logs, exclusions
def test_stats_are_real_counts(auth, student, admin_user):
    test = make_test(student); finish(auth(student), test)
    d = auth(admin_user).get(AD + "stats/").data
    assert d["attempts"]["total"] == 1 and d["attempts"]["in_progress"] == 0 and d["users"]["total"] == 2
    assert d["tests"]["published"] == 1 and d["reports_open"] == 0 and d["ai_calls_last_24h"] == 0


def test_activity_log_admin_only_and_ai_logs(auth, student, admin_user, moderator):
    auth(admin_user).patch(f"{AD}users/{student.pk}/state/", {"status": "suspended"}, format="json")
    assert auth(admin_user).get(AD + "activity-logs/?action=update_user").data["count"] == 1
    assert auth(moderator).get(AD + "activity-logs/").status_code == 403


def test_leaderboard_exclusion_endpoints(auth, student, admin_user, make_user):
    mod = make_user("moderator", moderator_permissions=["manage_leaderboard"])
    c = auth(mod)
    assert c.post(AD + "leaderboard-exclusions/", {"user": str(student.pk), "reason": "cheating"}, format="json").status_code == 201
    assert LeaderboardExclusion.objects.filter(user=student).exists() and c.get(AD + "leaderboard-exclusions/").data[0]["reason"] == "cheating"
    assert c.post(AD + "leaderboard-exclusions/", {"user": str(student.pk)}, format="json").status_code == 400
    assert c.delete(f"{AD}leaderboard-exclusions/?user={student.pk}").status_code == 204
    assert c.delete(f"{AD}leaderboard-exclusions/?user={student.pk}").status_code == 404
    assert AdminActivityLog.objects.filter(action__in=["leaderboard_exclude", "leaderboard_include"]).count() == 2
