"""Thin HTTP controllers for the catalogue storefront, search, books, genres, and authors."""

from django.http import HttpRequest, HttpResponse
from django.shortcuts import render

from .selectors import (
    get_author_profile,
    get_book_detail_with_related,
    get_book_list_context,
    get_genre_shelf,
    get_storefront_home_context,
)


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
    return render(request, "catalogue/book_detail.html", context)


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
