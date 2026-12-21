"""Cross-endpoint access checks: anonymous / student / moderator / administrator, plus login behaviour."""
import pytest

from apps.examinations.models import Examination

PW = "Str0ng-Pass-123"

PROTECTED_GET = ["/api/v1/users/me/", "/api/v1/examinations/", "/api/v1/subjects/", "/api/v1/topics/",
                 "/api/v1/papers/", "/api/v1/questions/", "/api/v1/questions/saved/",
                 "/api/v1/questions/wrong-answers/", "/api/v1/notifications/", "/api/v1/notifications/unread-count/"]


@pytest.mark.django_db
class TestLogin:
    def test_correct_login_by_email_and_username(self, client, student):
        for ident in (student.email, student.username):
            r = client.post("/api/v1/auth/login/", {"identifier": ident, "password": PW})
            assert r.status_code == 200 and r.data["access"] and r.data["refresh"]

    @pytest.mark.parametrize("body", [
        {"identifier": "STUDENT", "password": "wrong-pass-1"},
        {"identifier": "nobody", "password": PW},
        {"identifier": "", "password": PW},
        {"password": PW},
        {},
    ])
    def test_incorrect_login_is_rejected(self, client, student, body):
        if body.get("identifier") == "STUDENT":
            body = {**body, "identifier": student.username}
        r = client.post("/api/v1/auth/login/", body)
        assert r.status_code in (400, 401)
        assert "access" not in r.data

    def test_wrong_credentials_are_401_with_standard_error_body(self, client, student):
        r = client.post("/api/v1/auth/login/", {"identifier": student.username, "password": "bad-bad-bad1"})
        assert r.status_code == 401
        assert r.json()["error"]["code"]

    def test_issued_token_works_and_tampered_does_not(self, client, student):
        tok = client.post("/api/v1/auth/login/", {"identifier": student.username, "password": PW}).data["access"]
        assert client.get("/api/v1/users/me/", HTTP_AUTHORIZATION=f"Bearer {tok}").status_code == 200
        assert client.get("/api/v1/users/me/", HTTP_AUTHORIZATION=f"Bearer {tok[:-3]}abc").status_code == 401
        assert client.get("/api/v1/users/me/", HTTP_AUTHORIZATION=f"Token {tok}").status_code == 401

    def test_refresh_token_cannot_be_used_as_access(self, client, student):
        ref = client.post("/api/v1/auth/login/", {"identifier": student.username, "password": PW}).data["refresh"]
        assert client.get("/api/v1/users/me/", HTTP_AUTHORIZATION=f"Bearer {ref}").status_code == 401


@pytest.mark.django_db
class TestAnonymous:
    @pytest.mark.parametrize("url", PROTECTED_GET)
    def test_anonymous_get_is_401(self, client, url):
        assert client.get(url).status_code == 401

    @pytest.mark.parametrize("url", ["/api/v1/papers/", "/api/v1/examinations/", "/api/v1/questions/saved/"])
    def test_anonymous_post_is_401(self, client, url):
        assert client.post(url, {}, format="json").status_code == 401

    def test_public_endpoints_open(self, client):
        assert client.get("/api/v1/health/").status_code == 200
        assert client.get("/api/docs/").status_code == 200
        assert client.get("/api/schema/").status_code == 200


@pytest.mark.django_db
class TestStudent:
    @pytest.mark.parametrize("url", PROTECTED_GET)
    def test_student_can_read_own_areas(self, auth, student, url):
        assert auth(student).get(url).status_code == 200

    def test_student_cannot_write_taxonomy(self, auth, student):
        c = auth(student)
        assert c.post("/api/v1/examinations/", {"name": "X"}, format="json").status_code == 403
        exam = Examination.objects.create(name="RPSC")
        assert c.patch(f"/api/v1/examinations/{exam.pk}/", {"name": "Hack"}, format="json").status_code == 403
        assert c.delete(f"/api/v1/examinations/{exam.pk}/").status_code == 403
        exam.refresh_from_db()
        assert exam.name == "RPSC"

    def test_student_cannot_escalate(self, auth, student):
        auth(student).patch("/api/v1/users/me/", {"role": "administrator"}, format="json")
        student.refresh_from_db()
        assert student.role == "student"

    def test_student_cannot_see_or_edit_others_questions(self, auth, student, make_user):
        from apps.questions.models import Question
        other = make_user("student")
        q = Question.objects.create(created_by=other, origin="manual", text_en="Private?")
        c = auth(student)
        assert c.get("/api/v1/questions/").data["results"] == []
        assert c.get(f"/api/v1/questions/{q.pk}/").status_code == 404
        assert c.patch(f"/api/v1/questions/{q.pk}/", {"text_en": "x"}, format="json").status_code == 404
        assert c.delete(f"/api/v1/questions/{q.pk}/").status_code == 404

    def test_student_cannot_verify_answers(self, auth, student):
        from apps.questions.models import Question, QuestionOption
        q = Question.objects.create(created_by=student, origin="manual", text_en="2+2?")
        QuestionOption.objects.create(question=q, label="A", text_en="4")
        QuestionOption.objects.create(question=q, label="B", text_en="5")
        c = auth(student)
        assert c.put(f"/api/v1/questions/{q.pk}/answer/", {"correct_option": "A", "reason": "obvious"},
                     format="json").status_code == 200       # owner may correct own question
        r = c.post(f"/api/v1/questions/{q.pk}/verify/", {"status": "officially_verified", "references": [
            {"source_title": "RPSC", "source_url": "https://rpsc.rajasthan.gov.in/key.pdf"}]}, format="json")
        assert r.status_code == 403
        q.answer.refresh_from_db()
        assert q.answer.verification_status == "corrected"

    def test_student_cannot_open_another_users_paper(self, auth, student, make_user):
        from apps.question_papers.models import UploadedPaper
        other = make_user("student")
        p = UploadedPaper.objects.create(uploaded_by=other, title="theirs", original_filename="a.pdf",
                                         storage_location="papers/x", file_format="pdf", file_size=1, content_hash="0" * 64)
        c = auth(student)
        assert c.get(f"/api/v1/papers/{p.pk}/").status_code in (403, 404)
        assert c.delete(f"/api/v1/papers/{p.pk}/").status_code in (403, 404)
        assert UploadedPaper.objects.filter(pk=p.pk).exists()


@pytest.mark.django_db
class TestAdminAndModerator:
    def test_admin_can_manage_taxonomy(self, auth, admin_user):
        c = auth(admin_user)
        r = c.post("/api/v1/examinations/", {"name": "REET"}, format="json")
        assert r.status_code == 201
        assert c.patch(f"/api/v1/examinations/{r.data['id']}/", {"name": "REET Level 1"}, format="json").status_code == 200
        assert c.delete(f"/api/v1/examinations/{r.data['id']}/").status_code == 204

    def test_admin_sees_all_questions_and_can_verify_with_official_source(self, auth, admin_user, make_user):
        from apps.questions.models import Question, QuestionOption
        owner = make_user("student")
        q = Question.objects.create(created_by=owner, origin="manual", text_en="Capital of Rajasthan?")
        QuestionOption.objects.create(question=q, label="A", text_en="Jaipur")
        QuestionOption.objects.create(question=q, label="B", text_en="Jodhpur")
        from apps.questions.models import CorrectAnswer
        from apps.questions.services import apply_answer
        apply_answer(q, option="A", status="ai_suggested", source="ai", change_type="ai_generated", user=None)
        c = auth(admin_user)
        assert c.get(f"/api/v1/questions/{q.pk}/").status_code == 200
        r = c.post(f"/api/v1/questions/{q.pk}/verify/", {"status": "officially_verified", "references": [
            {"source_title": "RPSC key", "source_url": "https://rpsc.rajasthan.gov.in/key.pdf"}]}, format="json")
        assert r.status_code == 200 and r.data["answer"]["verification_status"] == "officially_verified"
        # a question whose only source is a non-official site can never become officially_verified
        q2 = Question.objects.create(created_by=owner, origin="manual", text_en="Another?")
        QuestionOption.objects.create(question=q2, label="A", text_en="x")
        QuestionOption.objects.create(question=q2, label="B", text_en="y")
        apply_answer(q2, option="A", status="ai_suggested", source="ai", change_type="ai_generated", user=None)
        bad = c.post(f"/api/v1/questions/{q2.pk}/verify/", {"status": "officially_verified", "references": [
            {"source_title": "blog", "source_url": "https://random-blog.example.com/a"}]}, format="json")
        assert bad.status_code == 400 and bad.json()["error"]["code"] == "official_source_required"
        q2.answer.refresh_from_db()
        assert q2.answer.verification_status == "ai_suggested"
        assert c.get(f"/api/v1/questions/{q.pk}/history/").status_code == 200

    def test_moderator_has_assigned_permissions_only(self, auth, make_user, student):
        mod = make_user("moderator", moderator_permissions=["review_papers"])
        c = auth(mod)
        assert c.post("/api/v1/examinations/", {"name": "Z"}, format="json").status_code == 403
        assert c.get("/api/v1/questions/").status_code == 200
