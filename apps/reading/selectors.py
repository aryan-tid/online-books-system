"""Read-only queries and dashboard aggregations for wishlist and reading progress."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any
from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db.models import Avg, Count, Sum
from django.db.models.functions import Coalesce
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
SHELF_PAGE_SIZE = 12
OVERVIEW_PREVIEW_LIMIT = 4
_TAB_STATUS_MAP = {
    "reading": ReadingList.Status.READING,
    "want_to_read": ReadingList.Status.WANT_TO_READ,
    "completed": ReadingList.Status.COMPLETED,
}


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


def get_goal_metrics(user: User) -> dict[str, Any]:
    """Compute annual reading goal progress and shelf counts for the current calendar year."""
    current_year = timezone.localdate().year
    completed_this_year = ReadingList.objects.filter(
        user=user,
        status=ReadingList.Status.COMPLETED,
        completed_at__year=current_year,
    ).count()
    raw_counts = {
        row["status"]: row["count"]
        for row in ReadingList.objects.filter(user=user).values("status").annotate(count=Count("id"))
    }
    goal = user.annual_reading_goal
    progress_pct = min(100, round((completed_this_year / goal) * 100)) if goal > 0 else 0
    books_remaining = max(0, goal - completed_this_year)
    reading_count = raw_counts.get(ReadingList.Status.READING, 0)
    want_count = raw_counts.get(ReadingList.Status.WANT_TO_READ, 0)
    completed_count = raw_counts.get(ReadingList.Status.COMPLETED, 0)
    return {
        "current_year": current_year,
        "annual_reading_goal": goal,
        "completed_this_year": completed_this_year,
        "goal": goal,
        "progress_pct": progress_pct,
        "books_remaining": books_remaining,
        "counts": {
            "reading": reading_count,
            "want_to_read": want_count,
            "completed": completed_count,
            "total_shelf": reading_count + want_count + completed_count,
        },
    }


def _get_completed_reading_insights(user: User, total_completed: int) -> tuple[int, list[dict[str, Any]]]:
    """Aggregate total pages read and genre breakdown strictly in SQL."""
    completed_qs = ReadingList.objects.filter(user=user, status=ReadingList.Status.COMPLETED)
    total_pages_read = completed_qs.aggregate(total=Coalesce(Sum("book__page_count"), 0))["total"]
    if not total_completed:
        return total_pages_read, []
    genre_rows = (
        completed_qs.values("book__genre__name", "book__genre__slug")
        .annotate(count=Count("id"))
        .order_by("-count", "book__genre__name")
    )
    genre_breakdown = [
        {
            "genre_name": row["book__genre__name"],
            "genre_slug": row["book__genre__slug"],
            "count": row["count"],
            "pct": round((row["count"] / total_completed) * 100),
        }
        for row in genre_rows
    ]
    return total_pages_read, genre_breakdown


def get_my_library_context(
    user: User,
    active_tab: str = "overview",
    page_number: str | int = 1,
) -> dict[str, Any]:
    """Return bounded reading dashboard metrics, paginated shelf lists, and wishlist items."""
    from apps.catalogue.selectors import get_personalized_recommendations

    normalized_tab = active_tab if active_tab in VALID_LIBRARY_TABS else "overview"
    metrics = get_goal_metrics(user)
    wishlist_count = Wishlist.objects.filter(user=user).count()
    counts = {**metrics["counts"], "wishlist": wishlist_count}

    total_pages_read = 0
    genre_breakdown: list[dict[str, Any]] = []
    currently_reading: list[ReadingList] = []
    want_to_read: list[ReadingList] = []
    completed_books: list[ReadingList] = []
    wishlist_entries: list[Wishlist] = []
    recommended_books: list[Book] = []
    page_obj = None
    base_query_string = ""

    if normalized_tab == "overview":
        total_pages_read, genre_breakdown = _get_completed_reading_insights(user, counts["completed"])
        reading_base = ReadingList.objects.filter(user=user).select_related("book__author", "book__genre")
        currently_reading = list(reading_base.filter(status=ReadingList.Status.READING).order_by("-updated_at", "-pk")[:OVERVIEW_PREVIEW_LIMIT])
        want_to_read = list(reading_base.filter(status=ReadingList.Status.WANT_TO_READ).order_by("-updated_at", "-pk")[:OVERVIEW_PREVIEW_LIMIT])
        wishlist_entries = list(
            Wishlist.objects.filter(user=user)
            .select_related("book__author", "book__genre")
            .order_by("-added_at", "-pk")[:OVERVIEW_PREVIEW_LIMIT]
        )
        recommended_books = get_personalized_recommendations(user, limit=4)
    elif normalized_tab == "wishlist":
        qs = Wishlist.objects.filter(user=user).select_related("book__author", "book__genre").order_by("-added_at", "-pk")
        page_obj = Paginator(qs, SHELF_PAGE_SIZE).get_page(page_number)
        wishlist_entries = list(page_obj.object_list)
        base_query_string = urlencode({"tab": normalized_tab})
    else:
        status = _TAB_STATUS_MAP[normalized_tab]
        qs = (
            ReadingList.objects.filter(user=user, status=status)
            .select_related("book__author", "book__genre")
            .order_by("-updated_at", "-pk")
        )
        page_obj = Paginator(qs, SHELF_PAGE_SIZE).get_page(page_number)
        entries = list(page_obj.object_list)
        if normalized_tab == "reading":
            currently_reading = entries
        elif normalized_tab == "want_to_read":
            want_to_read = entries
        else:
            completed_books = entries
        base_query_string = urlencode({"tab": normalized_tab})

    wishlist_book_ids = [w.book_id for w in wishlist_entries]
    priced_book_ids = list(dict.fromkeys(wishlist_book_ids))
    annotated_books = _annotate_books_map(priced_book_ids)
    for wish in wishlist_entries:
        if wish.book_id in annotated_books:
            wish.book = annotated_books[wish.book_id]

    to_price = [*annotated_books.values(), *recommended_books]
    if to_price:
        attach_pricing_to_books(to_price, user=user)
    state_ids = list({*priced_book_ids, *(b.pk for b in recommended_books)})
    states = get_user_book_states(user, state_ids)

    return {
        "active_tab": normalized_tab,
        **metrics,
        "counts": counts,
        "total_pages_read": total_pages_read,
        "genre_breakdown": genre_breakdown,
        "currently_reading": currently_reading,
        "want_to_read": want_to_read,
        "completed_books": completed_books,
        "wishlist_items": wishlist_entries,
        "recommended_books": recommended_books,
        "page_obj": page_obj,
        "base_query_string": base_query_string,
        "reading_status_choices": ReadingList.Status.choices,
        **states,
    }
