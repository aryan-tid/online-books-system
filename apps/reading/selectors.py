"""Read-only queries and dashboard aggregations for wishlist and reading progress."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from django.contrib.auth import get_user_model
from django.db.models import Avg, Count
from django.utils import timezone

from apps.catalogue.models import Book
from apps.orders.selectors import attach_pricing_to_books

from .models import ReadingList, Wishlist

User = get_user_model()

VALID_LIBRARY_TABS = (
    "overview",
    "reading",
    "want_to_read",
    "completed",
    "wishlist",
)


def get_user_book_states(user: Any, book_ids: Iterable[int]) -> dict[str, Any]:
    """Return wishlisted book IDs and reading-list status mapping for a user."""
    ids = [book_id for book_id in book_ids if book_id]
    if not user or not getattr(user, "is_authenticated", False) or not ids:
        return {"wishlisted_ids": set(), "reading_statuses": {}}

    wishlisted_ids = set(
        Wishlist.objects.filter(user=user, book_id__in=ids).values_list("book_id", flat=True)
    )
    reading_statuses = dict(
        ReadingList.objects.filter(user=user, book_id__in=ids).values_list("book_id", "status")
    )
    return {
        "wishlisted_ids": wishlisted_ids,
        "reading_statuses": reading_statuses,
    }


def _annotate_books_map(book_ids: list[int]) -> dict[int, Book]:
    """Fetch books with author, genre, and review aggregates keyed by book ID."""
    if not book_ids:
        return {}
    annotated = (
        Book.objects.filter(pk__in=book_ids)
        .select_related("author", "genre")
        .annotate(
            avg_rating=Avg("reviews__rating"),
            review_count=Count("reviews", distinct=True),
        )
    )
    return {book.pk: book for book in annotated}


def get_my_library_context(user: User, active_tab: str = "overview") -> dict[str, Any]:
    """Return optimized reading dashboard metrics, shelf lists, and wishlist items."""
    from apps.catalogue.selectors import get_personalized_recommendations

    normalized_tab = active_tab if active_tab in VALID_LIBRARY_TABS else "overview"

    reading_entries = list(
        ReadingList.objects.filter(user=user)
        .select_related("book__author", "book__genre")
        .order_by("-updated_at")
    )
    wishlist_entries = list(
        Wishlist.objects.filter(user=user)
        .select_related("book__author", "book__genre")
        .order_by("-added_at")
    )

    all_book_ids = list({e.book_id for e in reading_entries} | {w.book_id for w in wishlist_entries})
    annotated_books = _annotate_books_map(all_book_ids)

    for entry in reading_entries:
        if entry.book_id in annotated_books:
            entry.book = annotated_books[entry.book_id]

    for wish in wishlist_entries:
        if wish.book_id in annotated_books:
            wish.book = annotated_books[wish.book_id]

    currently_reading = [e for e in reading_entries if e.status == ReadingList.Status.READING]
    want_to_read = [e for e in reading_entries if e.status == ReadingList.Status.WANT_TO_READ]
    completed_books = [e for e in reading_entries if e.status == ReadingList.Status.COMPLETED]

    current_year = timezone.localdate().year
    completed_this_year = sum(
        1
        for entry in completed_books
        if entry.completed_at and entry.completed_at.year == current_year
    )
    annual_reading_goal = user.annual_reading_goal
    progress_pct = (
        min(100, round((completed_this_year / annual_reading_goal) * 100))
        if annual_reading_goal > 0
        else 0
    )
    books_remaining = max(0, annual_reading_goal - completed_this_year)

    total_pages_read = sum((entry.book.page_count or 0) for entry in completed_books)
    total_completed = len(completed_books)
    genre_counts: dict[tuple[str, str], int] = {}
    for entry in completed_books:
        key = (entry.book.genre.name, entry.book.genre.slug)
        genre_counts[key] = genre_counts.get(key, 0) + 1
    genre_breakdown = [
        {
            "genre_name": name,
            "genre_slug": slug,
            "count": count,
            "pct": round((count / total_completed) * 100) if total_completed else 0,
        }
        for (name, slug), count in sorted(
            genre_counts.items(),
            key=lambda item: (-item[1], item[0][0]),
        )
    ]

    recommended_books = get_personalized_recommendations(user, limit=4)
    attach_pricing_to_books([*annotated_books.values(), *recommended_books], user=user)

    return {
        "active_tab": normalized_tab,
        "current_year": current_year,
        "completed_this_year": completed_this_year,
        "annual_reading_goal": annual_reading_goal,
        "progress_pct": progress_pct,
        "books_remaining": books_remaining,
        "total_pages_read": total_pages_read,
        "genre_breakdown": genre_breakdown,
        "currently_reading": currently_reading,
        "want_to_read": want_to_read,
        "completed_books": completed_books,
        "wishlist_items": wishlist_entries,
        "recommended_books": recommended_books,
        "wishlisted_ids": {w.book_id for w in wishlist_entries},
        "reading_statuses": {e.book_id: e.status for e in reading_entries},
        "reading_status_choices": ReadingList.Status.choices,
        "counts": {
            "reading": len(currently_reading),
            "want_to_read": len(want_to_read),
            "completed": len(completed_books),
            "wishlist": len(wishlist_entries),
            "total_shelf": len(reading_entries),
        },
    }
