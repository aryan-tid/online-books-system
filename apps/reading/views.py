"""Thin HTTP and JSON AJAX controllers for My Library, wishlist, and reading progress."""

from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.catalogue.models import Book
from apps.core.http import get_validation_error_message, is_ajax_request, mutation_value, render_partial_response
from apps.core.idempotency import single_submission

from .forms import ReadingGoalForm
from .selectors import get_goal_metrics, get_my_library_context
from .services import set_reading_status, toggle_wishlist, update_reading_goal


@login_required
def my_library_view(request: HttpRequest) -> HttpResponse:
    """Render the authenticated user's My Library hub and reading goal progress."""
    active_tab = request.GET.get("tab", "overview")
    context = get_my_library_context(request.user, active_tab=active_tab, page_number=request.GET.get("page", 1))
    context["goal_form"] = ReadingGoalForm(initial={"annual_reading_goal": context["annual_reading_goal"]})
    if is_ajax_request(request):
        return render_partial_response(request, "reading/_library.html", context)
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
    if is_ajax_request(request):
        ctx = get_goal_metrics(request.user)
        ctx["goal_form"] = form or ReadingGoalForm(initial={"annual_reading_goal": ctx["annual_reading_goal"]})
        return render_partial_response(request, "reading/_goal_banner.html", ctx, toast=message, variant=variant, status=status)
    if status == 200:
        (messages.info if variant == "info" else messages.success)(request, message)
        return redirect("reading:my_library")
    ctx = get_my_library_context(request.user)
    ctx["goal_form"] = form or ReadingGoalForm(initial={"annual_reading_goal": ctx["annual_reading_goal"]})
    messages.error(request, message)
    return render(request, "reading/my_library.html", ctx)


@login_required
@require_POST
@single_submission
def update_goal_view(request: HttpRequest) -> HttpResponse:
    """Update the user's annual reading goal via AJAX partial or PRG."""
    form = ReadingGoalForm(request.POST)
    if form.is_valid():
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
        return JsonResponse(set_reading_status(request.user, book_id, mutation_value(request, "status")))
    except Book.DoesNotExist:
        return JsonResponse({"error": "Book not found."}, status=404)
    except ValidationError as exc:
        return JsonResponse({"error": get_validation_error_message(exc)}, status=400)
