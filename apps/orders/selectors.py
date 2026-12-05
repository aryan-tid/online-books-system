"""Read-only queries for shopping cart contents, order history, and order details."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from django.db.models import QuerySet
from django.shortcuts import get_object_or_404

from apps.accounts.selectors import get_user_addresses

from .models import Cart, Order

LIFECYCLE_STEPS = [
    (Order.Status.PLACED, "Placed"),
    (Order.Status.PROCESSING, "Processing"),
    (Order.Status.SHIPPED, "Shipped"),
    (Order.Status.DELIVERED, "Delivered"),
]


def get_cart_context(user: Any) -> dict[str, Any]:
    """Return the user's cart items, totals, and stock availability summary."""
    if not user or not getattr(user, "is_authenticated", False):
        return {
            "cart": None,
            "items": [],
            "cart_count": 0,
            "total_amount": Decimal("0.00"),
            "has_stock_issue": False,
        }

    cart = Cart.objects.filter(user=user).first()
    if cart is None:
        return {
            "cart": None,
            "items": [],
            "cart_count": 0,
            "total_amount": Decimal("0.00"),
            "has_stock_issue": False,
        }

    items = list(cart.items.select_related("book__author", "book__genre").order_by("id"))
    cart_count = sum(item.quantity for item in items)
    total_amount = sum((item.sub_total for item in items), Decimal("0.00"))
    has_stock_issue = any(
        item.quantity > item.book.stock or not item.book.is_in_stock
        for item in items
    )

    return {
        "cart": cart,
        "items": items,
        "cart_count": cart_count,
        "total_amount": total_amount,
        "has_stock_issue": has_stock_issue,
    }


def get_checkout_context(user: Any) -> dict[str, Any]:
    """Return cart summary alongside the user's saved delivery addresses."""
    context = get_cart_context(user)
    saved_addresses = get_user_addresses(user)
    default_address = next((addr for addr in saved_addresses if addr.is_default), None)
    if default_address is None and saved_addresses:
        default_address = saved_addresses[0]
    return {
        **context,
        "saved_addresses": saved_addresses,
        "default_address": default_address,
    }


def get_user_orders(user: Any) -> QuerySet[Order]:
    """Return all orders belonging to a user with prefetched items and payments."""
    return (
        Order.objects.filter(user=user)
        .select_related("payment")
        .prefetch_related("items__book__author", "items__book__genre")
        .order_by("-order_date")
    )


def get_order_detail(user: Any, order_id: int) -> Order:
    """Fetch a single order owned by user or raise Http404."""
    queryset = (
        Order.objects.select_related("payment", "user")
        .prefetch_related("items__book__author", "items__book__genre")
    )
    return get_object_or_404(queryset, pk=order_id, user=user)


def get_order_timeline_steps(order: Order) -> list[dict[str, Any]]:
    """Build ordered lifecycle timeline metadata for an Order."""
    if order.status == Order.Status.CANCELLED:
        return [
            {"key": Order.Status.PLACED, "label": "Placed", "state": "completed"},
            {"key": Order.Status.CANCELLED, "label": "Cancelled", "state": "cancelled"},
        ]

    keys = [key for key, _ in LIFECYCLE_STEPS]
    active_index = keys.index(order.status) if order.status in keys else 0
    steps: list[dict[str, Any]] = []
    for idx, (key, label) in enumerate(LIFECYCLE_STEPS):
        if idx < active_index:
            state = "completed"
        elif idx == active_index:
            state = "current"
        else:
            state = "upcoming"
        steps.append({"key": key, "label": label, "state": state})
    return steps
