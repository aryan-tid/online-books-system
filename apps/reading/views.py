"""Thin HTTP and JSON AJAX controllers for My Library, wishlist, and reading progress."""

from __future__ import annotations

import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.catalogue.models import Book
from apps.core.http import get_validation_error_message, is_ajax_request, render_partial_response
from apps.core.idempotency import consume_submission_token, is_submission_token_valid

from .forms import ReadingGoalForm
from .selectors import get_my_library_context
from .services import set_reading_status, toggle_wishlist, update_reading_goal


def _extract_reading_status(request: HttpRequest) -> str:
    """Read requested reading status from JSON body or POST form payload."""
    if request.content_type and "application/json" in request.content_type:
        try:
            data = json.loads(request.body.decode("utf-8") or "{}")
            return str(data.get("status", ""))
        except (ValueError, TypeError):
            return ""
    return request.POST.get("status", "")


@login_required
def my_library_view(request: HttpRequest) -> HttpResponse:
    """Render the authenticated user's My Library hub and reading goal progress."""
    active_tab = request.GET.get("tab", "overview")
    context = get_my_library_context(request.user, active_tab=active_tab)
    context["goal_form"] = ReadingGoalForm(initial={"annual_reading_goal": context["annual_reading_goal"]})
    return render(request, "reading/my_library.html", context)


def _goal_response(
    request: HttpRequest,
    message: str,
    *,
    form: ReadingGoalForm | None = None,
    variant: str = "success",
    status: int = 200,
) -> HttpResponse:
    """Return partial HTML for AJAX goal updates or PRG/full-page fallback."""
    ctx = get_my_library_context(request.user)
    ctx["goal_form"] = form or ReadingGoalForm(initial={"annual_reading_goal": ctx["annual_reading_goal"]})
    if is_ajax_request(request):
        return render_partial_response(request, "reading/_goal_banner.html", ctx, toast=message, variant=variant, status=status)
    if status == 200:
        (messages.info if variant == "info" else messages.success)(request, message)
        return redirect("reading:my_library")
    messages.error(request, message)
    return render(request, "reading/my_library.html", ctx)


@login_required
@require_POST
def update_goal_view(request: HttpRequest) -> HttpResponse:
    """Update the user's annual reading goal via AJAX partial or PRG."""
    if not is_submission_token_valid(request):
        return _goal_response(request, "This request was already processed.", variant="info")
    form = ReadingGoalForm(request.POST)
    if form.is_valid():
        consume_submission_token(request)
        goal = update_reading_goal(request.user, form.cleaned_data["annual_reading_goal"])
        return _goal_response(request, f"Annual reading goal updated to {goal} books.")
    return _goal_response(
        request,
        "Please enter a valid annual reading goal between 1 and 365.",
        form=form,
        variant="danger",
        status=422,
    )


@require_POST
def toggle_wishlist_view(request: HttpRequest, book_id: int) -> JsonResponse:
    """Toggle wishlist state for a book via JSON AJAX."""
    if not request.user.is_authenticated:
        return JsonResponse(
            {"error": "Please log in to save books to your wishlist.", "login_url": reverse("accounts:login")},
            status=401,
        )
    try:
        return JsonResponse(toggle_wishlist(request.user, book_id))
    except Book.DoesNotExist:
        return JsonResponse({"error": "Book not found."}, status=404)


@require_POST
def set_reading_status_view(request: HttpRequest, book_id: int) -> JsonResponse:
    """Update or remove reading list status for a book via JSON AJAX."""
    if not request.user.is_authenticated:
        return JsonResponse(
            {"error": "Please log in to track your reading list.", "login_url": reverse("accounts:login")},
            status=401,
        )
    try:
        return JsonResponse(set_reading_status(request.user, book_id, _extract_reading_status(request)))
    except Book.DoesNotExist:
        return JsonResponse({"error": "Book not found."}, status=404)
    except ValidationError as exc:
        return JsonResponse({"error": get_validation_error_message(exc)}, status=400)
