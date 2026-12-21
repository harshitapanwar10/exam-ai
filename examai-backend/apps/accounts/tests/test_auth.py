import itertools
import re

import pytest
from django.core import mail
from django.test import override_settings

from apps.accounts.models import User
from apps.accounts.otp import MemoryProvider

pytestmark = pytest.mark.django_db
REG = {"full_name": "Asha Sharma", "username": "asha_s", "email": "Asha@Example.com", "password": "Tr1cky-Passw0rd!"}


_phones = itertools.count(9000000001)


def register(client, phone=None, **over):
    """Full 3-step flow: send OTP -> verify OTP (code read from the test SMS outbox) -> complete registration."""
    from django.core.cache import cache
    phone = phone or str(next(_phones))
    cache.clear()     # keep these helper calls from eating the auth rate-limit budget of the test itself
    assert client.post("/api/v1/auth/register/otp/send/", {"phone": phone}).status_code == 200
    code = MemoryProvider.sent[-1][1]
    v = client.post("/api/v1/auth/register/otp/verify/", {"phone": phone, "code": code})
    assert v.status_code == 200
    body = {**REG, "confirm_password": over.get("password", REG["password"]), "verification_token": v.data["verification_token"], **over}
    return client.post("/api/v1/auth/register/", body)


def test_register_creates_student_with_hashed_password_and_profile(client):
    r = register(client)
    assert r.status_code == 201
    assert r.data["role"] == "student" and r.data["email"] == "asha@example.com"
    u = User.objects.get(username="asha_s")
    assert u.password != REG["password"] and u.password.startswith(("pbkdf2", "md5"))   # never plain text
    assert u.profile.preferred_language == "en"
    assert "password" not in r.data


def test_register_cannot_choose_role(client):
    r = register(client, role="superuser")
    assert r.status_code == 201 and User.objects.get(username="asha_s").role == "student"


@pytest.mark.parametrize("over,field", [
    ({"password": "short"}, "password"), ({"password": "12345678"}, "password"),
    ({"password": "password"}, "password"), ({"email": "not-an-email"}, "email"),
    ({"username": "a b"}, "username"), ({"full_name": ""}, "full_name"),
])
def test_register_validation(client, over, field):
    r = register(client, **over)
    assert r.status_code == 400
    assert r.data["error"]["code"] == "validation_error" and field in r.data["error"]["details"]


def test_register_duplicate_email_case_insensitive_and_username(client):
    assert register(client).status_code == 201
    assert register(client, username="other", email="ASHA@example.COM").status_code == 400
    assert register(client, username="ASHA_S", email="x@example.com").status_code == 400


def test_login_with_email_and_username_returns_tokens(client):
    register(client)
    for ident in ("asha@example.com", "ASHA_S"):
        r = client.post("/api/v1/auth/login/", {"identifier": ident, "password": REG["password"]})
        assert r.status_code == 200 and r.data["access"] and r.data["refresh"]
    assert User.objects.get(username="asha_s").last_login is not None


def test_login_wrong_password_and_unknown_user_same_error(client):
    register(client)
    a = client.post("/api/v1/auth/login/", {"identifier": "asha_s", "password": "nope-nope-1"})
    b = client.post("/api/v1/auth/login/", {"identifier": "ghost", "password": "nope-nope-1"})
    assert a.status_code == b.status_code == 401
    assert a.data["error"]["message"] == b.data["error"]["message"]


def test_login_rate_limited(client):
    register(client)
    codes = [client.post("/api/v1/auth/login/", {"identifier": "asha_s", "password": "bad-bad-bad1"}).status_code
             for _ in range(12)]
    assert 429 in codes


def test_jwt_protects_endpoints_and_me_works(client, auth, student):
    assert client.get("/api/v1/users/me/").status_code == 401
    assert client.get("/api/v1/users/me/", HTTP_AUTHORIZATION="Bearer garbage").status_code == 401
    r = auth(student).get("/api/v1/users/me/")
    assert r.status_code == 200 and r.data["email"] == student.email


def test_refresh_rotates_and_logout_blacklists(client):
    register(client)
    tokens = client.post("/api/v1/auth/login/", {"identifier": "asha_s", "password": REG["password"]}).data
    r = client.post("/api/v1/auth/token/refresh/", {"refresh": tokens["refresh"]})
    assert r.status_code == 200 and r.data["refresh"] != tokens["refresh"]
    # old (rotated) refresh token is now blacklisted
    assert client.post("/api/v1/auth/token/refresh/", {"refresh": tokens["refresh"]}).status_code == 401
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
    assert client.post("/api/v1/auth/logout/", {"refresh": r.data["refresh"]}).status_code == 204
    client.credentials()
    assert client.post("/api/v1/auth/token/refresh/", {"refresh": r.data["refresh"]}).status_code == 401


def test_suspended_user_loses_access_immediately_even_with_valid_token(auth, student):
    c = auth(student)
    assert c.get("/api/v1/users/me/").status_code == 200
    student.status = "suspended"; student.save()
    r = c.get("/api/v1/users/me/")
    assert r.status_code == 401
    assert User.objects.get(pk=student.pk).status == "suspended"


def test_suspended_cannot_login_or_refresh(client):
    register(client)
    tokens = client.post("/api/v1/auth/login/", {"identifier": "asha_s", "password": REG["password"]}).data
    User.objects.filter(username="asha_s").update(status="suspended")
    assert client.post("/api/v1/auth/login/", {"identifier": "asha_s", "password": REG["password"]}).status_code == 401
    assert client.post("/api/v1/auth/token/refresh/", {"refresh": tokens["refresh"]}).status_code == 401


@override_settings(REQUIRE_EMAIL_VERIFICATION=True)
def test_email_verification_flow(client, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        register(client)
    User.objects.filter(username="asha_s").update(phone_verified=False)   # an account relying on email verification only
    r = client.post("/api/v1/auth/login/", {"identifier": "asha_s", "password": REG["password"]})
    assert r.status_code == 401 and r.data["error"]["code"] == "email_not_verified"
    token = re.search(r"token=([^\s&]+)", mail.outbox[-1].body).group(1)
    from urllib.parse import unquote
    assert client.post("/api/v1/auth/email/verify/", {"token": unquote(token)}).status_code == 200
    assert client.post("/api/v1/auth/login/", {"identifier": "asha_s", "password": REG["password"]}).status_code == 200
    assert client.post("/api/v1/auth/email/verify/", {"token": "tampered"}).status_code == 400


def test_forgot_password_does_not_reveal_accounts(client):
    register(client)
    mail.outbox.clear()
    a = client.post("/api/v1/auth/password/forgot/", {"email": "asha@example.com"})
    n_known = len(mail.outbox)
    b = client.post("/api/v1/auth/password/forgot/", {"email": "nobody@example.com"})
    assert a.status_code == b.status_code == 200 and a.data == b.data
    assert n_known == 1 and len(mail.outbox) == 1


def test_password_reset_flow_single_use_and_revokes_tokens(client):
    register(client)
    tokens = client.post("/api/v1/auth/login/", {"identifier": "asha_s", "password": REG["password"]}).data
    mail.outbox.clear()
    client.post("/api/v1/auth/password/forgot/", {"email": "asha@example.com"})
    from urllib.parse import parse_qs, urlparse
    link = re.search(r"https?://\S+", mail.outbox[0].body).group(0)
    q = parse_qs(urlparse(link).query)
    payload = {"uid": q["uid"][0], "token": q["token"][0], "new_password": "Brand-New-Pass-9"}
    assert client.post("/api/v1/auth/password/reset/", {**payload, "new_password": "123"}).status_code == 400
    assert client.post("/api/v1/auth/password/reset/", payload).status_code == 200
    assert client.post("/api/v1/auth/password/reset/", payload).status_code == 400            # token is single use
    assert client.post("/api/v1/auth/token/refresh/", {"refresh": tokens["refresh"]}).status_code == 401
    assert client.post("/api/v1/auth/login/", {"identifier": "asha_s", "password": "Brand-New-Pass-9"}).status_code == 200
    assert client.post("/api/v1/auth/password/reset/", {**payload, "uid": "bogus"}).status_code == 400


def test_change_password(auth, student, client):
    c = auth(student)
    assert c.post("/api/v1/auth/password/change/", {"old_password": "wrong", "new_password": "Another-Pass-77"}).status_code == 400
    assert c.post("/api/v1/auth/password/change/", {"old_password": "Str0ng-Pass-123", "new_password": "weak"}).status_code == 400
    assert c.post("/api/v1/auth/password/change/", {"old_password": "Str0ng-Pass-123", "new_password": "Another-Pass-77"}).status_code == 200
    assert client.post("/api/v1/auth/login/", {"identifier": student.username, "password": "Another-Pass-77"}).status_code == 200


def test_update_profile_and_privacy_fields(auth, student):
    from apps.examinations.models import Examination
    exam = Examination.objects.create(name="RPSC")
    c = auth(student)
    r = c.patch("/api/v1/users/me/", {"full_name": "New Name", "profile": {
        "preferred_language": "hi", "show_on_leaderboard": False, "display_name": "Topper",
        "target_examinations": [str(exam.pk)], "preparation_status": "advanced"}})
    assert r.status_code == 200
    assert r.data["full_name"] == "New Name" and r.data["profile"]["preferred_language"] == "hi"
    assert r.data["profile"]["show_on_leaderboard"] is False and [str(x) for x in r.data["profile"]["target_examinations"]] == [str(exam.pk)]


def test_user_cannot_escalate_role_or_status_via_profile_update(auth, student):
    r = auth(student).patch("/api/v1/users/me/", {"role": "superuser", "status": "active", "is_staff": True,
                                                  "moderator_permissions": ["manage_users"]})
    assert r.status_code == 200
    student.refresh_from_db()
    assert student.role == "student" and not student.is_staff and student.moderator_permissions == []


def test_deactivate_account(auth, student, client):
    c = auth(student)
    assert c.post("/api/v1/users/me/deactivate/", {"password": "wrong"}).status_code == 400
    assert c.post("/api/v1/users/me/deactivate/", {"password": "Str0ng-Pass-123"}).status_code == 204
    student.refresh_from_db()
    assert student.status == "deactivated" and not student.is_active
    assert c.get("/api/v1/users/me/").status_code == 401
    assert client.post("/api/v1/auth/login/", {"identifier": student.username, "password": "Str0ng-Pass-123"}).status_code == 401
