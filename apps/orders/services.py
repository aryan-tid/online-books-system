"""State-changing business logic for shopping cart, atomic checkout, payments, and order cancellation."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.accounts.services import save_user_address
from apps.catalogue.models import Book
from apps.reading.models import ReadingList

from .models import Cart, CartItem, Coupon, Order, OrderItem, Payment
from .selectors import (
    _get_user_promo_eligibility_context,
    calculate_cart_summary,
    calculate_delivery_fee,
    evaluate_coupon_for_subtotal,
    get_active_offers_for_user,
    get_book_effective_pricing,
)

User = get_user_model()


class InsufficientStockError(ValidationError):
    """Raised when requested cart or checkout quantity exceeds available book stock."""


class EmptyCartError(ValidationError):
    """Raised when checkout is attempted with an empty shopping cart."""


class OrderCancellationError(ValidationError):
    """Raised when an order cannot be cancelled in its current lifecycle state."""


def _parse_quantity(quantity: Any, *, allow_zero_or_negative: bool = False) -> int:
    """Parse quantity into an integer, validating positive bounds when required."""
    try:
        parsed = int(quantity)
    except (TypeError, ValueError) as exc:
        raise ValidationError("Quantity must be a whole number.") from exc

    if not allow_zero_or_negative and parsed < 1:
        raise ValidationError("Quantity must be at least 1.")
    if parsed > 100000:
        raise ValidationError("Quantity cannot exceed 100,000.")
    return parsed


def _insufficient_stock_message(book: Book) -> str:
    """Build a clear, user-facing stock limit message for a book."""
    if book.stock <= 0:
        return f'"{book.title}" is currently out of stock.'
    unit = "copy" if book.stock == 1 else "copies"
    return f'Only {book.stock} {unit} of "{book.title}" available.'


def _build_cart_mutation_payload(
    user: User,
    *,
    coupon_code: str | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """Build normalized AJAX cart payload reflecting active offers, coupons, and delivery fee."""
    summary = calculate_cart_summary(user, coupon_code=coupon_code)
    return {
        "cart_count": summary["cart_count"],
        "subtotal_amount": summary["subtotal_amount"],
        "discount_amount": summary["discount_amount"],
        "net_merchandise_total": summary["net_merchandise_total"],
        "delivery_fee": summary["delivery_fee"],
        "free_delivery_remaining": summary["free_delivery_remaining"],
        "free_delivery_pct": summary["free_delivery_pct"],
        "free_delivery_unlocked": summary["free_delivery_unlocked"],
        "applied_coupon_code": summary["applied_coupon_code"],
        "coupon_error": summary["coupon_error"],
        "total_amount": summary["total_amount"],
        **extra,
    }


def validate_and_apply_coupon(user: User, code: str) -> dict[str, Any]:
    """Validate promo code eligibility against user and current cart, returning summary."""
    normalized = str(code or "").strip().upper()
    if not normalized:
        raise ValidationError("Please enter a promo code.")
    summary = calculate_cart_summary(user, coupon_code=normalized)
    if summary["cart_count"] <= 0:
        raise ValidationError("Add at least one book to your cart before applying a promo code.")
    if summary["coupon_error"]:
        raise ValidationError(summary["coupon_error"])
    return {"coupon": summary["applied_coupon"], "summary": summary}


def _get_or_create_locked_cart(user: User) -> Cart:
    """Lock the user's Cart row, creating it safely under User lock if absent."""
    cart = Cart.objects.select_for_update().filter(user=user).first()
    if cart is not None:
        return cart
    User.objects.select_for_update().get(pk=user.pk)
    cart = Cart.objects.select_for_update().filter(user=user).first()
    if cart is not None:
        return cart
    return Cart.objects.create(user=user)


@transaction.atomic
def add_to_cart(
    user: User,
    book_id: int,
    quantity: int = 1,
    coupon_code: str | None = None,
) -> dict[str, Any]:
    """Add copies of a book to the user's cart with canonical Cart -> CartItem -> Book locking."""
    parsed_qty = _parse_quantity(quantity, allow_zero_or_negative=False)
    cart = _get_or_create_locked_cart(user)
    existing = CartItem.objects.select_for_update().filter(cart=cart, book_id=book_id).first()
    book = Book.objects.select_for_update().get(pk=book_id)

    new_qty = (existing.quantity if existing is not None else 0) + parsed_qty
    if book.stock < new_qty:
        raise InsufficientStockError(_insufficient_stock_message(book))

    if existing is not None:
        existing.quantity = new_qty
        existing.save(update_fields=["quantity"])
        cart_item = existing
    else:
        cart_item = CartItem.objects.create(cart=cart, book=book, quantity=new_qty)

    return _build_cart_mutation_payload(
        user,
        coupon_code=coupon_code,
        item_id=cart_item.pk,
        item_qty=new_qty,
        book_id=book.pk,
        book_title=book.title,
    )


@transaction.atomic
def update_cart_item(
    user: User,
    item_id: int,
    quantity: int,
    coupon_code: str | None = None,
) -> dict[str, Any]:
    """Update a cart item's quantity (or delete when <= 0) with canonical lock order."""
    parsed_qty = _parse_quantity(quantity, allow_zero_or_negative=True)
    cart = Cart.objects.select_for_update().filter(user=user).first()
    if cart is None:
        raise CartItem.DoesNotExist("Cart item not found.")
    item = CartItem.objects.select_for_update().get(pk=item_id, cart=cart)

    if parsed_qty <= 0:
        item.delete()
        return _build_cart_mutation_payload(
            user,
            coupon_code=coupon_code,
            item_id=item_id,
            item_qty=0,
            sub_total=Decimal("0.00"),
            removed=True,
        )

    book = Book.objects.select_for_update().get(pk=item.book_id)
    if book.stock < parsed_qty:
        raise InsufficientStockError(_insufficient_stock_message(book))

    item.quantity = parsed_qty
    item.save(update_fields=["quantity"])
    unit_price = get_book_effective_pricing(book, user=user)["effective_price"]
    sub_total = (unit_price * parsed_qty).quantize(Decimal("0.01"))
    return _build_cart_mutation_payload(
        user,
        coupon_code=coupon_code,
        item_id=item.pk,
        item_qty=parsed_qty,
        sub_total=sub_total,
        removed=False,
    )


@transaction.atomic
def remove_cart_item(
    user: User,
    item_id: int,
    coupon_code: str | None = None,
) -> dict[str, Any]:
    """Remove an item from the user's cart with canonical Cart -> CartItem lock order."""
    cart = Cart.objects.select_for_update().filter(user=user).first()
    if cart is None:
        raise CartItem.DoesNotExist("Cart item not found.")
    item = CartItem.objects.select_for_update().get(pk=item_id, cart=cart)
    item.delete()
    return _build_cart_mutation_payload(
        user,
        coupon_code=coupon_code,
        item_id=item_id,
        removed=True,
    )


@transaction.atomic
def place_order(
    user: User,
    shipping_address: str,
    payment_method: str,
    expected_total: Decimal | None = None,
    coupon_code: str | None = None,
) -> Order:
    """Atomically convert the user's cart into an Order, OrderItems, and Payment."""
    cleaned_address = (shipping_address or "").strip()
    if not cleaned_address:
        raise ValidationError("Please provide a shipping address for delivery.")

    normalized_method = (payment_method or "").strip().upper()
    if normalized_method not in Order.PaymentMethod.values:
        raise ValidationError("Please select a valid payment method.")

    cart = Cart.objects.select_for_update().filter(user=user).first()
    if cart is None:
        raise EmptyCartError("Your shopping cart is empty.")

    cart_items = list(
        CartItem.objects.select_for_update().filter(cart=cart).order_by("book_id")
    )
    if not cart_items:
        raise EmptyCartError("Your shopping cart is empty.")

    book_ids = [item.book_id for item in cart_items]
    locked_books = {
        book.pk: book
        for book in Book.objects.select_for_update().filter(pk__in=book_ids).order_by("pk")
    }

    normalized_coupon = str(coupon_code or "").strip().upper()
    locked_coupon: Coupon | None = None
    if normalized_coupon:
        locked_coupon = (
            Coupon.objects.select_for_update()
            .filter(code=normalized_coupon)
            .prefetch_related("allowed_users")
            .first()
        )
        if locked_coupon is None:
            raise ValidationError("Promo code not found. Please remove or re-apply it.")

    user_ctx = _get_user_promo_eligibility_context(user)
    active_offers = get_active_offers_for_user(user, user_ctx=user_ctx)
    subtotal_amount = Decimal("0.00")
    line_prices: dict[int, Decimal] = {}
    for item in cart_items:
        book = locked_books[item.book_id]
        if book.stock < item.quantity:
            raise InsufficientStockError(_insufficient_stock_message(book))
        unit_price = get_book_effective_pricing(
            book,
            user=user,
            active_offers=active_offers,
            user_ctx=user_ctx,
        )["effective_price"]
        line_prices[item.book_id] = unit_price
        subtotal_amount += (unit_price * item.quantity).quantize(Decimal("0.01"))

    discount_amount = Decimal("0.00")
    if locked_coupon is not None:
        discount_amount, coupon_error = evaluate_coupon_for_subtotal(
            user,
            locked_coupon,
            subtotal_amount,
            user_ctx=user_ctx,
        )
        if coupon_error:
            raise ValidationError(coupon_error)

    net_merchandise_total = max(Decimal("0.00"), subtotal_amount - discount_amount)
    delivery_fee = calculate_delivery_fee(net_merchandise_total)
    total_amount = (net_merchandise_total + delivery_fee).quantize(Decimal("0.01"))

    if expected_total is not None and total_amount != expected_total:
        raise ValidationError(
            "Cart items or prices changed since you opened checkout. "
            "Please review your updated order summary."
        )

    order = Order.objects.create(
        user=user,
        subtotal_amount=subtotal_amount,
        discount_amount=discount_amount,
        delivery_fee=delivery_fee,
        total_amount=total_amount,
        coupon=locked_coupon,
        status=Order.Status.PLACED,
        payment_method=normalized_method,
        shipping_address=cleaned_address,
    )

    if locked_coupon is not None:
        locked_coupon.used_count += 1
        locked_coupon.save(update_fields=["used_count"])

    for item in cart_items:
        book = locked_books[item.book_id]
        unit_price = line_prices[item.book_id]
        line_total = (unit_price * item.quantity).quantize(Decimal("0.01"))
        OrderItem.objects.create(
            order=order,
            book=book,
            quantity=item.quantity,
            unit_price=unit_price,
            sub_total=line_total,
        )
        book.stock -= item.quantity
        book.save(update_fields=["stock"])

    if normalized_method in {Order.PaymentMethod.UPI, Order.PaymentMethod.CARD}:
        payment_status = Payment.Status.COMPLETED
        transaction_id = f"TXN-{uuid.uuid4().hex[:12].upper()}"
        paid_at = timezone.now()
    else:
        payment_status = Payment.Status.PENDING
        transaction_id = ""
        paid_at = None

    Payment.objects.create(
        order=order,
        transaction_id=transaction_id,
        amount=total_amount,
        status=payment_status,
        paid_at=paid_at,
    )

    cart.items.all().delete()

    existing_shelf_ids = set(
        ReadingList.objects.filter(user=user, book_id__in=book_ids).values_list("book_id", flat=True)
    )
    new_entries = [
        ReadingList(
            user=user,
            book_id=book_id,
            status=ReadingList.Status.WANT_TO_READ,
        )
        for book_id in book_ids
        if book_id not in existing_shelf_ids
    ]
    if new_entries:
        ReadingList.objects.bulk_create(new_entries, ignore_conflicts=True)

    _emit_order_placed_notifications(user, order, list(locked_books.values()))
    return order


def _emit_order_placed_notifications(user: User, order: Order, updated_books: list[Book]) -> None:
    """Emit customer, admin, and low/out-of-stock notifications after order placement."""
    from apps.dashboard.services import notify_admins, notify_book_stock_alert, notify_user

    order_link = reverse("orders:order_detail", kwargs={"order_id": order.pk})
    notify_user(
        user,
        title=f"Order #{order.pk} placed",
        message=f"Your order totaling ₹{order.total_amount} has been placed and is queued for processing.",
        link=order_link,
        category="ORDER",
    )
    notify_admins(
        title=f"New order #{order.pk} received",
        message=f"{user.display_name} placed order #{order.pk} for ₹{order.total_amount}.",
        link=reverse("dashboard:manage_orders"),
        category="ORDER",
    )
    for book in updated_books:
        notify_book_stock_alert(book)


@transaction.atomic
def restore_order_stock_and_cancel(order: Order) -> Order:
    """Restore inventory and mark payment cancelled/refunded for an unshipped order."""
    order_items = list(order.items.order_by("book_id"))
    book_ids = [item.book_id for item in order_items]
    locked_books = {
        book.pk: book
        for book in Book.objects.select_for_update().filter(pk__in=book_ids).order_by("pk")
    }

    for item in order_items:
        book = locked_books[item.book_id]
        book.stock += item.quantity
        book.save(update_fields=["stock"])

    order.status = Order.Status.CANCELLED
    order.save(update_fields=["status"])

    if order.coupon_id:
        locked_coupon = Coupon.objects.select_for_update().filter(pk=order.coupon_id).first()
        if locked_coupon is not None and locked_coupon.used_count > 0:
            locked_coupon.used_count -= 1
            locked_coupon.save(update_fields=["used_count"])

    payment = Payment.objects.filter(order=order).first()
    if payment is not None:
        was_paid = payment.status == Payment.Status.COMPLETED
        payment.status = Payment.Status.FAILED
        if was_paid and payment.transaction_id and "REFUNDED" not in payment.transaction_id.upper():
            payment.transaction_id = f"{payment.transaction_id} (Refunded)"[:100]
        elif not payment.transaction_id:
            payment.transaction_id = "CANCELLED"
        payment.save(update_fields=["status", "transaction_id"])
        order.payment = payment

    return order


@transaction.atomic
def checkout_with_address(user: User, cleaned_data: dict[str, Any]) -> Order:
    """Persist optional new UserAddress and atomically place the checkout order."""
    if cleaned_data.get("save_address") and cleaned_data.get("new_address_data"):
        save_user_address(user, cleaned_data["new_address_data"])

    return place_order(
        user,
        cleaned_data["shipping_address"],
        cleaned_data["payment_method"],
        expected_total=cleaned_data.get("expected_total"),
        coupon_code=cleaned_data.get("coupon_code"),
    )


@transaction.atomic
def cancel_order(user: User, order_id: int) -> Order:
    """Cancel a PLACED order belonging to user, restoring stock and updating payment."""
    order = Order.objects.select_for_update().get(pk=order_id, user=user)
    if order.status != Order.Status.PLACED:
        raise OrderCancellationError("Only orders currently in Placed status can be cancelled.")

    return restore_order_stock_and_cancel(order)
