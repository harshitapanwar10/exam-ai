"""Mobile-number OTP: generation, delivery (MSG91), verification and abuse limits.

Codes are generated here (so expiry, attempts and rate limits are enforced by us) and only delivered by the
SMS provider. Only an HMAC of the code is stored. A successfully verified OTP is exchanged for a short-lived signed
`verification_token`, which the next step (register / reset password) must present; it is single-use.
"""
import hashlib
import hmac
import logging
import re
import secrets
from datetime import timedelta

import requests
from django.conf import settings
from django.core import signing
from django.db import transaction
from django.utils import timezone

from apps.core.exceptions import DomainError

from .models import OTPVerification

log = logging.getLogger(__name__)
TOKEN_SALT = "examai.otp-verified"
P = OTPVerification.Purpose


class OTPError(DomainError):
    default_code = "otp_invalid"
    default_detail = "The code is incorrect or has expired."


class OTPRateLimited(DomainError):
    status_code = 429
    default_code = "otp_rate_limited"


class OTPNotConfigured(DomainError):
    status_code = 503
    default_code = "otp_not_configured"
    default_detail = "SMS verification is not set up on this server yet. The site owner must add MSG91_AUTH_KEY and MSG91_TEMPLATE_ID."


class OTPDeliveryFailed(DomainError):
    status_code = 503
    default_code = "otp_delivery_failed"
    default_detail = "We could not send the SMS right now. Please try again shortly."


def normalize_phone(raw: str) -> str:
    """Return E.164. 10-digit Indian mobiles (6-9…) get +91; other numbers must already be +<country><number>."""
    value = re.sub(r"[\s\-()]", "", raw or "")
    if re.fullmatch(r"[6-9]\d{9}", value):
        return "+91" + value
    if re.fullmatch(r"(91|0)?[6-9]\d{9}", value) and not value.startswith("+"):
        return "+91" + value[-10:]
    if re.fullmatch(r"\+[1-9]\d{9,14}", value):
        return value
    raise ValueError("Enter a valid mobile number (10-digit Indian number or +<country code><number>).")


def _hash(phone, purpose, code):
    msg = f"{phone}|{purpose}|{code}".encode()
    return hmac.new(settings.SECRET_KEY.encode(), msg, hashlib.sha256).hexdigest()


# ------------------------------------------------------------------ delivery
class MSG91Provider:
    """MSG91 OTP API (https://docs.msg91.com). Needs MSG91_AUTH_KEY and an approved DLT template (MSG91_TEMPLATE_ID)."""
    url = "https://control.msg91.com/api/v5/otp"

    def send(self, phone: str, code: str):
        if not (settings.MSG91_AUTH_KEY and settings.MSG91_TEMPLATE_ID):
            raise OTPNotConfigured()
        params = {"template_id": settings.MSG91_TEMPLATE_ID, "mobile": phone.lstrip("+"), "otp": code,
                  "otp_expiry": max(1, settings.OTP_TTL_SECONDS // 60)}
        try:
            resp = requests.post(self.url, params=params, headers={"authkey": settings.MSG91_AUTH_KEY,
                                                                   "Content-Type": "application/json"}, timeout=10)
            body = resp.json() if resp.content else {}
        except (requests.RequestException, ValueError):
            log.exception("MSG91 request failed")
            raise OTPDeliveryFailed()
        if resp.status_code != 200 or body.get("type") != "success":
            log.error("MSG91 rejected OTP send: %s %s", resp.status_code, body)
            raise OTPDeliveryFailed()


class ConsoleProvider:
    """Development only: logs the code instead of sending an SMS. Production settings refuse this provider."""

    last: dict = {}

    def send(self, phone, code):
        ConsoleProvider.last[phone] = code
        log.warning("DEV OTP for %s: %s", phone, code)


class DemoProvider:
    """FREE demo mode (OTP_PROVIDER=demo): NO SMS is sent. The code is handed back to the screen so a college demo can run
    without any paid service. It proves nothing about phone ownership, so it must be switched on deliberately and the app
    says so everywhere. Not used for password reset (see request_phone_password_reset)."""
    last: dict = {}

    def send(self, phone, code):
        DemoProvider.last[phone] = code         # read once by delivery_info() in the same request; never logged


class MemoryProvider:
    """Tests only: records messages."""
    sent: list = []

    def send(self, phone, code):
        MemoryProvider.sent.append((phone, code))


def get_provider():
    name = settings.OTP_PROVIDER
    return {"msg91": MSG91Provider, "console": ConsoleProvider, "demo": DemoProvider, "memory": MemoryProvider}[name]()


# ------------------------------------------------------------------ issue / verify
def send_otp(phone: str, purpose: str, *, ip=None, user=None) -> int:
    """Create and deliver a code. Returns the resend cool-down in seconds. Raises OTPRateLimited when abused."""
    now = timezone.now()
    recent = OTPVerification.objects.filter(phone=phone, purpose=purpose, created_at__gte=now - timedelta(hours=1))
    last = recent.first()
    cooldown = settings.OTP_RESEND_COOLDOWN_SECONDS
    if last and (now - last.created_at).total_seconds() < cooldown:
        wait = int(cooldown - (now - last.created_at).total_seconds()) + 1
        raise OTPRateLimited(f"Please wait {wait}s before requesting another code.", extra={"retry_after": wait})
    if recent.count() >= settings.OTP_MAX_PER_PHONE_PER_HOUR:
        raise OTPRateLimited("Too many codes requested for this number. Try again in an hour.")
    if ip and OTPVerification.objects.filter(ip_address=ip, created_at__gte=now - timedelta(hours=1)).count() \
            >= settings.OTP_MAX_PER_IP_PER_HOUR:
        raise OTPRateLimited("Too many codes requested from this network. Try again later.")

    code = "".join(secrets.choice("0123456789") for _ in range(settings.OTP_LENGTH))
    with transaction.atomic():
        OTPVerification.objects.filter(phone=phone, purpose=purpose, consumed_at__isnull=True).update(consumed_at=now)
        OTPVerification.objects.create(phone=phone, purpose=purpose, code_hash=_hash(phone, purpose, code),
                                       expires_at=now + timedelta(seconds=settings.OTP_TTL_SECONDS),
                                       ip_address=ip, user=user)
        get_provider().send(phone, code)          # failure rolls the row back, so a failed SMS does not burn the quota
    return cooldown


def verify_otp(phone: str, purpose: str, code: str, *, consume: bool = False) -> str:
    """Check the latest live code. Returns a signed single-use token proving ownership of `phone`.

    consume=True marks the code used immediately (for flows that act right away instead of using the token)."""
    token, ok = None, False
    with transaction.atomic():
        otp = (OTPVerification.objects.select_for_update()
               .filter(phone=phone, purpose=purpose, consumed_at__isnull=True).order_by("-created_at").first())
        if otp and otp.expires_at > timezone.now() and otp.failed_attempts < settings.OTP_MAX_ATTEMPTS:
            if hmac.compare_digest(otp.code_hash, _hash(phone, purpose, (code or "").strip())):
                otp.verified_at = timezone.now()
                if consume:
                    otp.consumed_at = otp.verified_at
                otp.save(update_fields=["verified_at", "consumed_at", "updated_at"])
                token, ok = signing.dumps({"otp": str(otp.pk), "phone": phone, "purpose": purpose}, salt=TOKEN_SALT), True
            else:
                otp.failed_attempts += 1          # committed: raising happens after the transaction closes
                otp.save(update_fields=["failed_attempts", "updated_at"])
    if not ok:
        raise OTPError()
    return token


def consume_verification(token: str, purpose: str) -> str:
    """Exchange the verification token for the verified phone number (single use). Raises OTPError."""
    try:
        data = signing.loads(token, salt=TOKEN_SALT, max_age=settings.OTP_VERIFIED_TOKEN_SECONDS)
    except signing.BadSignature:
        raise OTPError("Phone verification expired. Please verify your number again.")
    with transaction.atomic():
        otp = OTPVerification.objects.select_for_update().filter(pk=data["otp"], purpose=purpose).first()
        if not otp or data["purpose"] != purpose or otp.consumed_at or not otp.verified_at or otp.phone != data["phone"]:
            raise OTPError("Phone verification expired. Please verify your number again.")
        otp.consumed_at = timezone.now()
        otp.save(update_fields=["consumed_at", "updated_at"])
    return data["phone"]


def delivery_info(phone: str) -> dict:
    """What the client may be told about how the code was delivered.

    `delivery` is "sms" only for a real provider. In development (console provider AND DEBUG) the code itself is echoed
    as `dev_code` so the app can be tested without an SMS account; this can never happen in production, because
    production settings refuse the console provider."""
    if settings.OTP_PROVIDER == "msg91":
        return {"delivery": "sms"}
    if settings.OTP_PROVIDER == "demo":
        return {"delivery": "demo", "demo_code": DemoProvider.last.pop(phone, None)}
    info = {"delivery": "development"}
    if settings.OTP_PROVIDER == "console" and settings.DEBUG:
        info["dev_code"] = ConsoleProvider.last.get(phone)
    return info
