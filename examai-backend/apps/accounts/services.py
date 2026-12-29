"""Account business logic (kept out of views)."""
import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core import signing
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from rest_framework_simplejwt.tokens import RefreshToken

from apps.core.exceptions import DomainError

from . import otp
from .authentication import ensure_login_allowed
from .models import LoginEvent, StudentProfile, UserSession

log = logging.getLogger(__name__)
User = get_user_model()
VERIFY_SALT = "examai.email-verification"


class InvalidToken(DomainError):
    default_code = "invalid_token"
    default_detail = "This link is invalid or has expired."


def _link(path, **params):
    from urllib.parse import urlencode
    return f"{settings.FRONTEND_URL.rstrip('/')}/{path}?{urlencode(params)}"


def register_user(*, verification_token, username, full_name, password, email=None) -> User:
    """Create the account for a phone number that has just passed OTP verification (token is single-use)."""
    from django.db import IntegrityError

    from apps.core.exceptions import Conflict

    _registration_open()
    try:
        with transaction.atomic():
            phone = otp.consume_verification(verification_token, otp.P.REGISTER)
            user = User.objects.create_user(username=username, email=(email or "").lower() or None, password=password,
                                            full_name=full_name.strip(), role=User.Role.STUDENT, phone=phone,
                                            phone_verified=True)
            StudentProfile.objects.create(user=user)
            if user.email:
                transaction.on_commit(lambda: send_verification_email(user))
    except IntegrityError:
        raise Conflict("This mobile number, username or email is already registered.", code="already_registered")
    return user


def _registration_open():
    from apps.core.exceptions import Forbidden
    from apps.core.models import SiteSettings
    if not SiteSettings.get().registration_open:
        raise Forbidden("New registrations are paused right now. Please try again later.", code="registration_closed")


def start_registration(phone, ip=None) -> int:
    from apps.core.exceptions import Conflict
    _registration_open()
    if User.objects.filter(phone=phone).exists():
        raise Conflict("This mobile number is already registered. Please log in instead.", code="phone_already_registered")
    return otp.send_otp(phone, otp.P.REGISTER, ip=ip)


def change_phone_start(user, phone, ip=None) -> int:
    from apps.core.exceptions import Conflict
    if User.objects.filter(phone=phone).exclude(pk=user.pk).exists():
        raise Conflict("This mobile number is already registered to another account.", code="phone_already_registered")
    return otp.send_otp(phone, otp.P.PHONE_CHANGE, ip=ip, user=user)


def change_phone_confirm(user, phone, code):
    from django.db import IntegrityError

    from apps.core.exceptions import Conflict
    otp.verify_otp(phone, otp.P.PHONE_CHANGE, code, consume=True)
    try:
        user.phone, user.phone_verified = phone, True
        user.save(update_fields=["phone", "phone_verified"])
    except IntegrityError:
        raise Conflict("This mobile number is already registered to another account.", code="phone_already_registered")
    return user


def make_verification_token(user) -> str:
    return signing.dumps({"uid": str(user.pk), "email": user.email}, salt=VERIFY_SALT)


def send_verification_email(user):
    token = make_verification_token(user)
    send_mail("Verify your EXAMAI email", f"Hello {user.full_name},\n\nVerify your email: "
              f"{_link('verify-email', token=token)}\n\nThis link expires in 48 hours.",
              settings.DEFAULT_FROM_EMAIL, [user.email], fail_silently=True)


def verify_email(token) -> User:
    try:
        data = signing.loads(token, salt=VERIFY_SALT, max_age=settings.EMAIL_VERIFICATION_MAX_AGE)
    except signing.BadSignature:
        raise InvalidToken()
    user = User.objects.filter(pk=data["uid"], email=data["email"]).first()   # email change invalidates old links
    if not user:
        raise InvalidToken()
    if not user.email_verified:
        user.email_verified = True
        user.save(update_fields=["email_verified"])
    return user


def authenticate_credentials(identifier, password) -> User:
    """Login with username, email OR mobile number. Same generic error for unknown user / wrong password."""
    from rest_framework.exceptions import AuthenticationFailed
    ident = identifier.strip()
    query = Q(email__iexact=ident) | Q(username__iexact=ident)
    try:
        query |= Q(phone=otp.normalize_phone(ident))
    except ValueError:
        pass
    user = User.objects.filter(query).first()
    if user is None or not user.check_password(password):
        raise AuthenticationFailed("Invalid credentials.", code="invalid_credentials")
    ensure_login_allowed(user)
    if settings.REQUIRE_EMAIL_VERIFICATION and not (user.email_verified or user.phone_verified):
        raise AuthenticationFailed("Please verify your email address first.", code="email_not_verified")
    return user


def _client(request):
    if request is None:
        return None, ""
    fwd = request.META.get("HTTP_X_FORWARDED_FOR", "")
    ip = (fwd.split(",")[0].strip() if fwd else request.META.get("REMOTE_ADDR")) or None
    return ip, request.META.get("HTTP_USER_AGENT", "")[:300]


def login(identifier, password, request=None):
    """Authenticate, record the attempt (success or failure) and open a new device session."""
    from rest_framework.exceptions import AuthenticationFailed
    ip, agent = _client(request)
    try:
        user = authenticate_credentials(identifier, password)
    except AuthenticationFailed as exc:
        LoginEvent.objects.create(identifier=identifier.strip()[:150], success=False, ip_address=ip, user_agent=agent,
                                  reason=str(getattr(exc.detail, "code", ""))[:40])
        raise
    LoginEvent.objects.create(user=user, identifier=identifier.strip()[:150], success=True, ip_address=ip, user_agent=agent)
    return user, issue_tokens(user, request)


def issue_tokens(user, request=None) -> dict:
    from django.contrib.auth.models import update_last_login
    update_last_login(None, user)
    ip, agent = _client(request)
    session = UserSession.objects.create(user=user, ip_address=ip, user_agent=agent)
    refresh = RefreshToken.for_user(user)
    refresh["sid"] = str(session.pk)
    session.current_jti = refresh["jti"]
    session.save(update_fields=["current_jti"])
    return {"access": str(refresh.access_token), "refresh": str(refresh)}


def logout(refresh_token):
    try:
        token = RefreshToken(refresh_token)
        token.blacklist()
    except Exception:
        raise InvalidToken("Invalid refresh token.")
    if token.get("sid"):
        UserSession.objects.filter(pk=token["sid"], revoked_at__isnull=True).update(revoked_at=timezone.now())


def revoke_session(user, session_id):
    """End one device session (own sessions only)."""
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
    session = UserSession.objects.filter(pk=session_id, user=user, revoked_at__isnull=True).first()
    if not session:
        from rest_framework.exceptions import NotFound
        raise NotFound("Session not found.")
    session.revoked_at = timezone.now()
    session.save(update_fields=["revoked_at"])
    for t in OutstandingToken.objects.filter(user=user, jti=session.current_jti):
        BlacklistedToken.objects.get_or_create(token=t)


def request_phone_password_reset(phone, ip=None):
    """Silently does nothing for unknown numbers (no account enumeration); known numbers get an OTP."""
    if settings.OTP_PROVIDER == "demo":      # a code shown on screen would let anyone reset anyone's password
        raise otp.OTPNotConfigured("Password reset by SMS needs a real SMS service and is switched off in demo mode. Use the email link, or ask the admin.")
    user = User.objects.filter(phone=phone, is_active=True, status="active").first()
    if user:
        otp.send_otp(phone, otp.P.PASSWORD_RESET, ip=ip, user=user)


def reset_password_with_otp(phone, code, new_password):
    otp.verify_otp(phone, otp.P.PASSWORD_RESET, code, consume=True)
    user = User.objects.filter(phone=phone, is_active=True, status="active").first()
    if not user:
        raise otp.OTPError()
    _validate_new_password(user, new_password)
    user.set_password(new_password)
    user.save(update_fields=["password"])
    blacklist_all_tokens(user)
    return user


def request_password_reset(email):
    """Always succeeds silently so attackers cannot discover which emails are registered."""
    user = User.objects.filter(email__iexact=email.strip(), is_active=True, status="active").first()
    if not user:
        return
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    send_mail("Reset your EXAMAI password", f"Reset your password: {_link('reset-password', uid=uid, token=token)}\n\n"
              "If you did not request this, ignore this email.", settings.DEFAULT_FROM_EMAIL, [user.email], fail_silently=True)


def reset_password(uid, token, new_password):
    try:
        user = User.objects.get(pk=force_str(urlsafe_base64_decode(uid)))
    except (User.DoesNotExist, ValueError, TypeError, OverflowError):
        raise InvalidToken()
    if not default_token_generator.check_token(user, token):    # one-use: token embeds the password hash
        raise InvalidToken()
    _validate_new_password(user, new_password)
    user.set_password(new_password)
    user.save(update_fields=["password"])
    blacklist_all_tokens(user)
    return user


def _validate_new_password(user, password):
    from django.contrib.auth.password_validation import validate_password
    from django.core.exceptions import ValidationError as DjangoValidationError
    from rest_framework.exceptions import ValidationError
    try:
        validate_password(password, user)
    except DjangoValidationError as exc:
        raise ValidationError({"new_password": list(exc.messages)})


def blacklist_all_tokens(user):
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
    for t in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=t)
    UserSession.objects.filter(user=user, revoked_at__isnull=True).update(revoked_at=timezone.now())


def change_password(user, old_password, new_password):
    from rest_framework.exceptions import ValidationError
    if not user.check_password(old_password):
        raise ValidationError({"old_password": "Current password is incorrect."})
    _validate_new_password(user, new_password)
    user.set_password(new_password)
    user.save(update_fields=["password"])
    blacklist_all_tokens(user)


def deactivate_account(user, password):
    from rest_framework.exceptions import ValidationError
    if not user.check_password(password):
        raise ValidationError({"password": "Password is incorrect."})
    user.is_active = False
    user.status = User.Status.DEACTIVATED
    user.save(update_fields=["is_active", "status"])
    blacklist_all_tokens(user)
