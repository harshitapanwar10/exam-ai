from datetime import timedelta

import pytest
from django.test import override_settings
from django.utils import timezone

from apps.accounts import otp
from apps.accounts.models import LoginEvent, OTPVerification, User, UserSession
from apps.accounts.otp import MemoryProvider

pytestmark = pytest.mark.django_db
URL = "/api/v1/auth/"
PW = "Tr1cky-Passw0rd!"


@pytest.fixture(autouse=True)
def _outbox():
    MemoryProvider.sent.clear()


def send(client, phone="9876543210"):
    return client.post(URL + "register/otp/send/", {"phone": phone})


def code():
    return MemoryProvider.sent[-1][1]


def reg_body(token, **over):
    return {"verification_token": token, "full_name": "Ravi K", "username": "ravi_k", "password": PW,
            "confirm_password": PW, **over}


def verified_user(client, phone="9876543210", username="ravi_k"):
    send(client, phone)
    tok = client.post(URL + "register/otp/verify/", {"phone": phone, "code": code()}).data["verification_token"]
    assert client.post(URL + "register/", reg_body(tok, username=username)).status_code == 201


def test_otp_sent_normalised_and_only_hash_stored(client):
    r = send(client, "98765 43210")
    assert r.status_code == 200 and r.data["resend_after_seconds"] == 60
    phone, c = MemoryProvider.sent[-1]
    assert phone == "+919876543210" and len(c) == 6 and c.isdigit()
    row = OTPVerification.objects.get()
    assert c not in (row.code_hash, row.phone) and len(row.code_hash) == 64


@pytest.mark.parametrize("bad", ["12345", "abcdefghij", "5876543210", ""])
def test_invalid_phone_rejected(client, bad):
    assert send(client, bad).status_code == 400 and not MemoryProvider.sent


def test_full_registration_flow(client):
    send(client)
    v = client.post(URL + "register/otp/verify/", {"phone": "9876543210", "code": code()})
    assert v.status_code == 200
    r = client.post(URL + "register/", reg_body(v.data["verification_token"]))
    assert r.status_code == 201 and r.data["phone"] == "+919876543210" and r.data["phone_verified"] is True
    u = User.objects.get(username="ravi_k")
    assert u.email is None and u.password != PW and hasattr(u, "profile")


def test_wrong_code_then_lockout_after_max_attempts(client):
    send(client)
    real = code()
    wrong = "000000" if real != "000000" else "111111"
    for _ in range(5):
        assert client.post(URL + "register/otp/verify/", {"phone": "9876543210", "code": wrong}).status_code == 400
    # even the right code is refused once attempts are exhausted
    assert client.post(URL + "register/otp/verify/", {"phone": "9876543210", "code": real}).status_code == 400


def test_failed_attempts_are_persisted(client):
    send(client)
    client.post(URL + "register/otp/verify/", {"phone": "9876543210", "code": "999999" if code() != "999999" else "111111"})
    assert OTPVerification.objects.get().failed_attempts == 1


def test_expired_code_rejected(client):
    send(client)
    OTPVerification.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    assert client.post(URL + "register/otp/verify/", {"phone": "9876543210", "code": code()}).status_code == 400


def test_verification_token_is_single_use_and_bound_to_phone(client):
    send(client)
    tok = client.post(URL + "register/otp/verify/", {"phone": "9876543210", "code": code()}).data["verification_token"]
    assert client.post(URL + "register/", reg_body(tok)).status_code == 201
    r = client.post(URL + "register/", reg_body(tok, username="second_user"))
    assert r.status_code == 400 and r.data["error"]["code"] == "otp_invalid"
    assert User.objects.count() == 1


def test_register_without_otp_or_with_forged_token_fails(client):
    assert client.post(URL + "register/", reg_body("forged")).status_code == 400
    assert client.post(URL + "register/", {"full_name": "x", "username": "abc", "password": PW, "confirm_password": PW}).status_code == 400
    assert not User.objects.exists()


def test_password_confirmation_must_match(client):
    send(client)
    tok = client.post(URL + "register/otp/verify/", {"phone": "9876543210", "code": code()}).data["verification_token"]
    r = client.post(URL + "register/", reg_body(tok, confirm_password="Different-Pass-1"))
    assert r.status_code == 400 and "confirm_password" in r.data["error"]["details"]
    # token not burnt by a validation failure
    assert client.post(URL + "register/", reg_body(tok)).status_code == 201


def test_duplicate_phone_blocked_before_sms_is_sent(client):
    verified_user(client)
    MemoryProvider.sent.clear()
    r = send(client)
    assert r.status_code == 409 and r.data["error"]["code"] == "phone_already_registered" and not MemoryProvider.sent


def test_resend_cooldown_and_hourly_cap(client):
    assert send(client).status_code == 200
    r = send(client)
    assert r.status_code == 429 and r.data["error"]["code"] == "otp_rate_limited"
    with override_settings(OTP_RESEND_COOLDOWN_SECONDS=0, OTP_MAX_PER_PHONE_PER_HOUR=3):
        assert send(client).status_code == 200 and send(client).status_code == 200
        assert send(client).status_code == 429


def test_new_code_invalidates_old_one(client):
    send(client)
    old = code()
    with override_settings(OTP_RESEND_COOLDOWN_SECONDS=0):
        send(client)
    new = code()
    if old != new:
        assert client.post(URL + "register/otp/verify/", {"phone": "9876543210", "code": old}).status_code == 400
    assert client.post(URL + "register/otp/verify/", {"phone": "9876543210", "code": new}).status_code == 200


def test_provider_failure_returns_503_and_does_not_burn_quota(client, monkeypatch):
    def boom(self, phone, code):
        raise otp.OTPDeliveryFailed()
    monkeypatch.setattr(MemoryProvider, "send", boom)
    assert send(client).status_code == 503
    assert OTPVerification.objects.count() == 0


def test_msg91_provider_request_shape(monkeypatch, settings):
    settings.MSG91_AUTH_KEY, settings.MSG91_TEMPLATE_ID = "KEY", "TPL"
    seen = {}

    class R:
        status_code, content = 200, b"{}"
        def json(self): return {"type": "success"}

    def fake_post(url, params=None, headers=None, timeout=None):
        seen.update(url=url, params=params, headers=headers)
        return R()
    monkeypatch.setattr(otp.requests, "post", fake_post)
    otp.MSG91Provider().send("+919876543210", "123456")
    assert seen["params"]["mobile"] == "919876543210" and seen["params"]["otp"] == "123456"
    assert seen["headers"]["authkey"] == "KEY"          # key goes in a header, not the URL


def test_msg91_not_configured_or_rejected(monkeypatch, settings):
    settings.MSG91_AUTH_KEY = settings.MSG91_TEMPLATE_ID = ""
    with pytest.raises(otp.OTPNotConfigured):
        otp.MSG91Provider().send("+919876543210", "1")
    settings.MSG91_AUTH_KEY, settings.MSG91_TEMPLATE_ID = "K", "T"

    class R:
        status_code, content = 200, b"{}"
        def json(self): return {"type": "error"}
    monkeypatch.setattr(otp.requests, "post", lambda *a, **k: R())
    with pytest.raises(otp.OTPDeliveryFailed):
        otp.MSG91Provider().send("+919876543210", "1")


def test_login_by_username_and_phone_records_history(client):
    verified_user(client)
    assert client.post(URL + "login/", {"identifier": "ravi_k", "password": PW}).status_code == 200
    assert client.post(URL + "login/", {"identifier": "9876543210", "password": PW}).status_code == 200
    assert client.post(URL + "login/", {"identifier": "ravi_k", "password": "wrong-pass-1"}).status_code == 401
    assert LoginEvent.objects.filter(success=True).count() == 2
    bad = LoginEvent.objects.get(success=False)
    assert bad.reason == "invalid_credentials" and bad.user is None


def test_login_does_not_need_otp_and_session_persists_via_refresh(client):
    verified_user(client)
    tokens = client.post(URL + "login/", {"identifier": "ravi_k", "password": PW}).data
    # "app closed and reopened": only the stored refresh token remains
    r = client.post(URL + "token/refresh/", {"refresh": tokens["refresh"]})
    assert r.status_code == 200
    client.credentials(HTTP_AUTHORIZATION="Bearer " + r.data["access"])
    assert client.get("/api/v1/users/me/").status_code == 200
    s = UserSession.objects.get()
    assert s.revoked_at is None and s.current_jti        # session follows rotation


def test_sessions_list_revoke_and_logout_all(client):
    from rest_framework.test import APIClient
    verified_user(client)
    a, b = APIClient(), APIClient()
    ta = a.post(URL + "login/", {"identifier": "ravi_k", "password": PW}).data
    tb = b.post(URL + "login/", {"identifier": "ravi_k", "password": PW}).data
    a.credentials(HTTP_AUTHORIZATION="Bearer " + ta["access"])
    b.credentials(HTTP_AUTHORIZATION="Bearer " + tb["access"])
    rows = a.get(URL + "sessions/").data
    assert len(rows) == 2 and sum(x["current"] for x in rows) == 1
    other = next(x for x in rows if not x["current"])
    assert a.delete(URL + f"sessions/{other['id']}/").status_code == 204
    assert b.get("/api/v1/users/me/").status_code == 401                      # access token dies at once
    assert b.post(URL + "token/refresh/", {"refresh": tb["refresh"]}).status_code in (401, 400)
    assert a.get("/api/v1/users/me/").status_code == 200
    assert a.post(URL + "logout-all/").status_code == 204
    assert a.get("/api/v1/users/me/").status_code == 401
    assert a.post(URL + "token/refresh/", {"refresh": ta["refresh"]}).status_code in (400, 401)


def test_user_cannot_revoke_someone_elses_session(client, auth, make_user):
    victim = make_user()
    client2 = __import__("rest_framework.test", fromlist=["APIClient"]).APIClient()
    tokens = client2.post(URL + "login/", {"identifier": victim.username, "password": "Str0ng-Pass-123"}).data
    sid = UserSession.objects.get(user=victim).pk
    attacker = auth(make_user())
    assert attacker.delete(URL + f"sessions/{sid}/").status_code == 404
    assert tokens and UserSession.objects.get(pk=sid).revoked_at is None


def test_logout_revokes_session(client):
    verified_user(client)
    t = client.post(URL + "login/", {"identifier": "ravi_k", "password": PW}).data
    client.credentials(HTTP_AUTHORIZATION="Bearer " + t["access"])
    assert client.post(URL + "logout/", {"refresh": t["refresh"]}).status_code == 204
    assert client.get("/api/v1/users/me/").status_code == 401


def test_forgot_password_by_sms(client):
    verified_user(client)
    MemoryProvider.sent.clear()
    r = client.post(URL + "password/forgot/", {"phone": "9876543210"})
    assert r.status_code == 200 and len(MemoryProvider.sent) == 1
    # unknown number: same answer, nothing sent
    r2 = client.post(URL + "password/forgot/", {"phone": "9123456780"})
    assert r2.status_code == 200 and r2.data == r.data and len(MemoryProvider.sent) == 1
    c = code()
    new = "Br4nd-New-Passw0rd"
    t = client.post(URL + "login/", {"identifier": "ravi_k", "password": PW}).data
    bad = client.post(URL + "password/reset/", {"phone": "9876543210", "code": "000000" if c != "000000" else "1", "new_password": new})
    assert bad.status_code == 400
    ok = client.post(URL + "password/reset/", {"phone": "9876543210", "code": c, "new_password": new})
    assert ok.status_code == 200
    assert client.post(URL + "password/reset/", {"phone": "9876543210", "code": c, "new_password": "Another-Pass-9x"}).status_code == 400  # single use
    assert client.post(URL + "login/", {"identifier": "ravi_k", "password": PW}).status_code == 401
    assert client.post(URL + "login/", {"identifier": "ravi_k", "password": new}).status_code == 200
    assert client.post(URL + "token/refresh/", {"refresh": t["refresh"]}).status_code in (400, 401)   # old sessions revoked


def test_reset_requires_exactly_one_method(client):
    assert client.post(URL + "password/reset/", {"new_password": "x"}).status_code == 400
    assert client.post(URL + "password/forgot/", {}).status_code == 400


def test_change_phone_requires_otp_and_unique(client, auth, make_user):
    verified_user(client, "9876543210")
    other = make_user()
    c = auth(other)
    assert c.post("/api/v1/users/me/phone/send-otp/", {"phone": "9876543210"}).status_code == 409
    assert c.post("/api/v1/users/me/phone/send-otp/", {"phone": "9123456780"}).status_code == 200
    assert c.post("/api/v1/users/me/phone/confirm/", {"phone": "9123456780", "code": "000000" if code() != "000000" else "1" * 6}).status_code == 400
    r = c.post("/api/v1/users/me/phone/confirm/", {"phone": "9123456780", "code": code()})
    assert r.status_code == 200 and r.data["phone"] == "+919123456780" and r.data["phone_verified"]
    assert c.post("/api/v1/users/me/phone/confirm/", {"phone": "9123456780", "code": code()}).status_code == 400   # single use


def test_anonymous_upload_gets_required_message(client):
    r = client.post("/api/v1/papers/", {"title": "x"})
    assert r.status_code == 401
    assert r.data["error"]["message"] == "Please register or log in to upload your question paper and start your test."


def test_dashboard_counts_only_own_records(auth, make_user):
    from apps.test_series.tests.conftest import make_paper
    me, other = make_user(full_name="Meera Jain"), make_user()
    make_paper(me); make_paper(other); make_paper(other)
    r = auth(me).get("/api/v1/users/me/dashboard/")
    assert r.status_code == 200 and r.data["welcome"] == "Welcome, Meera Jain"
    assert r.data["papers_uploaded"] == 1 and r.data["tests_completed"] == 0 and r.data["last_result"] is None
    from rest_framework.test import APIClient
    assert APIClient().get("/api/v1/users/me/dashboard/").status_code == 401


def test_delivery_info_never_leaks_code_outside_dev(client, settings):
    r = send(client)
    assert r.data["delivery"] == "development" and "dev_code" not in r.data      # memory provider (tests)
    settings.OTP_PROVIDER, settings.DEBUG = "console", True
    r2 = send(client, "9123456780")
    assert r2.data["dev_code"] and len(r2.data["dev_code"]) == 6
    settings.DEBUG = False
    assert "dev_code" not in send(client, "9123456781").data
    settings.OTP_PROVIDER = "msg91"
    assert otp.delivery_info("+919876543210") == {"delivery": "sms"}


def test_bootstrap_admin_creates_first_superuser_only_once_and_rejects_weak_password(monkeypatch, db):
    from django.core.management import call_command
    from django.core.management.base import CommandError
    from apps.accounts.models import User
    monkeypatch.setenv("BOOTSTRAP_ADMIN_USERNAME", "owner1")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", "short1")
    with pytest.raises(CommandError):
        call_command("bootstrap_admin")
    assert not User.objects.filter(username="owner1").exists()
    monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", "Long-Unique-Pass-2026!")
    call_command("bootstrap_admin")
    u = User.objects.get(username="owner1")
    assert u.role == "superuser" and u.check_password("Long-Unique-Pass-2026!") and u.is_active and u.status == "active"
    monkeypatch.setenv("BOOTSTRAP_ADMIN_USERNAME", "owner2")
    call_command("bootstrap_admin")                          # a superuser exists -> no-op
    assert not User.objects.filter(username="owner2").exists()


def test_demo_mode_registration_flow_shows_code_expires_and_cannot_be_reused(client, settings):
    settings.OTP_PROVIDER = "demo"
    r = send(client)
    assert r.status_code == 200 and r.data["delivery"] == "demo" and "DEMO MODE" in r.data["detail"]
    c = r.data["demo_code"]
    assert len(c) == 6 and c.isdigit() and r.data["expires_in_seconds"] == 300
    assert client.post(URL + "register/otp/verify/", {"phone": "9876543210", "code": "000000" if c != "000000" else "111111"}).status_code == 400
    ok = client.post(URL + "register/otp/verify/", {"phone": "9876543210", "code": c})
    assert ok.status_code == 200 and ok.data["verification_token"]
    tok = ok.data["verification_token"]
    body = {"verification_token": tok, "full_name": "Demo User", "username": "demouser1", "password": "Demo-Pass-12345", "confirm_password": "Demo-Pass-12345"}
    assert client.post(URL + "register/", body).status_code == 201
    assert client.post(URL + "register/", body).status_code >= 400          # the proof token is single use
    assert client.post(URL + "register/otp/verify/", {"phone": "9876543210", "code": c}).status_code == 400   # the code is used up


def test_demo_mode_resend_cooldown_and_attempt_limit(client, settings):
    settings.OTP_PROVIDER = "demo"
    assert send(client, "9123456789").status_code == 200
    assert send(client, "9123456789").status_code == 429                      # cool-down
    for _ in range(settings.OTP_MAX_ATTEMPTS):
        client.post(URL + "register/otp/verify/", {"phone": "9123456789", "code": "123456"})
    # after the allowed wrong guesses even a right-looking code is refused
    code_ = otp.DemoProvider.last.get("+919123456789")
    assert client.post(URL + "register/otp/verify/", {"phone": "9123456789", "code": code_ or "654321"}).status_code == 400


def test_demo_mode_never_resets_passwords_by_sms_code_on_screen(client, settings):
    settings.OTP_PROVIDER = "demo"
    r = client.post(URL + "password/forgot/", {"phone": "9876500000"})
    assert r.status_code == 503 and r.json()["error"]["code"] == "otp_not_configured"
    assert "demo_code" not in r.content.decode()


def test_demo_code_is_not_returned_for_real_sms_provider(settings):
    settings.OTP_PROVIDER = "msg91"
    assert "demo_code" not in otp.delivery_info("+919876543210")
