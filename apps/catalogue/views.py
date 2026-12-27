"""Thin HTTP controllers for the catalogue storefront, search, books, genres, authors, and reviews."""

from __future__ import annotations

from typing import Any

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.core.http import is_ajax_request, render_partial_response
from apps.core.idempotency import consume_submission_token, is_submission_token_valid
from apps.core.ratelimit import rate_limit

from .forms import BookReviewForm
from .models import Book
from .selectors import (
    get_all_authors_directory,
    get_all_genres_directory,
    get_author_profile,
    get_book_detail_with_related,
    get_book_list_context,
    get_genre_shelf,
    get_search_suggestions,
    get_storefront_home_context,
)
from .services import submit_book_review


def home_view(request: HttpRequest) -> HttpResponse:
    """Render the Storefront Home page with genre highlights, featured, and recent books."""
    context = get_storefront_home_context(user=request.user)
    return render(request, "catalogue/home.html", context)


def book_list_view(request: HttpRequest) -> HttpResponse:
    """Render the unified searchable, filterable, and paginated book catalogue."""
    context = get_book_list_context(request.GET, user=request.user)
    return render(request, "catalogue/book_list.html", context)


def book_detail_view(request: HttpRequest, slug: str) -> HttpResponse:
    """Render a single book detail page with metadata, reviews, and related titles."""
    context = get_book_detail_with_related(slug, user=request.user)
    user_review = context.get("user_review")
    initial = {
        "rating": user_review.rating if user_review else 5,
        "comment": user_review.comment if user_review else "",
    }
    context["review_form"] = BookReviewForm(initial=initial)
    return render(request, "catalogue/book_detail.html", context)


@rate_limit("suggest", limit=60, window_seconds=60, methods=("GET",))
def book_suggest_view(request: HttpRequest) -> JsonResponse:
    """Return lightweight live search autocomplete suggestions as JSON."""
    payload = get_search_suggestions(request.GET.get("q", ""), limit=5)
    return JsonResponse(payload)


def genre_list_view(request: HttpRequest) -> HttpResponse:
    """Render the Genres Directory page with edition previews and live filtering."""
    query = request.GET.get("q", "").strip()
    genres = get_all_genres_directory(query=query)
    return render(request, "catalogue/genre_list.html", {"genres": genres, "query": query})


def author_list_view(request: HttpRequest) -> HttpResponse:
    """Render the Authors Directory page with A-Z quick jump and search."""
    context = get_all_authors_directory(
        query=request.GET.get("q", ""),
        letter=request.GET.get("letter", ""),
    )
    return render(request, "catalogue/author_list.html", context)


def genre_detail_view(request: HttpRequest, slug: str) -> HttpResponse:
    """Render a genre shelf page with description and sorted books."""
    sort_by = request.GET.get("sort", "newest")
    context = get_genre_shelf(slug, sort_by=sort_by, user=request.user)
    return render(request, "catalogue/genre_detail.html", context)


def author_detail_view(request: HttpRequest, author_id: int) -> HttpResponse:
    """Render an author profile page with biography and bibliography."""
    sort_by = request.GET.get("sort", "newest")
    context = get_author_profile(author_id, sort_by=sort_by, user=request.user)
    return render(request, "catalogue/author_detail.html", context)


def _review_ctx(slug: str, user: Any, form: BookReviewForm | None = None) -> dict[str, Any]:
    """Build context for _reviews_section.html with pre-populated or bound review form."""
    context = get_book_detail_with_related(slug, user=user)
    if form is None:
        user_review = context.get("user_review")
        form = BookReviewForm(
            initial={"rating": user_review.rating if user_review else 5, "comment": user_review.comment if user_review else ""}
        )
    context["review_form"] = form
    return context


@login_required
@require_POST
def submit_review_view(request: HttpRequest, slug: str) -> HttpResponse:
    """Create or update the authenticated user's review via AJAX partial or PRG."""
    book = get_object_or_404(Book, slug=slug)
    if not is_submission_token_valid(request):
        if is_ajax_request(request):
            return render_partial_response(request, "catalogue/_reviews_section.html", _review_ctx(slug, request.user), toast="This request was already processed.", variant="info")
        messages.info(request, "This request was already processed.")
        return redirect(f"{reverse('catalogue:book_detail', kwargs={'slug': slug})}#reviews")
    form = BookReviewForm(request.POST)
    if form.is_valid():
        consume_submission_token(request)
        submit_book_review(request.user, book.pk, form.cleaned_data["rating"], form.cleaned_data["comment"])
        if is_ajax_request(request):
            return render_partial_response(request, "catalogue/_reviews_section.html", _review_ctx(slug, request.user), toast="Thank you! Your review has been published.")
        messages.success(request, "Thank you! Your review has been published.")
        return redirect(f"{reverse('catalogue:book_detail', kwargs={'slug': slug})}#reviews")
    if is_ajax_request(request):
        return render_partial_response(request, "catalogue/_reviews_section.html", _review_ctx(slug, request.user, form), toast="Please correct the highlighted review errors.", variant="danger", status=422)
    messages.error(request, "Please correct the highlighted review errors.")
    return render(request, "catalogue/book_detail.html", _review_ctx(slug, request.user, form))
