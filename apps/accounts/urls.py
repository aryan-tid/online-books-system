"""URL routes for customer registration, login, logout, and profile."""

from django.conf import settings
from django.contrib.auth import views as auth
from django.urls import path, reverse_lazy
from django.views.generic import TemplateView

from apps.core.ratelimit import rate_limit

from .forms import ChangePasswordForm, ResetPasswordForm
from .views import (
    change_email_view,
    confirm_email_view,
    delete_address_view,
    login_view,
    logout_view,
    profile_view,
    register_view,
    save_address_view,
    set_default_address_view,
)

app_name = "accounts"

ACCESS = "accounts/access.html"
reset = auth.PasswordResetView.as_view(
    template_name=ACCESS, email_template_name="accounts/reset_email.txt",
    subject_template_name="accounts/reset_subject.txt", success_url=reverse_lazy("accounts:reset_sent"),
    extra_context={"button": "Send reset link", "guidance": "Enter the email address you use to sign in."},
)
if not settings.MAIL_AVAILABLE:
    reset = TemplateView.as_view(template_name=ACCESS, extra_context={
        "title": "Password recovery unavailable", "guidance": "Please contact the bookshop to recover your account.",
    })
reset = rate_limit("reset_email", 4, 900, key_fn=lambda req: req.POST.get("email", ""))(reset)

urlpatterns = [
    path("email/", change_email_view, name="change_email"),
    path("email/confirm/<str:token>/", confirm_email_view, name="confirm_email"),
    path("password/reset/", rate_limit("reset_ip", 12, 900)(reset), name="password_reset"),
    path("password/sent/", auth.PasswordResetDoneView.as_view(template_name=ACCESS, extra_context={
        "title": "Check your inbox", "guidance": "If an active account matches, a reset link will arrive shortly. It expires in one hour.",
    }), name="reset_sent"),
    path("password/reset/<uidb64>/<token>/", auth.PasswordResetConfirmView.as_view(
        form_class=ResetPasswordForm,
        template_name=ACCESS, success_url=reverse_lazy("accounts:reset_complete"),
        extra_context={"button": "Save new password"},
    ), name="password_reset_confirm"),
    path("password/complete/", auth.PasswordResetCompleteView.as_view(
        template_name=ACCESS, extra_context={"guidance": "You can now sign in with your new password."},
    ), name="reset_complete"),
    path("password/change/", rate_limit("change_password", 8, 900)(auth.PasswordChangeView.as_view(
        form_class=ChangePasswordForm,
        template_name=ACCESS, success_url=reverse_lazy("accounts:password_changed"),
        extra_context={"button": "Change password"},
    )), name="password_change"),
    path("password/changed/", auth.PasswordChangeDoneView.as_view(
        template_name=ACCESS, extra_context={"guidance": "Your other sessions have been signed out."},
    ), name="password_changed"),
    path("register/", register_view, name="register"),
    path("login/", login_view, name="login"),
    path("logout/", logout_view, name="logout"),
    path("profile/", profile_view, name="profile"),
    path("profile/addresses/save/", save_address_view, name="save_address"),
    path("profile/addresses/<int:address_id>/edit/", save_address_view, name="edit_address"),
    path("profile/addresses/<int:address_id>/default/", set_default_address_view, name="set_default_address"),
    path("profile/addresses/<int:address_id>/delete/", delete_address_view, name="delete_address"),
]
