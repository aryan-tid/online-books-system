"""Thin HTTP controller for lightweight live session/cart/wishlist state revalidation."""

from __future__ import annotations

from django.http import HttpRequest, JsonResponse

from apps.dashboard.models import Notification
from apps.orders.context_processors import cart_badge
from apps.reading.models import Wishlist


def state_view(request: HttpRequest) -> JsonResponse:
    """Return fresh cart, wishlist, and notification state JSON for bfcache pageshow revalidation."""
    cart_data = cart_badge(request)
    is_auth = bool(request.user.is_authenticated)
    wishlisted_ids = (
        list(Wishlist.objects.filter(user=request.user).values_list("book_id", flat=True))
        if is_auth
        else []
    )
    unread_notifications = (
        Notification.objects.filter(user=request.user, is_read=False).count()
        if is_auth
        else 0
    )
    return JsonResponse(
        {
            "authenticated": is_auth,
            "cart_item_count": cart_data["cart_item_count"],
            "cart_items_by_book": {str(k): v for k, v in cart_data["cart_items_by_book"].items()},
            "wishlisted_ids": wishlisted_ids,
            "unread_notification_count": unread_notifications,
        }
    )
