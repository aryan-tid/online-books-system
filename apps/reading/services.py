"""State-changing business logic for wishlist, reading list, and annual reading goals."""

from __future__ import annotations

from typing import Any

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.catalogue.models import Book

from .models import ReadingList, Wishlist

User = get_user_model()


def _calculate_goal_metrics(user: User) -> dict[str, int]:
    """Compute annual reading goal progress metrics for the current calendar year."""
    current_year = timezone.localdate().year
    completed_this_year = ReadingList.objects.filter(
        user=user,
        status=ReadingList.Status.COMPLETED,
        completed_at__year=current_year,
    ).count()
    goal = user.annual_reading_goal
    progress_pct = min(100, round((completed_this_year / goal) * 100)) if goal > 0 else 0
    books_remaining = max(0, goal - completed_this_year)
    return {
        "completed_this_year": completed_this_year,
        "goal": goal,
        "progress_pct": progress_pct,
        "books_remaining": books_remaining,
    }


@transaction.atomic
def toggle_wishlist(user: User, book_id: int) -> dict[str, Any]:
    """Add or remove a book from the user's wishlist and return updated state."""
    book = Book.objects.get(pk=book_id)
    existing = Wishlist.objects.filter(user=user, book=book).first()

    if existing is not None:
        existing.delete()
        status = "removed"
    else:
        Wishlist.objects.create(user=user, book=book)
        status = "added"

    wishlist_count = Wishlist.objects.filter(user=user).count()
    return {
        "status": status,
        "wishlist_count": wishlist_count,
        "book_id": book.pk,
        "book_title": book.title,
    }


@transaction.atomic
def set_reading_status(user: User, book_id: int, status: str | None) -> dict[str, Any]:
    """Create, update, or remove a user's reading list entry and return updated goal progress."""
    normalized = (status or "NONE").strip().upper()
    valid_statuses = set(ReadingList.Status.values) | {"NONE"}
    if normalized not in valid_statuses:
        raise ValidationError("Invalid reading list status.")

    book = Book.objects.get(pk=book_id)

    if normalized == "NONE":
        ReadingList.objects.filter(user=user, book=book).delete()
        label = "Not on shelf"
    else:
        completed_at = timezone.now() if normalized == ReadingList.Status.COMPLETED else None
        entry, _ = ReadingList.objects.update_or_create(
            user=user,
            book=book,
            defaults={
                "status": normalized,
                "completed_at": completed_at,
            },
        )
        label = entry.get_status_display()

    metrics = _calculate_goal_metrics(user)
    return {
        "status": normalized,
        "label": label,
        "book_id": book.pk,
        "book_title": book.title,
        **metrics,
    }


@transaction.atomic
def update_reading_goal(user: User, new_goal: int | str) -> int:
    """Validate (1..365) and persist the user's annual reading goal."""
    try:
        parsed_goal = int(new_goal)
    except (TypeError, ValueError) as exc:
        raise ValidationError("Annual reading goal must be a whole number.") from exc

    if parsed_goal < 1 or parsed_goal > 365:
        raise ValidationError("Annual reading goal must be between 1 and 365 books.")

    user.annual_reading_goal = parsed_goal
    user.save(update_fields=["annual_reading_goal"])
    return parsed_goal
