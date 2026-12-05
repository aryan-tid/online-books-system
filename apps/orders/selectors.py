"""Read-only queries for pricing, promotions, shopping cart contents, and orders."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Iterable

from django.db.models import Count, F, Q, QuerySet
from django.shortcuts import get_object_or_404
from django.utils import timezone

from apps.accounts.selectors import get_user_addresses
from apps.reading.models import ReadingList

from .constants import FREE_DELIVERY_THRESHOLD, STANDARD_DELIVERY_FEE
from .models import Cart, Coupon, Offer, Order, PromoDiscountType, PromoTargetSegment

LIFECYCLE_STEPS = [
    (Order.Status.PLACED, "Placed"),
    (Order.Status.PROCESSING, "Processing"),
    (Order.Status.SHIPPED, "Shipped"),
    (Order.Status.DELIVERED, "Delivered"),
]


def _quantize_money(amount: Decimal) -> Decimal:
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _get_user_promo_eligibility_context(user: Any) -> dict[str, Any]:
    """Load user order/reading metrics once per request to avoid N+1 promo checks."""
    if not user or not getattr(user, "is_authenticated", False):
        return {
            "is_authenticated": False,
            "user_id": None,
            "non_cancelled_orders": 0,
            "completed_books": 0,
            "coupon_usage_map": {},
        }

    non_cancelled_orders = (
        Order.objects.filter(user=user)
        .exclude(status=Order.Status.CANCELLED)
        .count()
    )
    completed_books = ReadingList.objects.filter(
        user=user,
        status=ReadingList.Status.COMPLETED,
    ).count()
    coupon_usage_rows = (
        Order.objects.filter(user=user, coupon__isnull=False)
        .exclude(status=Order.Status.CANCELLED)
        .values("coupon_id")
        .annotate(cnt=Count("id"))
    )
    coupon_usage_map = {row["coupon_id"]: row["cnt"] for row in coupon_usage_rows}
    return {
        "is_authenticated": True,
        "user_id": user.pk,
        "non_cancelled_orders": non_cancelled_orders,
        "completed_books": completed_books,
        "coupon_usage_map": coupon_usage_map,
    }


def is_user_eligible_for_promo(
    promo: Coupon | Offer,
    user: Any,
    user_ctx: dict[str, Any] | None = None,
) -> bool:
    """Evaluate whether user satisfies a coupon or offer's target segment."""
    segment = promo.target_segment
    if segment == PromoTargetSegment.ALL_USERS:
        return True

    ctx = user_ctx if user_ctx is not None else _get_user_promo_eligibility_context(user)
    if not ctx["is_authenticated"]:
        return False

    if segment == PromoTargetSegment.SPECIFIC_USERS:
        prefetched = getattr(promo, "_prefetched_objects_cache", {})
        if "allowed_users" in prefetched:
            return any(u.pk == ctx["user_id"] for u in promo.allowed_users.all())
        return promo.allowed_users.filter(pk=ctx["user_id"]).exists()

    if segment == PromoTargetSegment.NEW_CUSTOMERS:
        return ctx["non_cancelled_orders"] == 0

    if segment == PromoTargetSegment.REPEAT_READERS:
        return ctx["non_cancelled_orders"] >= 2 or ctx["completed_books"] >= 2

    return False


def get_active_offers_for_user(
    user: Any = None,
    now: Any = None,
    user_ctx: dict[str, Any] | None = None,
) -> list[Offer]:
    """Return active offers within validity window that apply to the user."""
    current_time = now or timezone.now()
    ctx = user_ctx if user_ctx is not None else _get_user_promo_eligibility_context(user)
    offers = (
        Offer.objects.filter(
            is_active=True,
            valid_from__lte=current_time,
            valid_until__gt=current_time,
        )
        .select_related("genre", "book")
        .prefetch_related("allowed_users")
        .order_by("-created_at", "id")
    )
    return [offer for offer in offers if is_user_eligible_for_promo(offer, user, user_ctx=ctx)]


def get_eligible_coupons_for_user(
    user: Any = None,
    now: Any = None,
    user_ctx: dict[str, Any] | None = None,
) -> list[Coupon]:
    """Return discoverable PUBLIC and eligible TARGETED coupons (never UNLISTED)."""
    current_time = now or timezone.now()
    ctx = user_ctx if user_ctx is not None else _get_user_promo_eligibility_context(user)
    coupons = (
        Coupon.objects.filter(
            is_active=True,
            valid_from__lte=current_time,
            valid_until__gt=current_time,
            visibility__in=[Coupon.Visibility.PUBLIC, Coupon.Visibility.TARGETED],
        )
        .filter(Q(usage_limit__isnull=True) | Q(used_count__lt=F("usage_limit")))
        .prefetch_related("allowed_users")
        .order_by("-created_at", "code")
    )
    eligible: list[Coupon] = []
    for coupon in coupons:
        if not is_user_eligible_for_promo(coupon, user, user_ctx=ctx):
            continue
        if ctx["is_authenticated"]:
            used_by_user = ctx["coupon_usage_map"].get(coupon.pk, 0)
            if used_by_user >= coupon.per_user_limit:
                continue
        eligible.append(coupon)
    return eligible


def get_storefront_promo_strip(
    user: Any = None,
    genre: Any = None,
    limit: int = 4,
) -> list[dict[str, Any]]:
    """Build compact storefront promo items from eligible Offers and PUBLIC/TARGETED Coupons."""
    user_ctx = _get_user_promo_eligibility_context(user)
    offers = get_active_offers_for_user(user, user_ctx=user_ctx)
    coupons = get_eligible_coupons_for_user(user, user_ctx=user_ctx)
    items: list[dict[str, Any]] = []

    for offer in offers:
        if genre is not None:
            in_genre = (
                offer.scope == Offer.Scope.ALL_BOOKS
                or (offer.scope == Offer.Scope.GENRE and offer.genre_id == genre.pk)
                or (offer.scope == Offer.Scope.BOOK and offer.book and offer.book.genre_id == genre.pk)
            )
            if not in_genre:
                continue
        if offer.scope == Offer.Scope.ALL_BOOKS:
            scope_note = "Storewide Offer"
        elif offer.scope == Offer.Scope.GENRE and offer.genre:
            scope_note = f"{offer.genre.name} Shelf"
        elif offer.scope == Offer.Scope.BOOK and offer.book:
            scope_note = offer.book.title
        else:
            scope_note = "Limited Offer"
        items.append(
            {
                "kind": "offer",
                "badge": offer.badge_text,
                "title": offer.title,
                "subtitle": scope_note,
                "code": None,
                "is_targeted": offer.target_segment != PromoTargetSegment.ALL_USERS,
            }
        )

    for coupon in coupons:
        discount_badge = (
            f"{coupon.discount_value.normalize()}% OFF"
            if coupon.discount_type == PromoDiscountType.PERCENTAGE
            else f"₹{coupon.discount_value.normalize()} OFF"
        )
        subtitle = (
            f"Min. ₹{coupon.min_order_amount}"
            if coupon.min_order_amount > Decimal("0.00")
            else "No minimum spend"
        )
        items.append(
            {
                "kind": "coupon",
                "badge": discount_badge,
                "title": coupon.description,
                "subtitle": subtitle,
                "code": coupon.code,
                "is_targeted": coupon.visibility == Coupon.Visibility.TARGETED,
            }
        )

    return items[:limit]


def _apply_offer_to_price(selling_price: Decimal, offer: Offer) -> Decimal:
    if offer.discount_type == PromoDiscountType.PERCENTAGE:
        discounted = selling_price * (Decimal("100.00") - offer.discount_value) / Decimal("100.00")
    else:
        discounted = selling_price - offer.discount_value
    return max(Decimal("0.00"), _quantize_money(discounted))


def get_book_effective_pricing(
    book: Any,
    user: Any = None,
    active_offers: list[Offer] | None = None,
    user_ctx: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute effective storefront pricing considering MRP and active eligible Offers."""
    offers = (
        active_offers
        if active_offers is not None
        else get_active_offers_for_user(user, user_ctx=user_ctx)
    )
    selling_price: Decimal = book.price
    mrp: Decimal | None = book.mrp

    best_price = selling_price
    best_offer: Offer | None = None
    for offer in offers:
        matches_scope = (
            offer.scope == Offer.Scope.ALL_BOOKS
            or (offer.scope == Offer.Scope.GENRE and offer.genre_id == book.genre_id)
            or (offer.scope == Offer.Scope.BOOK and offer.book_id == book.pk)
        )
        if not matches_scope:
            continue
        candidate_price = _apply_offer_to_price(selling_price, offer)
        if candidate_price < best_price:
            best_price = candidate_price
            best_offer = offer

    strike_price: Decimal | None = None
    if mrp is not None and mrp > best_price:
        strike_price = mrp
    elif selling_price > best_price:
        strike_price = selling_price

    has_discount = strike_price is not None and strike_price > best_price
    has_offer_discount = best_price < selling_price
    if has_discount and strike_price and strike_price > Decimal("0.00"):
        pct = ((strike_price - best_price) / strike_price) * Decimal("100")
        total_savings_pct = int(pct.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    else:
        total_savings_pct = 0

    return {
        "mrp": mrp,
        "selling_price": selling_price,
        "effective_price": best_price,
        "strike_price": strike_price,
        "total_savings_pct": total_savings_pct,
        "offer_badge": best_offer.badge_text if best_offer else None,
        "applied_offer": best_offer,
        "has_discount": has_discount,
        "has_offer_discount": has_offer_discount,
    }


def attach_pricing_to_books(
    books: Iterable[Any],
    user: Any = None,
    active_offers: list[Offer] | None = None,
    user_ctx: dict[str, Any] | None = None,
) -> list[Any]:
    """Attach computed `.pricing` metadata to an iterable of books without N+1 queries."""
    book_list = list(books)
    if not book_list:
        return book_list
    ctx = user_ctx if user_ctx is not None else _get_user_promo_eligibility_context(user)
    offers = (
        active_offers
        if active_offers is not None
        else get_active_offers_for_user(user, user_ctx=ctx)
    )
    for book in book_list:
        book.pricing = get_book_effective_pricing(
            book,
            user=user,
            active_offers=offers,
            user_ctx=ctx,
        )
    return book_list


def compute_coupon_discount(coupon: Coupon, subtotal_amount: Decimal) -> Decimal:
    """Calculate clamped coupon discount amount for a merchandise subtotal."""
    if subtotal_amount <= Decimal("0.00"):
        return Decimal("0.00")
    if coupon.discount_type == PromoDiscountType.PERCENTAGE:
        discount = _quantize_money(subtotal_amount * coupon.discount_value / Decimal("100.00"))
    else:
        discount = _quantize_money(coupon.discount_value)
    if coupon.max_discount_amount is not None:
        discount = min(discount, coupon.max_discount_amount)
    return min(max(discount, Decimal("0.00")), subtotal_amount)


def evaluate_coupon_for_subtotal(
    user: Any,
    coupon: Coupon,
    subtotal_amount: Decimal,
    user_ctx: dict[str, Any] | None = None,
    now: Any = None,
) -> tuple[Decimal, str | None]:
    """Validate coupon rules against user and cart subtotal; return (discount, error)."""
    current_time = now or timezone.now()
    if not coupon.is_active:
        return Decimal("0.00"), "This promo code is no longer active."
    if coupon.valid_from > current_time or coupon.valid_until <= current_time:
        return Decimal("0.00"), "This promo code has expired or is not yet active."
    if coupon.usage_limit is not None and coupon.used_count >= coupon.usage_limit:
        return Decimal("0.00"), "This promo code has reached its redemption limit."

    ctx = user_ctx if user_ctx is not None else _get_user_promo_eligibility_context(user)
    if not is_user_eligible_for_promo(coupon, user, user_ctx=ctx):
        return Decimal("0.00"), "This promo code is not eligible for your account."
    if ctx["is_authenticated"] and ctx["coupon_usage_map"].get(coupon.pk, 0) >= coupon.per_user_limit:
        return Decimal("0.00"), "You have already used this promo code the maximum number of times."
    if subtotal_amount < coupon.min_order_amount:
        return Decimal("0.00"), f"Add at least ₹{coupon.min_order_amount} in items to use {coupon.code}."

    discount = compute_coupon_discount(coupon, subtotal_amount)
    if discount <= Decimal("0.00"):
        return Decimal("0.00"), "This promo code does not apply to your current cart."
    return discount, None


def calculate_delivery_fee(net_merchandise_total: Decimal) -> Decimal:
    """Return ₹49 delivery fee when 0 < net merchandise total < ₹499, else ₹0."""
    if net_merchandise_total <= Decimal("0.00") or net_merchandise_total >= FREE_DELIVERY_THRESHOLD:
        return Decimal("0.00")
    return STANDARD_DELIVERY_FEE


def calculate_cart_summary(
    user: Any,
    coupon_code: str | None = None,
) -> dict[str, Any]:
    """Compute SSOT cart line pricing, coupon discount, delivery fee, and payable total."""
    base_empty: dict[str, Any] = {
        "cart": None,
        "items": [],
        "cart_count": 0,
        "subtotal_amount": Decimal("0.00"),
        "discount_amount": Decimal("0.00"),
        "net_merchandise_total": Decimal("0.00"),
        "delivery_fee": Decimal("0.00"),
        "free_delivery_remaining": FREE_DELIVERY_THRESHOLD,
        "free_delivery_pct": 0,
        "free_delivery_unlocked": False,
        "free_delivery_threshold": FREE_DELIVERY_THRESHOLD,
        "standard_delivery_fee": STANDARD_DELIVERY_FEE,
        "total_amount": Decimal("0.00"),
        "applied_coupon": None,
        "applied_coupon_code": "",
        "coupon_error": None,
        "eligible_coupons": [],
        "has_stock_issue": False,
    }
    if not user or not getattr(user, "is_authenticated", False):
        return base_empty

    user_ctx = _get_user_promo_eligibility_context(user)
    eligible_coupons = get_eligible_coupons_for_user(user, user_ctx=user_ctx)
    cart = Cart.objects.filter(user=user).first()
    if cart is None:
        base_empty["eligible_coupons"] = eligible_coupons
        return base_empty

    items = list(cart.items.select_related("book__author", "book__genre").order_by("id"))
    if not items:
        base_empty["cart"] = cart
        base_empty["eligible_coupons"] = eligible_coupons
        return base_empty

    active_offers = get_active_offers_for_user(user, user_ctx=user_ctx)
    subtotal_amount = Decimal("0.00")
    cart_count = 0
    has_stock_issue = False
    for item in items:
        pricing = get_book_effective_pricing(
            item.book,
            user=user,
            active_offers=active_offers,
            user_ctx=user_ctx,
        )
        unit_price = pricing["effective_price"]
        line_total = _quantize_money(unit_price * item.quantity)
        item.pricing = pricing
        item.effective_unit_price = unit_price
        item.effective_sub_total = line_total
        subtotal_amount += line_total
        cart_count += item.quantity
        if item.quantity > item.book.stock or not item.book.is_in_stock:
            has_stock_issue = True

    applied_coupon: Coupon | None = None
    applied_coupon_code = ""
    discount_amount = Decimal("0.00")
    coupon_error: str | None = None
    normalized_code = str(coupon_code or "").strip().upper()
    if normalized_code:
        candidate = Coupon.objects.filter(code=normalized_code).prefetch_related("allowed_users").first()
        if candidate is None:
            coupon_error = "Promo code not found. Please check the spelling and try again."
        else:
            discount_amount, coupon_error = evaluate_coupon_for_subtotal(
                user,
                candidate,
                subtotal_amount,
                user_ctx=user_ctx,
            )
            if coupon_error is None:
                applied_coupon = candidate
                applied_coupon_code = candidate.code

    net_merchandise_total = max(Decimal("0.00"), subtotal_amount - discount_amount)
    delivery_fee = calculate_delivery_fee(net_merchandise_total)
    free_delivery_unlocked = net_merchandise_total >= FREE_DELIVERY_THRESHOLD
    free_delivery_remaining = max(Decimal("0.00"), FREE_DELIVERY_THRESHOLD - net_merchandise_total)
    free_delivery_pct = (
        100
        if free_delivery_unlocked
        else min(100, int((net_merchandise_total / FREE_DELIVERY_THRESHOLD) * Decimal("100")))
    )
    total_amount = _quantize_money(net_merchandise_total + delivery_fee)
    for coupon in eligible_coupons:
        coupon.min_order_shortfall = max(Decimal("0.00"), coupon.min_order_amount - subtotal_amount)

    return {
        "cart": cart,
        "items": items,
        "cart_count": cart_count,
        "subtotal_amount": subtotal_amount,
        "discount_amount": discount_amount,
        "net_merchandise_total": net_merchandise_total,
        "delivery_fee": delivery_fee,
        "free_delivery_remaining": free_delivery_remaining,
        "free_delivery_pct": free_delivery_pct,
        "free_delivery_unlocked": free_delivery_unlocked,
        "free_delivery_threshold": FREE_DELIVERY_THRESHOLD,
        "standard_delivery_fee": STANDARD_DELIVERY_FEE,
        "total_amount": total_amount,
        "applied_coupon": applied_coupon,
        "applied_coupon_code": applied_coupon_code,
        "coupon_error": coupon_error,
        "eligible_coupons": eligible_coupons,
        "has_stock_issue": has_stock_issue,
    }


def get_cart_context(user: Any, coupon_code: str | None = None) -> dict[str, Any]:
    """Return the user's cart items, promo totals, delivery fee, and stock summary."""
    return calculate_cart_summary(user, coupon_code=coupon_code)


def get_checkout_context(user: Any, coupon_code: str | None = None) -> dict[str, Any]:
    """Return cart summary alongside the user's saved delivery addresses."""
    context = calculate_cart_summary(user, coupon_code=coupon_code)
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
        .select_related("payment", "coupon")
        .prefetch_related("items__book__author", "items__book__genre")
        .order_by("-order_date")
    )


def get_order_detail(user: Any, order_id: int) -> Order:
    """Fetch a single order owned by user or raise Http404."""
    queryset = (
        Order.objects.select_related("payment", "user", "coupon")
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
