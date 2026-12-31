"""Database models for shopping cart, orders, order items, and payments (DFD D7-D10)."""

from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Round

from apps.core.validators import MAX_LINE_QUANTITY


class PromoDiscountType(models.TextChoices):
    """Shared discount calculation modes for Coupons and Offers."""

    PERCENTAGE = "PERCENTAGE", "Percentage (%)"
    FIXED = "FIXED", "Fixed Amount (₹)"


class PromoTargetSegment(models.TextChoices):
    """Shared user eligibility segments for Coupons and Offers."""

    ALL_USERS = "ALL_USERS", "All Users"
    SPECIFIC_USERS = "SPECIFIC_USERS", "Specific Users"
    NEW_CUSTOMERS = "NEW_CUSTOMERS", "New Customers"
    REPEAT_READERS = "REPEAT_READERS", "Repeat Readers"


class Coupon(models.Model):
    """Promotional discount code supporting public, unlisted, and user-targeted rules."""

    class Visibility(models.TextChoices):
        PUBLIC = "PUBLIC", "Public"
        UNLISTED = "UNLISTED", "Unlisted (Secret Code)"
        TARGETED = "TARGETED", "Targeted"

    code = models.CharField(max_length=32, unique=True)
    description = models.CharField(max_length=160)
    visibility = models.CharField(
        max_length=16,
        choices=Visibility.choices,
        default=Visibility.PUBLIC,
    )
    target_segment = models.CharField(
        max_length=24,
        choices=PromoTargetSegment.choices,
        default=PromoTargetSegment.ALL_USERS,
    )
    allowed_users = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="targeted_coupons",
    )
    discount_type = models.CharField(
        max_length=16,
        choices=PromoDiscountType.choices,
        default=PromoDiscountType.PERCENTAGE,
    )
    discount_value = models.DecimalField(max_digits=10, decimal_places=2)
    min_order_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
    )
    max_discount_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
    )
    usage_limit = models.PositiveIntegerField(null=True, blank=True)
    used_count = models.PositiveIntegerField(default=0)
    per_user_limit = models.PositiveIntegerField(default=1)
    valid_from = models.DateTimeField()
    valid_until = models.DateTimeField()
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "code"]
        indexes = [
            models.Index(fields=["is_active", "visibility", "valid_from", "valid_until"], name="coupon_active_window_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(discount_value__gt=0), name="coupon_discount_value_gt_0"),
            models.CheckConstraint(
                condition=Q(discount_type="FIXED") | Q(discount_value__lte=100),
                name="coupon_percentage_lte_100",
            ),
            models.CheckConstraint(condition=Q(min_order_amount__gte=0), name="coupon_min_order_non_negative"),
            models.CheckConstraint(
                condition=Q(max_discount_amount__isnull=True) | Q(max_discount_amount__gt=0),
                name="coupon_max_discount_gt_0",
            ),
            models.CheckConstraint(
                condition=Q(usage_limit__isnull=True) | Q(usage_limit__gte=1),
                name="coupon_usage_limit_gte_1",
            ),
            models.CheckConstraint(condition=Q(used_count__lte=F("usage_limit")), name="coupon_usage_within_limit"),
            models.CheckConstraint(condition=Q(per_user_limit__gte=1), name="coupon_per_user_limit_gte_1"),
            models.CheckConstraint(condition=Q(valid_until__gt=F("valid_from")), name="coupon_valid_window"),
        ]

    def __str__(self) -> str:
        return f"{self.code} ({self.get_visibility_display()})"

    def save(self, *args, **kwargs) -> None:
        self.code = str(self.code or "").strip().upper()
        super().save(*args, **kwargs)


class Offer(models.Model):
    """Storefront promotional discount scoped globally, by genre, or by book."""

    class Scope(models.TextChoices):
        ALL_BOOKS = "ALL_BOOKS", "All Books"
        GENRE = "GENRE", "Specific Genre"
        BOOK = "BOOK", "Specific Book"

    title = models.CharField(max_length=120)
    badge_text = models.CharField(max_length=32)
    scope = models.CharField(
        max_length=16,
        choices=Scope.choices,
        default=Scope.ALL_BOOKS,
    )
    genre = models.ForeignKey(
        "catalogue.Genre",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="offers",
    )
    book = models.ForeignKey(
        "catalogue.Book",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="offers",
    )
    target_segment = models.CharField(
        max_length=24,
        choices=PromoTargetSegment.choices,
        default=PromoTargetSegment.ALL_USERS,
    )
    allowed_users = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name="targeted_offers",
    )
    discount_type = models.CharField(
        max_length=16,
        choices=PromoDiscountType.choices,
        default=PromoDiscountType.PERCENTAGE,
    )
    discount_value = models.DecimalField(max_digits=10, decimal_places=2)
    valid_from = models.DateTimeField()
    valid_until = models.DateTimeField()
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "title"]
        indexes = [
            models.Index(fields=["is_active", "scope", "valid_from", "valid_until"], name="offer_active_window_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(discount_value__gt=0), name="offer_discount_value_gt_0"),
            models.CheckConstraint(
                condition=Q(discount_type="FIXED") | Q(discount_value__lte=100),
                name="offer_percentage_lte_100",
            ),
            models.CheckConstraint(condition=Q(valid_until__gt=F("valid_from")), name="offer_valid_window"),
            models.CheckConstraint(
                condition=(
                    Q(scope="ALL_BOOKS", genre__isnull=True, book__isnull=True)
                    | Q(scope="GENRE", genre__isnull=False, book__isnull=True)
                    | Q(scope="BOOK", book__isnull=False, genre__isnull=True)
                ),
                name="offer_scope_target_consistency",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.title} ({self.badge_text})"


class Cart(models.Model):
    """Persistent shopping cart linked one-to-one with a user."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="cart",
    )
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"Cart for {self.user}"

    @property
    def base_total_amount(self) -> Decimal:
        """Return the un-discounted base total before offers, coupons, or delivery fees."""
        return sum(
            (item.base_sub_total for item in self.items.select_related("book").all()),
            Decimal("0.00"),
        )

    @property
    def total_amount(self) -> Decimal:
        """Compatibility alias for base_total_amount (use calculate_cart_summary for checkout)."""
        return self.base_total_amount

    @property
    def total_items(self) -> int:
        """Return the total quantity of book copies in the cart."""
        return sum(item.quantity for item in self.items.all())


class CartItem(models.Model):
    """Individual book entry inside a shopping cart (DFD D7)."""

    cart = models.ForeignKey(
        Cart,
        on_delete=models.CASCADE,
        related_name="items",
    )
    book = models.ForeignKey(
        "catalogue.Book",
        on_delete=models.CASCADE,
        related_name="cart_items",
    )
    quantity = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["cart", "book"],
                name="unique_cart_item_per_cart_book",
            ),
            models.CheckConstraint(
                condition=Q(quantity__range=(1, MAX_LINE_QUANTITY)),
                name="cart_item_quantity_in_range",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.quantity} x {self.book.title}"

    @property
    def exceeds_stock(self):
        return self.quantity > self.book.stock

    @property
    def can_increment(self):
        return self.quantity < min(self.book.stock, MAX_LINE_QUANTITY)

    @property
    def base_sub_total(self) -> Decimal:
        """Return line subtotal calculated from un-discounted book price."""
        return self.book.price * self.quantity

    @property
    def sub_total(self) -> Decimal:
        """Compatibility alias for base_sub_total (use compute_order_quote for checkout)."""
        return self.base_sub_total


class Order(models.Model):
    """Customer order record (DFD D8, ER ORDERS)."""

    class Status(models.TextChoices):
        PLACED = "PLACED", "Placed"
        PROCESSING = "PROCESSING", "Processing"
        SHIPPED = "SHIPPED", "Shipped"
        DELIVERED = "DELIVERED", "Delivered"
        CANCELLED = "CANCELLED", "Cancelled"

    class PaymentMethod(models.TextChoices):
        COD = "COD", "Cash on Delivery"
        UPI = "UPI", "UPI"
        CARD = "CARD", "Card"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="orders",
    )
    order_date = models.DateTimeField(auto_now_add=True)
    subtotal_amount = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal("0.00"))
    discount_amount = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal("0.00"))
    delivery_fee = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal("0.00"))
    total_amount = models.DecimalField(max_digits=16, decimal_places=2)
    coupon = models.ForeignKey(
        Coupon,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="orders",
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PLACED,
    )
    payment_method = models.CharField(
        max_length=10,
        choices=PaymentMethod.choices,
        default=PaymentMethod.COD,
    )
    shipping_address = models.TextField()
    currency = models.CharField(max_length=3, default="INR", editable=False)
    customer_name = models.CharField(max_length=301, editable=False, default="")
    customer_email = models.EmailField(editable=False, default="")
    coupon_code = models.CharField(max_length=32, editable=False, default="")

    def save(self, *args, **kwargs):
        if self._state.adding:
            self.customer_name = self.user.display_name
            self.customer_email = self.user.email
            self.coupon_code = self.coupon.code if self.coupon_id else ""
        super().save(*args, **kwargs)

    class Meta:
        ordering = ["-order_date"]
        constraints = [
            models.CheckConstraint(
                condition=Q(discount_amount__lte=F("subtotal_amount"))
                & Q(total_amount=Round(F("subtotal_amount") - F("discount_amount") + F("delivery_fee"), 2)),
                name="order_total_matches_components",
            ),
            models.CheckConstraint(
                condition=Q(subtotal_amount__gte=0),
                name="order_subtotal_amount_non_negative",
            ),
            models.CheckConstraint(
                condition=Q(discount_amount__gte=0),
                name="order_discount_amount_non_negative",
            ),
            models.CheckConstraint(
                condition=Q(delivery_fee__gte=0),
                name="order_delivery_fee_non_negative",
            ),
            models.CheckConstraint(
                condition=Q(total_amount__gte=0),
                name="order_total_amount_non_negative",
            ),
        ]

    def __str__(self) -> str:
        return f"Order #{self.pk} - {self.user} ({self.status})"

    @property
    def can_customer_cancel(self) -> bool:
        """Return True when a customer may request cancellation from the UI."""
        return self.status == self.Status.PLACED

    @property
    def status_badge_variant(self) -> str:
        """Map lifecycle status to the design-system badge variant."""
        if self.status == self.Status.DELIVERED:
            return "success"
        if self.status == self.Status.CANCELLED:
            return "danger"
        if self.status in {self.Status.PROCESSING, self.Status.SHIPPED}:
            return "warning"
        return "neutral"


class OrderItem(models.Model):
    """Snapshot line item belonging to an order (DFD D9, ER ORDER_ITEMS)."""

    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        related_name="items",
    )
    book = models.ForeignKey(
        "catalogue.Book",
        on_delete=models.PROTECT,
        related_name="order_items",
    )
    book_title = models.CharField(max_length=255, editable=False, default="")
    author_name = models.CharField(max_length=255, editable=False, default="")
    isbn = models.CharField(max_length=13, editable=False, default="")
    quantity = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=16, decimal_places=2)
    sub_total = models.DecimalField(max_digits=16, decimal_places=2)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(sub_total=Round(F("unit_price") * F("quantity"), 2)),
                name="order_item_total_matches_quantity",
            ),
            models.CheckConstraint(
                condition=Q(quantity__range=(1, MAX_LINE_QUANTITY)),
                name="order_item_quantity_in_range",
            ),
            models.CheckConstraint(
                condition=Q(unit_price__gte=0),
                name="order_item_unit_price_non_negative",
            ),
            models.CheckConstraint(
                condition=Q(sub_total__gte=0),
                name="order_item_sub_total_non_negative",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.quantity} x {self.book_title} (Order #{self.order_id})"

    def save(self, *args, **kwargs) -> None:
        if self._state.adding:
            self.book_title = self.book.title
            self.author_name = self.book.author.name
            self.isbn = self.book.isbn
        if self.sub_total is None and self.unit_price is not None and self.quantity is not None:
            self.sub_total = self.unit_price * self.quantity
        super().save(*args, **kwargs)


class Payment(models.Model):
    """Payment transaction record linked one-to-one with an order (DFD D10)."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "Simulated COD pending"
        SIMULATED = "SIMULATED", "Simulated payment"
        REFUNDED = "REFUNDED", "Simulated refund"
        CANCELLED = "CANCELLED", "Simulated COD cancelled"

    order = models.OneToOneField(
        Order,
        on_delete=models.CASCADE,
        related_name="payment",
    )
    transaction_id = models.CharField(max_length=100, blank=True)
    amount = models.DecimalField(max_digits=16, decimal_places=2)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=["SIMULATED", "REFUNDED"], paid_at__isnull=False)
                | Q(status__in=["PENDING", "CANCELLED"], paid_at__isnull=True),
                name="payment_status_matches_time",
            ),
            models.CheckConstraint(
                condition=Q(amount__gte=0),
                name="payment_amount_non_negative",
            ),
        ]

    def __str__(self) -> str:
        return f"Payment for Order #{self.order_id} ({self.status})"
