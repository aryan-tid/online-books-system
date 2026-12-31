"""State-changing business logic for wishlist, reading list, and annual reading goals."""

from __future__ import annotations

from typing import Any

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from .selectors import get_goal_metrics
from django.utils import timezone

from apps.catalogue.models import Book
from apps.core.validators import validate_reading_goal

from .models import ReadingList, Wishlist

User = get_user_model()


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
    normalized = (status or "").strip().upper()
    valid_statuses = set(ReadingList.Status.values) | {"NONE"}
    if normalized not in valid_statuses:
        raise ValidationError("Invalid reading list status.")

    book = Book.objects.get(pk=book_id)

    user = User.objects.select_for_update().get(pk=user.pk)
    if normalized == "NONE":
        ReadingList.objects.filter(user=user, book=book).delete()
        label = "Not on shelf"
    else:
        entry = ReadingList.objects.select_for_update().filter(user=user, book=book).first()
        if not entry or entry.status != normalized:
            entry = entry or ReadingList(user=user, book=book)
            entry.status = normalized
            entry.completed_at = timezone.now() if normalized == ReadingList.Status.COMPLETED else None
            entry.save()
        label = entry.get_status_display()

    metrics = get_goal_metrics(user)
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
