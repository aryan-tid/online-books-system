"""URL routes for shopping cart, checkout, order history, cancellation, and invoice."""

from django.urls import path

from .views import (
    add_to_cart_view,
    apply_coupon_view,
    cancel_order_view,
    cart_view,
    checkout_view,
    order_detail_view,
    order_history_view,
    order_invoice_view,
    remove_cart_item_view,
    remove_coupon_view,
    update_cart_item_view,
)

app_name = "orders"

urlpatterns = [
    path("", order_history_view, name="order_list"),
    path("cart/", cart_view, name="cart"),
    path("cart/add/<int:book_id>/", add_to_cart_view, name="add_to_cart"),
    path("cart/update/<int:item_id>/", update_cart_item_view, name="update_cart_item"),
    path("cart/remove/<int:item_id>/", remove_cart_item_view, name="remove_cart_item"),
    path("coupon/apply/", apply_coupon_view, name="apply_coupon"),
    path("coupon/remove/", remove_coupon_view, name="remove_coupon"),
    path("checkout/", checkout_view, name="checkout"),
    path("<int:order_id>/", order_detail_view, name="order_detail"),
    path("<int:order_id>/cancel/", cancel_order_view, name="cancel_order"),
    path("<int:order_id>/invoice/", order_invoice_view, name="order_invoice"),
]
