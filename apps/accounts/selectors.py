"""Read-only queries for user accounts and profile summaries."""

from __future__ import annotations

from typing import Any

from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404

from apps.reading.models import Wishlist

from .models import UserAddress

User = get_user_model()


def get_user_addresses(user: User) -> list[UserAddress]:
    """Return all saved addresses for a user ordered default-first."""
    if not user or not getattr(user, "is_authenticated", False):
        return []
    return list(UserAddress.objects.filter(user=user).order_by("-is_default", "-created_at"))


def get_user_profile_context(user: User) -> dict[str, Any]:
    """Return profile metadata, favorite genres, and quick reading activity counts."""
    from apps.reading.selectors import get_goal_metrics

    metrics = get_goal_metrics(user)
    favorite_genres = list(user.favorite_genres.order_by("name"))
    wishlist_count = Wishlist.objects.filter(user=user).count()

    return {
        "profile_user": user,
        "favorite_genres": favorite_genres,
        "saved_addresses": get_user_addresses(user),
        "wishlist_count": wishlist_count,
        "reading_count": metrics["counts"]["reading"],
        "completed_this_year": metrics["completed_this_year"],
        "current_year": metrics["current_year"],
    }


def find_user_address(user: User, address_id: int) -> UserAddress | None:
    return UserAddress.objects.filter(pk=address_id, user=user).first()


def get_user_address(user: User, address_id: int) -> UserAddress:
    return get_object_or_404(UserAddress, pk=address_id, user=user)
