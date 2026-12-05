"""Thin HTTP and JSON AJAX controllers for shopping cart, checkout, orders, and invoice."""

from __future__ import annotations

import json
from typing import Any

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.catalogue.models import Book
from apps.core.http import get_validation_error_message, is_ajax_request
from apps.core.idempotency import consume_submission_token, is_submission_token_valid

from .forms import CheckoutForm
from .models import CartItem, Order
from .selectors import (
    get_cart_context,
    get_checkout_context,
    get_order_detail,
    get_order_timeline_steps,
    get_user_orders,
)
from .services import (
    add_to_cart,
    cancel_order,
    checkout_with_address,
    remove_cart_item,
    update_cart_item,
)


def _extract_quantity(request: HttpRequest, default: Any = 1) -> Any:
    """Extract requested quantity from JSON payload or POST form data."""
    if request.content_type and "application/json" in request.content_type:
        try:
            data = json.loads(request.body.decode("utf-8") or "{}")
            return data.get("quantity", default)
        except (ValueError, TypeError):
            return default
    return request.POST.get("quantity", default)


def _unauthenticated_cart_response() -> JsonResponse:
    """Return consistent 401 JSON response for anonymous cart mutations."""
    return JsonResponse(
        {"error": "Please log in to manage your shopping cart.", "login_url": reverse("accounts:login")},
        status=401,
    )


@login_required
def cart_view(request: HttpRequest) -> HttpResponse:
    """Render the user's shopping cart page."""
    context = get_cart_context(request.user)
    return render(request, "orders/cart.html", context)


@require_POST
def add_to_cart_view(request: HttpRequest, book_id: int) -> JsonResponse:
    """Add a book to the authenticated user's shopping cart via AJAX."""
    if not request.user.is_authenticated:
        return _unauthenticated_cart_response()
    try:
        payload = add_to_cart(request.user, book_id, quantity=_extract_quantity(request, default=1))
        return JsonResponse(payload)
    except Book.DoesNotExist:
        return JsonResponse({"error": "Book not found."}, status=404)
    except ValidationError as exc:
        return JsonResponse({"error": get_validation_error_message(exc)}, status=400)


@require_POST
def update_cart_item_view(request: HttpRequest, item_id: int) -> JsonResponse:
    """Update quantity of a cart line item via AJAX."""
    if not request.user.is_authenticated:
        return _unauthenticated_cart_response()
    try:
        payload = update_cart_item(request.user, item_id, _extract_quantity(request, default=1))
        return JsonResponse(payload)
    except CartItem.DoesNotExist:
        return JsonResponse({"error": "Cart item not found."}, status=404)
    except ValidationError as exc:
        return JsonResponse({"error": get_validation_error_message(exc)}, status=400)


@require_POST
def remove_cart_item_view(request: HttpRequest, item_id: int) -> JsonResponse:
    """Remove a cart line item via AJAX."""
    if not request.user.is_authenticated:
        return _unauthenticated_cart_response()
    try:
        return JsonResponse(remove_cart_item(request.user, item_id))
    except CartItem.DoesNotExist:
        return JsonResponse({"error": "Cart item not found."}, status=404)


def _checkout_initial(user: Any, saved_addresses: list[Any]) -> dict[str, Any]:
    """Build initial checkout form values from saved address book or user profile."""
    default_addr = next((a for a in saved_addresses if a.is_default), None)
    if default_addr is not None:
        choice = str(default_addr.pk)
    elif saved_addresses:
        choice = str(saved_addresses[0].pk)
    elif (user.address or "").strip():
        choice = "profile"
    else:
        choice = "new"
    return {
        "address_choice": choice,
        "recipient_name": user.display_name,
        "shipping_address": user.address,
        "payment_method": Order.PaymentMethod.UPI,
        "label": "Home",
    }


def _handle_checkout_post(request: HttpRequest, checkout_ctx: dict[str, Any], form: CheckoutForm) -> HttpResponse:
    """Validate and place order atomically, returning JSON for AJAX or PRG redirect."""
    ajax = is_ajax_request(request)
    if form.is_valid():
        try:
            order = checkout_with_address(request.user, form.cleaned_data)
            consume_submission_token(request)
            messages.success(request, f"Order #{order.pk} placed successfully.")
            detail_url = reverse("orders:order_detail", kwargs={"order_id": order.pk})
            return JsonResponse({"redirect_url": detail_url, "order_id": order.pk}) if ajax else redirect(detail_url)
        except ValidationError as exc:
            err_msg = get_validation_error_message(exc)
            if ajax:
                return JsonResponse({"error": err_msg, "refresh": True}, status=422)
            messages.error(request, err_msg)
    elif ajax:
        first_err = next((errs[0] for errs in form.errors.values() if errs), "Please check your delivery details.")
        return JsonResponse({"error": first_err, "field_errors": form.errors}, status=422)
    else:
        messages.error(request, "Please correct the highlighted delivery or payment fields.")
    return render(request, "orders/checkout.html", {**checkout_ctx, "form": form})


@login_required
def checkout_view(request: HttpRequest) -> HttpResponse:
    """Display checkout summary and place an atomic order with idempotency guard."""
    ajax = is_ajax_request(request)
    if request.method == "POST" and not is_submission_token_valid(request):
        if ajax:
            return JsonResponse({"redirect_url": reverse("orders:order_list"), "message": "This request was already processed."})
        messages.info(request, "This request was already processed.")
        return redirect("orders:order_list")
    checkout_ctx = get_checkout_context(request.user)
    if not checkout_ctx["items"]:
        if ajax:
            return JsonResponse({"error": "Your shopping cart is empty.", "redirect_url": reverse("orders:cart")}, status=400)
        messages.info(request, "Your shopping cart is empty. Add a book before checking out.")
        return redirect("orders:cart")
    form = CheckoutForm(request.POST or None, user=request.user, initial=_checkout_initial(request.user, checkout_ctx["saved_addresses"]))
    if request.method == "POST":
        return _handle_checkout_post(request, checkout_ctx, form)
    return render(request, "orders/checkout.html", {**checkout_ctx, "form": form})


@login_required
def order_history_view(request: HttpRequest) -> HttpResponse:
    """Render the authenticated customer's order history."""
    orders = get_user_orders(request.user)
    return render(request, "orders/order_list.html", {"orders": orders})


@login_required
def order_detail_view(request: HttpRequest, order_id: int) -> HttpResponse:
    """Render an order detail view with status timeline and cancel action."""
    order = get_order_detail(request.user, order_id)
    timeline_steps = get_order_timeline_steps(order)
    return render(request, "orders/order_detail.html", {"order": order, "timeline_steps": timeline_steps})


@login_required
@require_POST
def cancel_order_view(request: HttpRequest, order_id: int) -> HttpResponse:
    """Cancel a PLACED order and restore inventory with idempotency protection."""
    if not consume_submission_token(request):
        messages.info(request, "This request was already processed.")
        return redirect("orders:order_detail", order_id=order_id)
    try:
        cancel_order(request.user, order_id)
        messages.success(request, f"Order #{order_id} has been cancelled and stock restored.")
    except Order.DoesNotExist as exc:
        raise Http404("Order not found.") from exc
    except ValidationError as exc:
        messages.error(request, get_validation_error_message(exc))
    return redirect("orders:order_detail", order_id=order_id)


@login_required
def order_invoice_view(request: HttpRequest, order_id: int) -> HttpResponse:
    """Render a print-friendly archival receipt / invoice for an order."""
    order = get_order_detail(request.user, order_id)
    return render(request, "orders/invoice.html", {"order": order})
