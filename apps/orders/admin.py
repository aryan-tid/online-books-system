"""Admin registrations for cart, order, and payment models."""

from decimal import Decimal

from django.contrib import admin
from django.db.models import DecimalField, ExpressionWrapper, F, Sum
from django.db.models.functions import Coalesce

from .models import Cart, CartItem, Coupon, Offer, Order, OrderItem, Payment


class CartItemInline(admin.TabularInline):
    model = CartItem
    extra = 0


@admin.register(Cart)
class CartAdmin(admin.ModelAdmin):
    list_display = ("user", "annotated_total_items", "annotated_total_amount", "updated_at")
    inlines = [CartItemInline]

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        line_expr = ExpressionWrapper(
            F("items__quantity") * F("items__book__price"),
            output_field=DecimalField(max_digits=10, decimal_places=2),
        )
        return qs.select_related("user").annotate(
            _total_items=Coalesce(Sum("items__quantity"), 0),
            _total_amount=Coalesce(Sum(line_expr), Decimal("0.00")),
        )

    @admin.display(description="Total items", ordering="_total_items")
    def annotated_total_items(self, obj: Cart) -> int:
        return int(getattr(obj, "_total_items", 0))

    @admin.display(description="Total amount", ordering="_total_amount")
    def annotated_total_amount(self, obj: Cart) -> Decimal:
        return getattr(obj, "_total_amount", Decimal("0.00"))


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    readonly_fields = ("sub_total",)


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "total_amount", "status", "payment_method", "order_date")
    list_filter = ("status", "payment_method", "order_date")
    search_fields = ("id", "user__username", "shipping_address")
    inlines = [OrderItemInline]


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("order", "transaction_id", "amount", "status", "paid_at")
    list_filter = ("status", "paid_at")
    search_fields = ("order__id", "transaction_id")


@admin.register(Coupon)
class CouponAdmin(admin.ModelAdmin):
    list_display = ("code", "visibility", "target_segment", "discount_type", "discount_value", "used_count", "is_active")
    list_filter = ("visibility", "target_segment", "discount_type", "is_active")
    search_fields = ("code", "description")
    filter_horizontal = ("allowed_users",)


@admin.register(Offer)
class OfferAdmin(admin.ModelAdmin):
    list_display = ("title", "badge_text", "scope", "target_segment", "discount_type", "discount_value", "is_active")
    list_filter = ("scope", "target_segment", "discount_type", "is_active")
    search_fields = ("title", "badge_text")
    filter_horizontal = ("allowed_users",)
