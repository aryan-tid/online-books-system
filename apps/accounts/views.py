"""Thin HTTP controllers for customer authentication, profile, and address book."""

from __future__ import annotations

from typing import Any

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from apps.core.http import get_validation_error_message, is_ajax_request, render_partial_response
from apps.core.idempotency import consume_submission_token, is_submission_token_valid
from apps.core.ratelimit import rate_limit

from .forms import (
    CustomerLoginForm,
    CustomerRegistrationForm,
    ProfileUpdateForm,
    UserAddressForm,
)
from .models import UserAddress
from .selectors import get_user_addresses, get_user_profile_context
from .services import (
    delete_user_address,
    register_customer,
    save_user_address,
    set_default_address,
    update_user_profile,
)


def _get_safe_redirect_url(request: HttpRequest, default: str | None = None) -> str:
    """Return validated next redirect path or fallback target."""
    fallback = settings.LOGIN_REDIRECT_URL if default is None else default
    next_url = (request.POST.get("next") or request.GET.get("next") or "").strip()
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return next_url
    return fallback


def _address_section_ctx(
    user: Any,
    editing_address: UserAddress | None = None,
    address_form: UserAddressForm | None = None,
) -> dict[str, Any]:
    """Build context dictionary for _address_section.html."""
    return {
        "saved_addresses": get_user_addresses(user),
        "editing_address": editing_address,
        "address_form": address_form or UserAddressForm(instance=editing_address),
    }


@rate_limit("register", limit=5, window_seconds=600)
def register_view(request: HttpRequest) -> HttpResponse:
    """Handle customer registration with genre onboarding."""
    if request.user.is_authenticated:
        return redirect("catalogue:home")

    form = CustomerRegistrationForm(request.POST or None)
    if request.method == "POST":
        if form.is_valid():
            user = register_customer(form.cleaned_data)
            login(request, user)
            messages.success(request, f"Welcome to Leaf & Spine, {user.display_name}.")
            return redirect(_get_safe_redirect_url(request))
        messages.error(request, "Please correct the highlighted registration errors.")

    return render(
        request,
        "accounts/register.html",
        {"form": form, "next": _get_safe_redirect_url(request, default="")},
    )


@rate_limit("login", limit=10, window_seconds=300, key_fn=lambda req: req.POST.get("username", ""))
def login_view(request: HttpRequest) -> HttpResponse:
    """Authenticate an existing customer or admin via email or username."""
    if request.user.is_authenticated:
        return redirect("catalogue:home")

    form = CustomerLoginForm(request, data=request.POST or None)
    if request.method == "POST":
        if form.is_valid():
            user = form.get_user()
            login(request, user)
            messages.success(request, f"Welcome back, {user.display_name}.")
            default_target = (
                reverse("dashboard:manage_overview")
                if (user.is_admin_role or user.is_staff)
                else reverse("catalogue:home")
            )
            return redirect(_get_safe_redirect_url(request, default=default_target))
        messages.error(request, "Unable to sign in. Please check your credentials.")

    return render(
        request,
        "accounts/login.html",
        {"form": form, "next": _get_safe_redirect_url(request, default="")},
    )


@require_POST
def logout_view(request: HttpRequest) -> HttpResponse:
    """Log out the current user via POST for CSRF safety and clear browser session artifacts."""
    logout(request)
    messages.info(request, "You have been signed out.")
    response = redirect("catalogue:home")
    # Preserve "storage" so user's local theme preference survives logout.
    response["Clear-Site-Data"] = '"cookies", "cache"'
    return response


@login_required
def profile_view(request: HttpRequest) -> HttpResponse:
    """Display and update profile preferences or swap address edit section via AJAX."""
    edit_id = request.GET.get("edit_address")
    editing_addr = get_object_or_404(UserAddress, pk=edit_id, user=request.user) if edit_id and edit_id.isdigit() else None
    if request.method == "GET" and is_ajax_request(request):
        return render_partial_response(request, "accounts/_address_section.html", _address_section_ctx(request.user, editing_addr))
    form = ProfileUpdateForm(request.POST or None, instance=request.user)
    if request.method == "POST":
        return _handle_profile_post(request, form)
    context = {
        **get_user_profile_context(request.user),
        "form": form,
        "editing_address": editing_addr,
        "address_form": UserAddressForm(instance=editing_addr),
    }
    return render(request, "accounts/profile.html", context)


def _handle_profile_post(request: HttpRequest, form: ProfileUpdateForm) -> HttpResponse:
    """Process profile POST with strict idempotency and AJAX/PRG response."""
    if not is_submission_token_valid(request):
        msg = "This request was already processed."
        if is_ajax_request(request):
            return render_partial_response(request, "accounts/_profile_form_section.html", {"form": ProfileUpdateForm(instance=request.user)}, toast=msg, variant="info")
        messages.info(request, msg)
        return redirect("accounts:profile")
    if form.is_valid():
        consume_submission_token(request)
        update_user_profile(request.user, form.cleaned_data)
        if is_ajax_request(request):
            return render_partial_response(request, "accounts/_profile_form_section.html", {"form": ProfileUpdateForm(instance=request.user)}, toast="Profile and reading preferences saved.")
        messages.success(request, "Profile and reading preferences saved.")
        return redirect("accounts:profile")
    if is_ajax_request(request):
        return render_partial_response(request, "accounts/_profile_form_section.html", {"form": form}, toast="Please correct the highlighted profile errors.", variant="danger", status=422)
    messages.error(request, "Please correct the highlighted profile errors.")
    return render(request, "accounts/profile.html", {**get_user_profile_context(request.user), "form": form, **_address_section_ctx(request.user)})


@login_required
@require_POST
def save_address_view(request: HttpRequest, address_id: int | None = None) -> HttpResponse:
    """Create or update a saved delivery address in-place via AJAX or PRG."""
    if not is_submission_token_valid(request):
        return _address_response(request, "This request was already processed.", variant="info")
    existing = get_object_or_404(UserAddress, pk=address_id, user=request.user) if address_id else None
    address_form = UserAddressForm(request.POST, instance=existing)
    if address_form.is_valid():
        try:
            consume_submission_token(request)
            saved = save_user_address(request.user, address_form.cleaned_data, address_id=address_id, expected_updated_at=request.POST.get("expected_updated_at", "").strip())
            return _address_response(request, f'Saved address "{saved.label}".')
        except ValidationError as exc:
            return _address_response(request, get_validation_error_message(exc), variant="danger", status=422)
    return _address_response(request, "Please correct the highlighted address fields.", variant="danger", status=422, editing=existing, form=address_form)


def _address_response(
    request: HttpRequest,
    message: str,
    *,
    variant: str = "success",
    status: int = 200,
    editing: UserAddress | None = None,
    form: UserAddressForm | None = None,
) -> HttpResponse:
    """Return partial HTML for AJAX address mutations or full-page/PRG fallback."""
    ctx = _address_section_ctx(request.user, editing_address=editing, address_form=form)
    if is_ajax_request(request):
        return render_partial_response(request, "accounts/_address_section.html", ctx, toast=message, variant=variant, status=status)
    if status == 200:
        (messages.info if variant == "info" else messages.success)(request, message)
        return redirect(f"{reverse('accounts:profile')}#address-book")
    messages.error(request, message)
    return render(request, "accounts/profile.html", {**get_user_profile_context(request.user), "form": ProfileUpdateForm(instance=request.user), **ctx})


@login_required
@require_POST
def set_default_address_view(request: HttpRequest, address_id: int) -> HttpResponse:
    """Mark one saved address as default with idempotency and AJAX swap."""
    if not consume_submission_token(request):
        return _address_response(request, "This request was already processed.", variant="info")
    try:
        addr = set_default_address(request.user, address_id)
        return _address_response(request, f'"{addr.label}" is now your default delivery address.')
    except UserAddress.DoesNotExist as exc:
        raise Http404("Address not found.") from exc


@login_required
@require_POST
def delete_address_view(request: HttpRequest, address_id: int) -> HttpResponse:
    """Delete a saved delivery address owned by the user via AJAX or PRG."""
    if not consume_submission_token(request):
        return _address_response(request, "This request was already processed.", variant="info")
    try:
        delete_user_address(request.user, address_id)
        return _address_response(request, "Saved address removed.", variant="info")
    except UserAddress.DoesNotExist as exc:
        raise Http404("Address not found.") from exc
