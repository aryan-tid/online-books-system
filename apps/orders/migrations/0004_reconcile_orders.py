"""Freeze the best available legacy descriptions. Never guess a financial total."""

from django.db import migrations
from django.db.models import F


def reconcile(apps, schema_editor):
    Order = apps.get_model("orders", "Order")
    Item = apps.get_model("orders", "OrderItem")
    Coupon = apps.get_model("orders", "Coupon")
    Payment = apps.get_model("orders", "Payment")
    # Orders predating the subtotal column have only a total.
    Order.objects.filter(subtotal_amount=0, delivery_fee=0, discount_amount=0).update(subtotal_amount=F("total_amount"))
    for order in Order.objects.select_related("user", "coupon").iterator():
        user = order.user
        order.customer_name = f"{user.first_name} {user.last_name}".strip() or user.username
        order.customer_email = user.email
        order.coupon_code = order.coupon.code if order.coupon_id else ""
        order.save(update_fields=["customer_name", "customer_email", "coupon_code"])
    for line in Item.objects.select_related("book__author").iterator():
        line.book_title, line.author_name, line.isbn = line.book.title, line.book.author.name, line.book.isbn
        line.save(update_fields=["book_title", "author_name", "isbn"])
    for coupon in Coupon.objects.iterator():
        count = Order.objects.filter(coupon=coupon).exclude(status="CANCELLED").count()
        if coupon.usage_limit is not None and count > coupon.usage_limit:
            raise ValueError(f"Reconcile coupon {coupon.pk} before migration: {count} active redemptions exceed limit.")
        Coupon.objects.filter(pk=coupon.pk).update(used_count=count)
    for payment in Payment.objects.select_related("order").iterator():
        order = payment.order
        if payment.amount != order.total_amount:
            raise ValueError(f"Reconcile payment amount on order {order.pk} before migration.")
        if order.status == "CANCELLED":
            payment.status = "REFUNDED" if payment.paid_at else "CANCELLED"
        elif order.payment_method == "COD" and order.status != "DELIVERED":
            payment.status, payment.paid_at = "PENDING", None
        else:
            payment.status = "SIMULATED"
            payment.paid_at = payment.paid_at or order.order_date
        payment.save(update_fields=["status", "paid_at"])


class Migration(migrations.Migration):
    dependencies = [("orders", "0003_order_coupon_code_order_customer_email_and_more")]
    operations = [migrations.RunPython(reconcile)]
