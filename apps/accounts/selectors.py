"""Read-only queries for user accounts and profile summaries."""

from __future__ import annotations

from typing import Any

from django.contrib.auth import get_user_model
from django.utils import timezone

from apps.reading.models import ReadingList, Wishlist

User = get_user_model()


def get_user_profile_context(user: User) -> dict[str, Any]:
    """Return profile metadata, favorite genres, and quick reading activity counts."""
    current_year = timezone.localdate().year
    favorite_genres = list(user.favorite_genres.order_by("name"))
    wishlist_count = Wishlist.objects.filter(user=user).count()
    reading_count = ReadingList.objects.filter(
        user=user,
        status=ReadingList.Status.READING,
    ).count()
    completed_this_year = ReadingList.objects.filter(
        user=user,
        status=ReadingList.Status.COMPLETED,
        completed_at__year=current_year,
    ).count()

    return {
        "profile_user": user,
        "favorite_genres": favorite_genres,
        "wishlist_count": wishlist_count,
        "reading_count": reading_count,
        "completed_this_year": completed_this_year,
        "current_year": current_year,
    }
