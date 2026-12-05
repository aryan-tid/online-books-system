"""Thin HTTP controller for lightweight live session/cart/wishlist state revalidation."""

from __future__ import annotations

from django.http import HttpRequest, JsonResponse

from apps.orders.context_processors import cart_badge
from apps.reading.models import Wishlist


def state_view(request: HttpRequest) -> JsonResponse:
    """Return fresh cart and wishlist state JSON for bfcache pageshow revalidation."""
    cart_data = cart_badge(request)
    is_auth = bool(request.user.is_authenticated)
    wishlisted_ids = (
        list(Wishlist.objects.filter(user=request.user).values_list("book_id", flat=True))
        if is_auth
        else []
    )
    return JsonResponse(
        {
            "authenticated": is_auth,
            "cart_item_count": cart_data["cart_item_count"],
            "cart_items_by_book": {str(k): v for k, v in cart_data["cart_items_by_book"].items()},
            "wishlisted_ids": wishlisted_ids,
        }
    )
