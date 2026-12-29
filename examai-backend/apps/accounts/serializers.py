from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from apps.examinations.models import Examination

from . import otp
from .models import StudentProfile, UserSession

User = get_user_model()


class PhoneField(serializers.CharField):
    """Accepts a 10-digit Indian mobile or +<country><number>; yields E.164."""

    def to_internal_value(self, data):
        try:
            return otp.normalize_phone(super().to_internal_value(data))
        except ValueError as exc:
            raise serializers.ValidationError(str(exc))


class PhoneSerializer(serializers.Serializer):
    phone = PhoneField()


class PhoneCodeSerializer(serializers.Serializer):
    phone = PhoneField()
    code = serializers.RegexField(r"^\d{4,8}$", error_messages={"invalid": "Enter the numeric code from the SMS."})


class OTPSentSerializer(serializers.Serializer):
    detail = serializers.CharField()
    resend_after_seconds = serializers.IntegerField()
    expires_in_seconds = serializers.IntegerField()
    delivery = serializers.ChoiceField(choices=["sms", "demo", "development"])
    dev_code = serializers.CharField(required=False, help_text="Development mode only (never in production)")
    demo_code = serializers.CharField(required=False, allow_null=True, help_text="Only when the owner deliberately set OTP_PROVIDER=demo: no SMS is sent")


class VerificationTokenSerializer(serializers.Serializer):
    verification_token = serializers.CharField()


class RegisterSerializer(serializers.Serializer):
    """Step 2 of registration. Needs the token returned by OTP verification (step 1)."""
    verification_token = serializers.CharField()
    full_name = serializers.CharField(max_length=150)
    username = serializers.RegexField(r"^[A-Za-z0-9_.]{3,30}$", error_messages={
        "invalid": "3-30 characters: letters, digits, underscore or dot."})
    email = serializers.EmailField(required=False, allow_null=True, allow_blank=True)
    password = serializers.CharField(write_only=True, style={"input_type": "password"})
    confirm_password = serializers.CharField(write_only=True, style={"input_type": "password"})

    def validate_email(self, value):
        if value and User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return (value or "").lower() or None

    def validate_username(self, value):
        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError("This username is taken.")
        return value

    def validate(self, attrs):
        if attrs["password"] != attrs.pop("confirm_password"):
            raise serializers.ValidationError({"confirm_password": "Passwords do not match."})
        probe = User(username=attrs["username"], email=attrs.get("email"), full_name=attrs["full_name"])
        try:
            validate_password(attrs["password"], probe)
        except Exception as exc:
            raise serializers.ValidationError({"password": list(getattr(exc, "messages", [str(exc)]))})
        return attrs


class LoginSerializer(serializers.Serializer):
    identifier = serializers.CharField(help_text="Username (or email / registered mobile number)")
    password = serializers.CharField(write_only=True)
    admin_only = serializers.BooleanField(required=False, default=False, write_only=True,
                                          help_text="Used by the separate Admin Panel login: non-staff accounts are refused and get no tokens.")


class RefreshInputSerializer(serializers.Serializer):
    refresh = serializers.CharField()


class EmailSerializer(serializers.Serializer):
    email = serializers.EmailField()


class VerifyEmailSerializer(serializers.Serializer):
    token = serializers.CharField()


class ForgotPasswordSerializer(serializers.Serializer):
    """Give either the mobile number (OTP by SMS) or the email address (link)."""
    phone = PhoneField(required=False)
    email = serializers.EmailField(required=False)

    def validate(self, attrs):
        if bool(attrs.get("phone")) == bool(attrs.get("email")):
            raise serializers.ValidationError("Provide either phone or email.")
        return attrs


class ResetPasswordSerializer(serializers.Serializer):
    """Reset by email link (uid + token) or by SMS code (phone + code)."""
    uid = serializers.CharField(required=False)
    token = serializers.CharField(required=False)
    phone = PhoneField(required=False)
    code = serializers.CharField(required=False)
    new_password = serializers.CharField(write_only=True)

    def validate(self, attrs):
        by_link = bool(attrs.get("uid") and attrs.get("token"))
        by_sms = bool(attrs.get("phone") and attrs.get("code"))
        if by_link == by_sms:
            raise serializers.ValidationError("Provide either (uid, token) or (phone, code).")
        return attrs


class ChangePasswordSerializer(serializers.Serializer):
    old_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True)


class DeactivateSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True)


class ProfileSerializer(serializers.ModelSerializer):
    target_examinations = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Examination.objects.filter(status="active"), required=False)

    class Meta:
        model = StudentProfile
        fields = ["bio", "preferred_language", "target_examinations", "preparation_status",
                  "show_on_leaderboard", "display_name"]


class UserSerializer(serializers.ModelSerializer):
    """Private view of the caller's own account. role/status/permissions are READ-ONLY."""
    profile = ProfileSerializer(read_only=True)
    created_at = serializers.DateTimeField(read_only=True)

    class Meta:
        model = User
        fields = ["id", "username", "email", "phone", "phone_verified", "full_name", "role", "status", "email_verified",
                  "created_at", "last_login", "profile"]
        read_only_fields = fields


class UserUpdateSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=150, required=False)
    profile = ProfileSerializer(required=False)

    def update(self, user, validated):
        if "full_name" in validated:
            user.full_name = validated["full_name"].strip()
            user.save(update_fields=["full_name"])
        prof = validated.get("profile")
        if prof:
            profile, _ = StudentProfile.objects.get_or_create(user=user)
            exams = prof.pop("target_examinations", None)
            for k, v in prof.items():
                setattr(profile, k, v)
            profile.save()
            if exams is not None:
                profile.target_examinations.set(exams)
        return user


class SessionSerializer(serializers.ModelSerializer):
    current = serializers.SerializerMethodField()

    class Meta:
        model = UserSession
        fields = ["id", "user_agent", "ip_address", "created_at", "last_used_at", "current"]

    def get_current(self, obj) -> bool:
        return str(obj.pk) == self.context.get("sid")


class DashboardSerializer(serializers.Serializer):
    welcome = serializers.CharField()
    papers_uploaded = serializers.IntegerField()
    tests_created = serializers.IntegerField()
    attempts = serializers.IntegerField()
    tests_completed = serializers.IntegerField()
    average_percentage = serializers.DecimalField(max_digits=5, decimal_places=2, allow_null=True)
    saved_questions = serializers.IntegerField()
    wrong_answers = serializers.IntegerField()
    last_result = serializers.DictField(allow_null=True)
