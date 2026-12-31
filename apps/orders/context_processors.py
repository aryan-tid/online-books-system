"""Template context processors for the orders application."""

from __future__ import annotations

from typing import Any

from django.http import HttpRequest

from .selectors import get_cart_badge


def cart_badge(request: HttpRequest) -> dict[str, Any]:
    """Expose total cart count and book-keyed cart item map across all templates."""
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {"cart_item_count": 0, "cart_items_by_book": {}}

    return get_cart_badge(user)
