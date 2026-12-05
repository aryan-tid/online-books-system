"""Database models for shopping cart, orders, order items, and payments (DFD D7-D10)."""

from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F, Q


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
    def total_amount(self) -> Decimal:
        """Return the total monetary value of all items currently in the cart."""
        return sum(
            (item.sub_total for item in self.items.select_related("book").all()),
            Decimal("0.00"),
        )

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
                condition=Q(quantity__gte=1),
                name="cart_item_quantity_gte_1",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.quantity} x {self.book.title}"

    @property
    def sub_total(self) -> Decimal:
        """Return line item subtotal calculated from current book price."""
        return self.book.price * self.quantity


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
    subtotal_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    delivery_fee = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"))
    total_amount = models.DecimalField(max_digits=10, decimal_places=2)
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

    class Meta:
        ordering = ["-order_date"]
        constraints = [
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
    quantity = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    sub_total = models.DecimalField(max_digits=10, decimal_places=2)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gte=1),
                name="order_item_quantity_gte_1",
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
        return f"{self.quantity} x {self.book.title} (Order #{self.order_id})"

    def save(self, *args, **kwargs) -> None:
        if self.sub_total is None and self.unit_price is not None and self.quantity is not None:
            self.sub_total = self.unit_price * self.quantity
        super().save(*args, **kwargs)


class Payment(models.Model):
    """Payment transaction record linked one-to-one with an order (DFD D10)."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        COMPLETED = "COMPLETED", "Completed"
        FAILED = "FAILED", "Failed"

    order = models.OneToOneField(
        Order,
        on_delete=models.CASCADE,
        related_name="payment",
    )
    transaction_id = models.CharField(max_length=100, blank=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(amount__gte=0),
                name="payment_amount_non_negative",
            ),
        ]

    def __str__(self) -> str:
        return f"Payment for Order #{self.order_id} ({self.status})"
