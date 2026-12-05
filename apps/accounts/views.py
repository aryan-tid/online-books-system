"""Thin HTTP controllers for customer authentication and profile preferences."""

from __future__ import annotations

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .forms import CustomerLoginForm, CustomerRegistrationForm, ProfileUpdateForm
from .selectors import get_user_profile_context
from .services import register_customer, update_user_profile


def _get_safe_redirect_url(request: HttpRequest) -> str:
    """Return validated next redirect path or default storefront home."""
    next_url = request.POST.get("next") or request.GET.get("next", "")
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        return next_url
    return settings.LOGIN_REDIRECT_URL


def register_view(request: HttpRequest) -> HttpResponse:
    """Handle customer registration with genre onboarding."""
    if request.user.is_authenticated:
        return redirect("catalogue:home")

    form = CustomerRegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = register_customer(form.cleaned_data)
        login(request, user)
        messages.success(request, f"Welcome to Archival Books, {user.display_name}.")
        return redirect(_get_safe_redirect_url(request))

    return render(request, "accounts/register.html", {"form": form})


def login_view(request: HttpRequest) -> HttpResponse:
    """Authenticate an existing customer or admin via email or username."""
    if request.user.is_authenticated:
        return redirect("catalogue:home")

    form = CustomerLoginForm(request, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.get_user()
        login(request, user)
        messages.success(request, f"Welcome back, {user.display_name}.")
        return redirect(_get_safe_redirect_url(request))

    return render(
        request,
        "accounts/login.html",
        {"form": form, "next": request.GET.get("next", "")},
    )


@require_POST
def logout_view(request: HttpRequest) -> HttpResponse:
    """Log out the current user via POST for CSRF safety."""
    logout(request)
    messages.info(request, "You have been signed out.")
    return redirect("catalogue:home")


@login_required
def profile_view(request: HttpRequest) -> HttpResponse:
    """Display and update the authenticated user's profile and reading preferences."""
    form = ProfileUpdateForm(request.POST or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        update_user_profile(request.user, form.cleaned_data)
        messages.success(request, "Profile and reading preferences saved.")
        return redirect("accounts:profile")

    context = get_user_profile_context(request.user)
    context["form"] = form
    return render(request, "accounts/profile.html", context)
