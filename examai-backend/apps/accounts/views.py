from django.conf import settings
from django.contrib.auth import get_user_model
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.generics import GenericAPIView
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenRefreshView

from apps.core.throttles import AuthRateThrottle, PasswordResetThrottle

from . import otp, services
from .authentication import ActiveTokenRefreshSerializer
from .serializers import (ChangePasswordSerializer, DeactivateSerializer, EmailSerializer, ForgotPasswordSerializer, LoginSerializer,
                          DashboardSerializer, OTPSentSerializer, PhoneCodeSerializer, PhoneSerializer, SessionSerializer, VerificationTokenSerializer,
                          RefreshInputSerializer, RegisterSerializer, ResetPasswordSerializer, UserSerializer,
                          UserUpdateSerializer, VerifyEmailSerializer)

User = get_user_model()


class _Public(GenericAPIView):
    permission_classes = [AllowAny]
    authentication_classes = []


def _sent(wait, phone):
    info = otp.delivery_info(phone)
    msg = ("A verification code has been sent by SMS." if info["delivery"] == "sms"
           else "DEMO MODE: no SMS was sent. The code is shown on screen." if info["delivery"] == "demo"
           else "Development mode: a code was generated but no SMS was sent.")
    return {"detail": msg, "resend_after_seconds": wait, "expires_in_seconds": settings.OTP_TTL_SECONDS, **info}


def _ip(request):
    return services._client(request)[0]


class RegisterSendOTPView(_Public):
    """Step 1a: send a real OTP SMS to the mobile number."""
    serializer_class = PhoneSerializer
    throttle_classes = [AuthRateThrottle]

    @extend_schema(responses={200: OTPSentSerializer})
    def post(self, request):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        wait = services.start_registration(s.validated_data["phone"], ip=_ip(request))
        return Response(_sent(wait, s.validated_data["phone"]))


class RegisterVerifyOTPView(_Public):
    """Step 1b: verify the code; returns a short-lived single-use token for step 2."""
    serializer_class = PhoneCodeSerializer
    throttle_classes = [AuthRateThrottle]

    @extend_schema(responses={200: VerificationTokenSerializer})
    def post(self, request):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        token = otp.verify_otp(s.validated_data["phone"], otp.P.REGISTER, s.validated_data["code"])
        return Response({"verification_token": token})


class RegisterView(_Public):
    """Step 2: complete registration (name, unique username, password + confirmation)."""
    serializer_class = RegisterSerializer
    throttle_classes = [AuthRateThrottle]

    @extend_schema(responses={201: UserSerializer})
    def post(self, request):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        user = services.register_user(**s.validated_data)
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)


class LoginView(_Public):
    serializer_class = LoginSerializer
    throttle_classes = [AuthRateThrottle]

    def post(self, request):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        data = dict(s.validated_data)
        admin_only = data.pop("admin_only", False)
        user, tokens = services.login(request=request, **data)
        from .models import User
        if admin_only and user.role not in (User.Role.MODERATOR, User.Role.ADMINISTRATOR, User.Role.SUPERUSER):
            services.logout(tokens["refresh"])                     # nothing is handed out: a student cannot use the admin login
            from apps.core.exceptions import Forbidden
            raise Forbidden("This is the administrator login. Student accounts sign in on the normal login page.", code="not_an_administrator")
        return Response({**tokens, "user": UserSerializer(user).data})


class RefreshView(TokenRefreshView):
    serializer_class = ActiveTokenRefreshSerializer
    throttle_classes = [AuthRateThrottle]
    authentication_classes = []
    permission_classes = [AllowAny]


class LogoutView(GenericAPIView):
    serializer_class = RefreshInputSerializer

    def post(self, request):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        services.logout(s.validated_data["refresh"])
        return Response(status=status.HTTP_204_NO_CONTENT)


class LogoutAllView(APIView):
    """Sign out of every device."""

    @extend_schema(request=None, responses={204: None})
    def post(self, request):
        services.blacklist_all_tokens(request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)


class SessionListView(APIView):
    @extend_schema(responses=SessionSerializer(many=True))
    def get(self, request):
        qs = request.user.sessions.filter(revoked_at__isnull=True)
        sid = request.auth.get("sid") if request.auth else None
        return Response(SessionSerializer(qs, many=True, context={"sid": sid}).data)


class SessionDetailView(APIView):
    @extend_schema(responses={204: None})
    def delete(self, request, pk):
        services.revoke_session(request.user, pk)
        return Response(status=status.HTTP_204_NO_CONTENT)


class VerifyEmailView(_Public):
    serializer_class = VerifyEmailSerializer
    throttle_classes = [AuthRateThrottle]

    def post(self, request):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        services.verify_email(s.validated_data["token"])
        return Response({"detail": "Email verified."})


class ResendVerificationView(_Public):
    serializer_class = EmailSerializer
    throttle_classes = [PasswordResetThrottle]

    def post(self, request):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        user = User.objects.filter(email__iexact=s.validated_data["email"], email_verified=False, is_active=True).first()
        if user:
            services.send_verification_email(user)
        return Response({"detail": "If the account exists and is unverified, an email has been sent."})


class ForgotPasswordView(_Public):
    serializer_class = ForgotPasswordSerializer
    throttle_classes = [PasswordResetThrottle]

    def post(self, request):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        if s.validated_data.get("phone"):
            services.request_phone_password_reset(s.validated_data["phone"], ip=_ip(request))
            return Response({"detail": "If the number is registered, a code has been sent by SMS."})
        services.request_password_reset(s.validated_data["email"])
        return Response({"detail": "If the email is registered, a reset link has been sent."})


class ResetPasswordView(_Public):
    serializer_class = ResetPasswordSerializer
    throttle_classes = [PasswordResetThrottle]

    def post(self, request):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        if d.get("phone"):
            services.reset_password_with_otp(d["phone"], d["code"], d["new_password"])
        else:
            services.reset_password(d["uid"], d["token"], d["new_password"])
        return Response({"detail": "Password has been reset."})


class ChangePasswordView(GenericAPIView):
    serializer_class = ChangePasswordSerializer
    throttle_classes = [AuthRateThrottle]

    def post(self, request):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        services.change_password(request.user, **s.validated_data)
        return Response({"detail": "Password changed. Please sign in again."})


class MeView(APIView):
    @extend_schema(responses=UserSerializer)
    def get(self, request):
        return Response(UserSerializer(request.user).data)

    @extend_schema(request=UserUpdateSerializer, responses=UserSerializer)
    def patch(self, request):
        s = UserUpdateSerializer(data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        s.update(request.user, s.validated_data)
        request.user.refresh_from_db()
        return Response(UserSerializer(request.user).data)


class DashboardView(APIView):
    """Personal dashboard summary. Every number is counted from the caller's own records only."""

    @extend_schema(responses=DashboardSerializer)
    def get(self, request):
        from django.db.models import Avg

        from apps.results.models import TestResult
        from apps.test_attempts.models import TestAttempt
        u = request.user
        results = TestResult.objects.filter(user=u)
        last = results.select_related("test").first()
        return Response({
            "welcome": f"Welcome, {u.full_name}",
            "papers_uploaded": u.papers.count(),
            "tests_created": u.tests.count(),
            "attempts": TestAttempt.objects.filter(user=u).count(),
            "tests_completed": results.count(),
            "average_percentage": results.aggregate(a=Avg("percentage"))["a"],
            "saved_questions": u.saved_questions.count(),
            "wrong_answers": u.wrong_answers.count(),
            "last_result": {"result_id": last.pk, "attempt_id": last.attempt_id, "test": last.test.title,
                            "percentage": last.percentage, "at": last.created_at} if last else None,
        })


class PhoneChangeSendView(GenericAPIView):
    serializer_class = PhoneSerializer
    throttle_classes = [AuthRateThrottle]

    @extend_schema(responses={200: OTPSentSerializer})
    def post(self, request):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        wait = services.change_phone_start(request.user, s.validated_data["phone"], ip=_ip(request))
        return Response(_sent(wait, s.validated_data["phone"]))


class PhoneChangeConfirmView(GenericAPIView):
    serializer_class = PhoneCodeSerializer
    throttle_classes = [AuthRateThrottle]

    @extend_schema(responses=UserSerializer)
    def post(self, request):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        user = services.change_phone_confirm(request.user, **s.validated_data)
        return Response(UserSerializer(user).data)


class DeactivateView(GenericAPIView):
    serializer_class = DeactivateSerializer
    throttle_classes = [AuthRateThrottle]

    def post(self, request):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        services.deactivate_account(request.user, s.validated_data["password"])
        return Response(status=status.HTTP_204_NO_CONTENT)
