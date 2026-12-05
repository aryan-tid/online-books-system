"""Template context processors for the orders application."""

from __future__ import annotations

from typing import Any

from django.http import HttpRequest

from .models import CartItem


def cart_badge(request: HttpRequest) -> dict[str, Any]:
    """Expose total cart count and book-keyed cart item map across all templates."""
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return {"cart_item_count": 0, "cart_items_by_book": {}}

    rows = list(
        CartItem.objects.filter(cart__user=user).values("id", "book_id", "quantity")
    )
    total_count = sum(int(row["quantity"]) for row in rows)
    items_by_book = {
        int(row["book_id"]): {
            "item_id": int(row["id"]),
            "quantity": int(row["quantity"]),
        }
        for row in rows
    }
    return {
        "cart_item_count": total_count,
        "cart_items_by_book": items_by_book,
    }
