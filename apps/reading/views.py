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
    return render(request, "reading/my_library.html", context)


@login_required
@require_POST
def update_goal_view(request: HttpRequest) -> HttpResponse:
    """Update the user's annual reading goal and redirect back to My Library."""
    try:
        updated_goal = update_reading_goal(request.user, request.POST.get("annual_reading_goal", ""))
        messages.success(request, f"Annual reading goal updated to {updated_goal} books.")
    except ValidationError as exc:
        messages.error(request, exc.message)
    return redirect("reading:my_library")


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
        return JsonResponse({"error": exc.message}, status=400)
