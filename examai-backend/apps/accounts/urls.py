from django.urls import path

from . import views

# mounted at /api/v1/auth/
urlpatterns = [
    path("register/otp/send/", views.RegisterSendOTPView.as_view(), name="auth-register-otp-send"),
    path("register/otp/verify/", views.RegisterVerifyOTPView.as_view(), name="auth-register-otp-verify"),
    path("register/", views.RegisterView.as_view(), name="auth-register"),
    path("login/", views.LoginView.as_view(), name="auth-login"),
    path("token/refresh/", views.RefreshView.as_view(), name="auth-refresh"),
    path("logout/", views.LogoutView.as_view(), name="auth-logout"),
    path("logout-all/", views.LogoutAllView.as_view(), name="auth-logout-all"),
    path("sessions/", views.SessionListView.as_view(), name="auth-sessions"),
    path("sessions/<uuid:pk>/", views.SessionDetailView.as_view(), name="auth-session-detail"),
    path("email/verify/", views.VerifyEmailView.as_view(), name="auth-verify-email"),
    path("email/resend/", views.ResendVerificationView.as_view(), name="auth-resend-verification"),
    path("password/forgot/", views.ForgotPasswordView.as_view(), name="auth-forgot-password"),
    path("password/reset/", views.ResetPasswordView.as_view(), name="auth-reset-password"),
    path("password/change/", views.ChangePasswordView.as_view(), name="auth-change-password"),
]

# mounted at /api/v1/users/
user_urlpatterns = [
    path("me/", views.MeView.as_view(), name="users-me"),
    path("me/dashboard/", views.DashboardView.as_view(), name="users-dashboard"),
    path("me/phone/send-otp/", views.PhoneChangeSendView.as_view(), name="users-phone-send-otp"),
    path("me/phone/confirm/", views.PhoneChangeConfirmView.as_view(), name="users-phone-confirm"),
    path("me/deactivate/", views.DeactivateView.as_view(), name="users-deactivate"),
]
