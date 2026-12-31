"""Thin HTTP and JSON AJAX controllers for shopping cart, checkout, orders, and invoice."""

from __future__ import annotations

from typing import Any

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.catalogue.models import Book
from apps.core.http import get_validation_error_message, is_ajax_request, mutation_value, render_partial_response
from apps.core.idempotency import single_submission
from apps.core.ratelimit import rate_limit

from .forms import CheckoutForm
from .models import CartItem, Order
from .selectors import (
    get_cart_context,
    get_checkout_context,
    get_order_detail,
    get_order_history_context,
    get_order_timeline_steps,
)
from .services import (
    add_to_cart,
    cancel_order,
    checkout_with_address,
    remove_cart_item,
    update_cart_item,
    validate_and_apply_coupon,
)

SESSION_COUPON_KEY = "applied_coupon_code"


def _unauthenticated_cart_response() -> JsonResponse:
    """Return consistent 401 JSON response for anonymous cart mutations."""
    return JsonResponse(
        {"error": "Please log in to manage your shopping cart.", "login_url": reverse("accounts:login")},
        status=401,
    )


def _coupon_return(request: HttpRequest) -> str:
    checkout = reverse("orders:checkout")
    return checkout if request.POST.get("next") == checkout else reverse("orders:cart")


def _session_coupon(request: HttpRequest) -> str:
    return str(request.session.get(SESSION_COUPON_KEY, "")).strip().upper()


def _clear_invalid_session_coupon(request: HttpRequest, context: dict[str, Any]) -> None:
    if context.get("coupon_error") and request.session.get(SESSION_COUPON_KEY):
        request.session.pop(SESSION_COUPON_KEY, None)


@login_required
def cart_view(request: HttpRequest) -> HttpResponse:
    """Render the user's shopping cart page."""
    context = get_cart_context(request.user, coupon_code=_session_coupon(request))
    _clear_invalid_session_coupon(request, context)
    if is_ajax_request(request):
        return render_partial_response(request, "orders/_cart_contents.html", context)
    return render(request, "orders/cart.html", context)


@require_POST
def add_to_cart_view(request: HttpRequest, book_id: int) -> JsonResponse:
    """Add a book to the authenticated user's shopping cart via AJAX."""
    if not request.user.is_authenticated:
        return _unauthenticated_cart_response()
    try:
        payload = add_to_cart(
            request.user,
            book_id,
            quantity=mutation_value(request, "quantity"),
            coupon_code=_session_coupon(request),
        )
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
        payload = update_cart_item(
            request.user,
            item_id,
            mutation_value(request, "quantity"),
            coupon_code=_session_coupon(request),
        )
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
        return JsonResponse(remove_cart_item(request.user, item_id, coupon_code=_session_coupon(request)))
    except CartItem.DoesNotExist:
        return JsonResponse({"error": "Cart item not found."}, status=404)


@login_required
@require_POST
@rate_limit("apply_coupon", limit=12, window_seconds=60)
def apply_coupon_view(request: HttpRequest) -> HttpResponse:
    """Validate and apply a promo code to the active cart/checkout session."""
    ajax = is_ajax_request(request)
    next_url = _coupon_return(request)
    try:
        result = validate_and_apply_coupon(request.user, mutation_value(request, "code", form_name="coupon_code"))
        request.session[SESSION_COUPON_KEY] = result["coupon"].code
        msg = f'Promo code "{result["coupon"].code}" applied (saved ₹{result["summary"]["discount_amount"]}).'
        if ajax:
            return JsonResponse({"ok": True, "message": msg, "code": result["coupon"].code})
        messages.success(request, msg)
    except ValidationError as exc:
        err_msg = get_validation_error_message(exc)
        if ajax:
            return JsonResponse({"error": err_msg}, status=422)
        messages.error(request, err_msg)
    return redirect(next_url)


@login_required
@require_POST
@rate_limit("remove_coupon", limit=20, window_seconds=60)
def remove_coupon_view(request: HttpRequest) -> HttpResponse:
    """Remove any applied promo code from the session."""
    request.session.pop(SESSION_COUPON_KEY, None)
    if is_ajax_request(request):
        return JsonResponse({"ok": True, "message": "Promo code removed."})
    messages.info(request, "Promo code removed.")
    next_url = _coupon_return(request)
    return redirect(next_url)


def _checkout_initial(user: Any, context: dict[str, Any]) -> dict[str, Any]:
    """Use the same default as the checkout summary."""
    address = context["default_address"]
    return {
        "address_choice": str(address.pk) if address else "new",
        "recipient_name": user.display_name,
        "payment_method": Order.PaymentMethod.UPI,
        "label": "Home",
        "coupon_code": context["applied_coupon_code"],
    }


def _handle_checkout_post(request: HttpRequest, checkout_ctx: dict[str, Any], form: CheckoutForm) -> HttpResponse:
    ajax = is_ajax_request(request)
    if form.is_valid():
        try:
            if form.cleaned_data["coupon_code"] != checkout_ctx["applied_coupon_code"]:
                raise ValidationError(checkout_ctx["coupon_error"] or "Your promotion changed. Review the updated summary.")
            order = checkout_with_address(request.user, form.cleaned_data)
            request.session.pop(SESSION_COUPON_KEY, None)
            messages.success(request, f"Order #{order.pk} placed successfully.")
            detail_url = reverse("orders:order_detail", kwargs={"order_id": order.pk})
            response = JsonResponse({"redirect_url": detail_url, "order_id": order.pk}) if ajax else redirect(detail_url)
            response.submission_result = detail_url
            return response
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
@rate_limit("checkout", limit=12, window_seconds=60)
@single_submission
def checkout_view(request: HttpRequest) -> HttpResponse:
    """Display checkout summary and place an atomic order with idempotency guard."""
    ajax = is_ajax_request(request)
    coupon_code = _session_coupon(request)
    checkout_ctx = get_checkout_context(request.user, coupon_code=coupon_code)
    _clear_invalid_session_coupon(request, checkout_ctx)
    if ajax and request.method == "GET" and checkout_ctx["items"]:
        return render_partial_response(request, "orders/_checkout_summary.html", checkout_ctx)
    if not checkout_ctx["items"]:
        if ajax:
            return JsonResponse({"error": "Your shopping cart is empty.", "redirect_url": reverse("orders:cart")}, status=400)
        messages.info(request, "Your shopping cart is empty. Add a book before checking out.")
        return redirect("orders:cart")
    form = CheckoutForm(
        request.POST or None,
        user=request.user,
        initial=_checkout_initial(request.user, checkout_ctx),
    )
    if request.method == "POST":
        return _handle_checkout_post(request, checkout_ctx, form)
    return render(request, "orders/checkout.html", {**checkout_ctx, "form": form})


@login_required
def order_history_view(request: HttpRequest) -> HttpResponse:
    """Render the authenticated customer's paginated order history."""
    context = get_order_history_context(request.user, page_number=request.GET.get("page", 1))
    return render(request, "orders/order_list.html", context)


@login_required
def order_detail_view(request: HttpRequest, order_id: int) -> HttpResponse:
    """Render an order detail view with status timeline and cancel action."""
    order = get_order_detail(request.user, order_id)
    timeline_steps = get_order_timeline_steps(order)
    return render(request, "orders/order_detail.html", {"order": order, "timeline_steps": timeline_steps})


@login_required
@require_POST
@rate_limit("cancel_order", limit=10, window_seconds=60)
@single_submission
def cancel_order_view(request: HttpRequest, order_id: int) -> HttpResponse:
    """Cancel a PLACED order and restore inventory with idempotency protection."""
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
