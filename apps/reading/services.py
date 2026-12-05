"""State-changing business logic for wishlist, reading list, and annual reading goals."""

from __future__ import annotations

from typing import Any

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.utils import timezone

from apps.catalogue.models import Book
from apps.core.validators import validate_reading_goal

from .models import ReadingList, Wishlist

User = get_user_model()


def _calculate_goal_metrics(user: User) -> dict[str, Any]:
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
    return {
        "completed_this_year": completed_this_year,
        "goal": goal,
        "progress_pct": progress_pct,
        "books_remaining": books_remaining,
        "counts": {
            "reading": raw_counts.get(ReadingList.Status.READING, 0),
            "want_to_read": raw_counts.get(ReadingList.Status.WANT_TO_READ, 0),
            "completed": raw_counts.get(ReadingList.Status.COMPLETED, 0),
        },
    }


@transaction.atomic
def toggle_wishlist(user: User, book_id: int) -> dict[str, Any]:
    """Add or remove a book from the user's wishlist and return updated state."""
    book = Book.objects.get(pk=book_id)
    existing = Wishlist.objects.select_for_update().filter(user=user, book=book).first()

    if existing is not None:
        existing.delete()
        status = "removed"
    else:
        try:
            with transaction.atomic():
                Wishlist.objects.create(user=user, book=book)
            status = "added"
        except IntegrityError:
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
        try:
            with transaction.atomic():
                entry, _ = ReadingList.objects.select_for_update().update_or_create(
                    user=user,
                    book=book,
                    defaults={
                        "status": normalized,
                        "completed_at": completed_at,
                    },
                )
        except IntegrityError:
            entry = ReadingList.objects.select_for_update().get(user=user, book=book)
            entry.status = normalized
            entry.completed_at = completed_at
            entry.save(update_fields=["status", "completed_at", "updated_at"])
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
    parsed_goal = validate_reading_goal(new_goal)
    user.annual_reading_goal = parsed_goal
    user.save(update_fields=["annual_reading_goal"])
    return parsed_goal
