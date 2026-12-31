"""Unit and integration tests for Module 4: Cart, Atomic Checkout, Order Lifecycle & Invoice."""

from __future__ import annotations

import json
import re
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.core.testing import form_token

from apps.accounts.models import UserAddress
from apps.accounts.services import save_user_address
from apps.catalogue.models import Book
from apps.orders.models import Cart, CartItem, Order, Payment
from apps.orders.services import (
    EmptyCartError,
    InsufficientStockError,
    OrderCancellationError,
    add_to_cart,
    cancel_order,
    place_order,
    remove_cart_item,
    update_cart_item,
)
from apps.reading.models import ReadingList

User = get_user_model()


class OrderServicesTests(TestCase):
    """Verify cart mutations, stock overflow guards, atomic checkout, and order cancellation."""

    @classmethod
    def setUpTestData(cls) -> None:
        call_command("seed_books", stdout=StringIO())

    def setUp(self) -> None:
        self.user = User.objects.get(email="reader@booksystem.local")
        self.other_user = User.objects.get(email="admin@booksystem.local")
        self.book = Book.objects.get(slug="fluent-python")
        self.second_book = Book.objects.get(slug="deep-work")
        self.out_of_stock_book = Book.objects.filter(stock=0).first()

    def test_add_update_and_remove_cart_item_with_stock_guards(self) -> None:
        res = add_to_cart(self.user, self.book.pk, quantity=2)
        self.assertEqual(res["cart_count"], 2)
        self.assertEqual(res["item_qty"], 2)
        self.assertEqual(res["total_amount"], self.book.price * 2)

        # Exceeding available stock raises InsufficientStockError
        with self.assertRaises(InsufficientStockError):
            add_to_cart(self.user, self.book.pk, quantity=self.book.stock)

        if self.out_of_stock_book is not None:
            with self.assertRaises(InsufficientStockError):
                add_to_cart(self.user, self.out_of_stock_book.pk, quantity=1)

        item = CartItem.objects.get(cart__user=self.user, book=self.book)
        updated = update_cart_item(self.user, item.pk, quantity=3)
        self.assertEqual(updated["item_qty"], 3)
        self.assertEqual(updated["cart_count"], 3)
        self.assertEqual(updated["sub_total"], self.book.price * 3)

        with self.assertRaises(InsufficientStockError):
            update_cart_item(self.user, item.pk, quantity=self.book.stock + 1)

        # Setting quantity <= 0 deletes item cleanly
        removed_via_qty = update_cart_item(self.user, item.pk, quantity=0)
        self.assertTrue(removed_via_qty["removed"])
        self.assertEqual(removed_via_qty["cart_count"], 0)

        # Add again and remove explicitly
        add_to_cart(self.user, self.second_book.pk, quantity=1)
        second_item = CartItem.objects.get(cart__user=self.user, book=self.second_book)
        removed = remove_cart_item(self.user, second_item.pk)
        self.assertTrue(removed["removed"])
        self.assertEqual(removed["cart_count"], 0)

    def test_place_order_upi_decrements_stock_creates_payment_and_syncs_reading_list(self) -> None:
        initial_stock_1 = self.book.stock
        initial_stock_2 = self.second_book.stock

        # Pre-existing READING entry should be preserved (not overwritten to WANT_TO_READ)
        ReadingList.objects.create(
            user=self.user,
            book=self.second_book,
            status=ReadingList.Status.READING,
        )

        add_to_cart(self.user, self.book.pk, quantity=2)
        add_to_cart(self.user, self.second_book.pk, quantity=1)

        order = place_order(
            self.user,
            shipping_address="221B Residency Road, Pune 411001",
            payment_method=Order.PaymentMethod.UPI,
        )

        self.assertEqual(order.status, Order.Status.PLACED)
        self.assertEqual(order.total_amount, self.book.price * 2 + self.second_book.price)
        self.assertEqual(order.items.count(), 2)

        self.book.refresh_from_db()
        self.second_book.refresh_from_db()
        self.assertEqual(self.book.stock, initial_stock_1 - 2)
        self.assertEqual(self.second_book.stock, initial_stock_2 - 1)

        payment = Payment.objects.get(order=order)
        self.assertEqual(payment.status, Payment.Status.SIMULATED)
        self.assertTrue(payment.transaction_id.startswith("SIM-"))
        self.assertIsNotNone(payment.paid_at)

        self.assertEqual(Cart.objects.get(user=self.user).items.count(), 0)

        entry_1 = ReadingList.objects.get(user=self.user, book=self.book)
        entry_2 = ReadingList.objects.get(user=self.user, book=self.second_book)
        self.assertEqual(entry_1.status, ReadingList.Status.WANT_TO_READ)
        self.assertEqual(entry_2.status, ReadingList.Status.READING)

    def test_place_order_cod_sets_pending_payment_and_guards_empty_cart(self) -> None:
        with self.assertRaises(EmptyCartError):
            place_order(self.user, "Some valid address 12345", Order.PaymentMethod.COD)

        add_to_cart(self.user, self.book.pk, quantity=1)
        order = place_order(
            self.user,
            shipping_address="42 Archive Lane, Bengaluru 560001",
            payment_method=Order.PaymentMethod.COD,
        )
        self.assertEqual(order.payment.status, Payment.Status.PENDING)
        self.assertIsNone(order.payment.paid_at)

    def test_place_order_fails_atomically_when_stock_changes(self) -> None:
        add_to_cart(self.user, self.book.pk, quantity=2)
        Book.objects.filter(pk=self.book.pk).update(stock=1)

        with self.assertRaises(InsufficientStockError):
            place_order(self.user, "Valid Street Address, Mumbai", Order.PaymentMethod.CARD)

        self.assertEqual(Order.objects.filter(user=self.user).count(), 0)
        self.book.refresh_from_db()
        self.assertEqual(self.book.stock, 1)

    def test_cancel_order_restores_stock_and_updates_payment(self) -> None:
        initial_stock = self.book.stock
        add_to_cart(self.user, self.book.pk, quantity=2)
        order = place_order(self.user, "14 Park Street, Kolkata", Order.PaymentMethod.CARD)

        self.book.refresh_from_db()
        self.assertEqual(self.book.stock, initial_stock - 2)

        cancelled = cancel_order(self.user, order.pk)
        self.assertEqual(cancelled.status, Order.Status.CANCELLED)

        self.book.refresh_from_db()
        self.assertEqual(self.book.stock, initial_stock)

        cancelled.payment.refresh_from_db()
        self.assertEqual(cancelled.payment.status, Payment.Status.REFUNDED)
        self.assertTrue(cancelled.payment.transaction_id.startswith("SIM-"))

        # Cannot cancel an already cancelled or shipped order
        with self.assertRaises(OrderCancellationError):
            cancel_order(self.user, order.pk)

        order.status = Order.Status.SHIPPED
        order.save(update_fields=["status"])
        with self.assertRaises(OrderCancellationError):
            cancel_order(self.user, order.pk)


class OrderViewsAndAjaxTests(TestCase):
    """Verify cart AJAX endpoints, navbar cart badge, checkout flow, order history, and invoice."""

    @classmethod
    def setUpTestData(cls) -> None:
        call_command("seed_books", stdout=StringIO())

    def setUp(self) -> None:
        self.user = User.objects.get(email="reader@booksystem.local")
        self.other_user = User.objects.get(email="admin@booksystem.local")
        self.book = Book.objects.get(slug="designing-data-intensive-applications")

    def test_ajax_cart_endpoints_require_auth_and_update_navbar_badge(self) -> None:
        add_url = reverse("orders:add_to_cart", kwargs={"book_id": self.book.pk})
        anon_res = self.client.post(add_url)
        self.assertEqual(anon_res.status_code, 401)
        self.assertIn("login_url", anon_res.json())

        self.client.login(username="reader", password="Reader@12345")
        add_res = self.client.post(
            add_url,
            data=json.dumps({"quantity": 2}),
            content_type="application/json",
        )
        self.assertEqual(add_res.status_code, 200)
        payload = add_res.json()
        self.assertEqual(payload["cart_count"], 2)
        self.assertEqual(payload["item_qty"], 2)
        self.assertIn("item_id", payload)

        # Navbar badge & inline stepper reflect live cart state on storefront & book detail
        home_res = self.client.get(reverse("catalogue:home"))
        self.assertContains(home_res, 'id="nav-cart-badge"')
        self.assertContains(home_res, ">2</span>")
        self.assertContains(home_res, 'id="confirm-dialog"')

        # Book NOT in cart renders Add to Cart button only (no stepper)
        other_book = Book.objects.get(slug="deep-work")
        other_detail = self.client.get(reverse("catalogue:book_detail", kwargs={"slug": other_book.slug}))
        self.assertContains(other_detail, "cart-add-btn")
        self.assertNotContains(other_detail, "cart-inline-stepper")

        # Book IN cart renders stepper only in its primary actions; 4 unrelated related-books render Add to Cart
        detail_res = self.client.get(reverse("catalogue:book_detail", kwargs={"slug": self.book.slug}))
        detail_html = detail_res.content.decode("utf-8")
        primary_actions_section = detail_html.split('id="reviews"')[0]
        self.assertIn("cart-inline-stepper", primary_actions_section)
        self.assertNotIn("cart-add-btn", primary_actions_section)
        self.assertContains(detail_res, f'data-item-id="{payload["item_id"]}"')

        # Stepper update and remove endpoints sync cart
        update_url = reverse("orders:update_cart_item", kwargs={"item_id": payload["item_id"]})
        up_res = self.client.post(
            update_url,
            data=json.dumps({"quantity": 1}),
            content_type="application/json",
        )
        self.assertEqual(up_res.status_code, 200)
        self.assertEqual(up_res.json()["item_qty"], 1)

        remove_url = reverse("orders:remove_cart_item", kwargs={"item_id": payload["item_id"]})
        rem_res = self.client.post(remove_url)
        self.assertEqual(rem_res.status_code, 200)
        self.assertTrue(rem_res.json()["removed"])
        self.assertEqual(rem_res.json()["cart_count"], 0)

        # Re-add to test overflow guard
        self.client.post(add_url, data=json.dumps({"quantity": 2}), content_type="application/json")

        # Overflow returns 400 JSON error
        overflow_res = self.client.post(
            add_url,
            data=json.dumps({"quantity": self.book.stock + 10}),
            content_type="application/json",
        )
        self.assertEqual(overflow_res.status_code, 400)
        self.assertIn("error", overflow_res.json())

    def _get_token(self, url: str) -> str:
        res = self.client.get(url)
        return form_token(res.content.decode(), url)

    def test_checkout_order_history_detail_cancel_and_invoice_views(self) -> None:
        self.client.login(username="reader", password="Reader@12345")
        add_to_cart(self.user, self.book.pk, quantity=1)

        cart_res = self.client.get(reverse("orders:cart"))
        self.assertEqual(cart_res.status_code, 200)
        self.assertTemplateUsed(cart_res, "orders/cart.html")
        self.assertContains(cart_res, self.book.title)
        self.assertNotContains(cart_res, "data-reload-on-restore")

        checkout_url = reverse("orders:checkout")
        checkout_get = self.client.get(checkout_url)
        self.assertEqual(checkout_get.status_code, 200)
        self.assertTemplateUsed(checkout_get, "orders/checkout.html")
        self.assertNotContains(checkout_get, "data-reload-on-restore")

        checkout_post = self.client.post(
            checkout_url,
            {
                "submission_token": self._get_token(checkout_url),
                "quote": self.client.get(checkout_url).context["quote"],
                "address_choice": "new", "recipient_name": "Aarav Kulkarni",
                "address_line": "101 Literary Avenue", "city": "New Delhi",
                "state": "Delhi", "pincode": "110001", "phone_number": "9876543210",
                "expected_total": checkout_get.context["total_amount"],
                "payment_method": Order.PaymentMethod.UPI,
            },
        )
        order = Order.objects.get(user=self.user)
        detail_url = reverse("orders:order_detail", kwargs={"order_id": order.pk})
        self.assertRedirects(checkout_post, detail_url)

        history_res = self.client.get(reverse("orders:order_list"))
        self.assertEqual(history_res.status_code, 200)
        self.assertContains(history_res, f"Order #{order.pk}")

        detail_res = self.client.get(detail_url)
        self.assertEqual(detail_res.status_code, 200)
        self.assertContains(detail_res, "Cancel Order")
        self.assertNotContains(detail_res, "data-reload-on-restore")

        invoice_res = self.client.get(reverse("orders:order_invoice", kwargs={"order_id": order.pk}))
        self.assertEqual(invoice_res.status_code, 200)
        self.assertTemplateUsed(invoice_res, "orders/invoice.html")
        self.assertContains(invoice_res, f"OBS-{order.pk:05d}")

        cancel_res = self.client.post(
            reverse("orders:cancel_order", kwargs={"order_id": order.pk}),
            {"submission_token": form_token(detail_res.content.decode(), reverse("orders:cancel_order", args=[order.pk]))},
        )
        self.assertRedirects(cancel_res, detail_url)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.CANCELLED)

        # Other user cannot access reader's order or invoice
        self.client.logout()
        self.client.login(username="admin", password="Admin@12345")
        other_detail = self.client.get(detail_url)
        self.assertEqual(other_detail.status_code, 404)
        other_invoice = self.client.get(reverse("orders:order_invoice", kwargs={"order_id": order.pk}))
        self.assertEqual(other_invoice.status_code, 404)

    def test_checkout_saved_address_new_address_save_and_server_txn(self) -> None:
        saved_home = save_user_address(
            self.user,
            {
                "label": "Home",
                "recipient_name": "Aarav Kulkarni",
                "phone_number": "9876543210",
                "address_line": "10 Archival Lane",
                "city": "Pune",
                "state": "Maharashtra",
                "pincode": "411001",
                "is_default": True,
            },
        )
        self.client.login(username="reader", password="Reader@12345")
        plenty_book = Book.objects.get(slug="fluent-python")
        add_to_cart(self.user, plenty_book.pk, quantity=1)

        checkout_url = reverse("orders:checkout")
        checkout_get = self.client.get(checkout_url)
        self.assertContains(checkout_get, "Aarav Kulkarni")
        self.assertContains(checkout_get, "payment-gateway-modal")

        # AJAX checkout generates SIM-... strictly on server (ignores client ref) & returns redirect_url
        ajax_res = self.client.post(
            checkout_url,
            {
                "submission_token": self._get_token(checkout_url),
                "quote": self.client.get(checkout_url).context["quote"],
                "address_choice": str(saved_home.pk),
                "expected_total": checkout_get.context["total_amount"],
                "payment_method": Order.PaymentMethod.CARD,
                "gateway_reference": "spoofed_client_ref",
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(ajax_res.status_code, 200)
        first_order = Order.objects.filter(user=self.user).order_by("-pk").first()
        self.assertEqual(
            ajax_res.json()["redirect_url"],
            reverse("orders:order_detail", kwargs={"order_id": first_order.pk}),
        )
        self.assertIn("9876543210", first_order.shipping_address)
        self.assertIn("Aarav Kulkarni", first_order.shipping_address)
        self.assertTrue(first_order.payment.transaction_id.startswith("SIM-"))
        self.assertEqual(first_order.payment.status, Payment.Status.SIMULATED)

        # Place second order using new address + save_address=True
        add_to_cart(self.user, plenty_book.pk, quantity=1)
        self.client.post(
            checkout_url,
            {
                "submission_token": self._get_token(checkout_url),
                "quote": self.client.get(checkout_url).context["quote"],
                "address_choice": "new",
                "label": "Hostel",
                "expected_total": checkout_get.context["total_amount"],
                "recipient_name": "Aarav Hostel",
                "phone_number": "9988776655",
                "address_line": "Room 12, North Wing",
                "city": "Latur",
                "state": "Maharashtra",
                "pincode": "413512",
                "save_address": "on",
                "payment_method": Order.PaymentMethod.COD,
            },
        )
        self.assertTrue(UserAddress.objects.filter(user=self.user, label="Hostel").exists())
        second_order = Order.objects.filter(user=self.user).order_by("-pk").first()
        self.assertIn("Aarav Hostel", second_order.shipping_address)
        self.assertIn("9988776655", second_order.shipping_address)
        self.assertEqual(second_order.payment.status, Payment.Status.PENDING)

        # Stale expected_total (price/cart changed in another tab) returns 422 JSON error
        add_to_cart(self.user, plenty_book.pk, quantity=1)
        stale_total_res = self.client.post(
            checkout_url,
            {
                "submission_token": self._get_token(checkout_url),
                "quote": self.client.get(checkout_url).context["quote"],
                "address_choice": str(saved_home.pk),
                "payment_method": Order.PaymentMethod.COD,
                "expected_total": "1.00",
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(stale_total_res.status_code, 422)
        self.assertIn("changed since you opened checkout", stale_total_res.json()["error"])

        # Invalid new address on checkout preserves typed fields & shows field errors
        bad_checkout = self.client.post(
            checkout_url,
            {
                "submission_token": self._get_token(checkout_url),
                "quote": self.client.get(checkout_url).context["quote"],
                "address_choice": "new",
                "label": "Studio",
                "recipient_name": "Aarav Studio",
                "phone_number": "12",
                "address_line": "Floor 2",
                "city": "Pune",
                "state": "Maharashtra",
                "pincode": "41",
                "payment_method": Order.PaymentMethod.COD,
            },
        )
        self.assertEqual(bad_checkout.status_code, 200)
        self.assertContains(bad_checkout, "Aarav Studio")
        self.assertContains(bad_checkout, "field-error")
        self.assertContains(bad_checkout, "Enter a valid 10-digit Indian mobile number starting with 6-9.")

    def test_duplicate_checkout_submission_token_and_multi_tab_db_truth(self) -> None:
        addr = save_user_address(
            self.user,
            {
                "label": "Home",
                "recipient_name": "Aarav Kulkarni",
                "phone_number": "9876543210",
                "address_line": "10 Archival Lane",
                "city": "Pune",
                "state": "Maharashtra",
                "pincode": "411001",
                "is_default": True,
            },
        )
        self.client.login(username="reader", password="Reader@12345")
        plenty_book = Book.objects.get(slug="fluent-python")
        add_to_cart(self.user, plenty_book.pk, quantity=1)

        # Tab 2 opens checkout (sees qty=1), while Tab 1 updates qty=3 in DB
        checkout_html = self.client.get(reverse("orders:checkout")).content.decode("utf-8")
        match = re.search(r'name="submission_token"\s+value="([^"]+)"', checkout_html)
        self.assertIsNotNone(match)
        token = match.group(1)

        add_to_cart(self.user, plenty_book.pk, quantity=2)

        old_quote = re.search(r'name="quote" value="([^"]+)"', checkout_html).group(1)
        stale = self.client.post(reverse("orders:checkout"), {
            "submission_token": token, "quote": old_quote, "address_choice": str(addr.pk),
            "expected_total": plenty_book.price * 3, "payment_method": "COD",
        }, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(stale.status_code, 422)
        self.assertFalse(Order.objects.filter(user=self.user).exists())
        quote = self.client.get(reverse("orders:checkout")).context["quote"]
        # Confirm the updated summary, then replay this exact request.
        first_res = self.client.post(
            reverse("orders:checkout"),
            {
                "submission_token": token, "quote": quote,
                "address_choice": str(addr.pk),
                "expected_total": plenty_book.price * 3,
                "payment_method": Order.PaymentMethod.COD,
            },
        )
        self.assertEqual(first_res.status_code, 302)
        self.assertEqual(Order.objects.filter(user=self.user).count(), 1)
        placed = Order.objects.get(user=self.user)
        self.assertEqual(placed.total_amount, plenty_book.price * 3)

        # Replay / double-click with the same submission_token is rejected safely
        add_to_cart(self.user, plenty_book.pk, quantity=1)
        replay_res = self.client.post(
            reverse("orders:checkout"),
            {
                "submission_token": token, "quote": quote,
                "address_choice": str(addr.pk),
                "expected_total": plenty_book.price * 3,
                "payment_method": Order.PaymentMethod.COD,
            },
            follow=True,
        )
        self.assertContains(replay_res, "This request was already processed.")
        self.assertEqual(Order.objects.filter(user=self.user).count(), 1)

    def test_checkout_form_marks_custom_submit_and_caps_excessive_quantity(self) -> None:
        from django.core.exceptions import ValidationError

        self.client.login(username="reader", password="Reader@12345")
        plenty_book = Book.objects.get(slug="fluent-python")
        add_to_cart(self.user, plenty_book.pk, quantity=1)
        checkout_res = self.client.get(reverse("orders:checkout"))
        self.assertEqual(checkout_res.status_code, 200)
        self.assertContains(checkout_res, 'id="checkout-form"')
        self.assertContains(checkout_res, "data-custom-submit")

        with self.assertRaises(ValidationError):
            add_to_cart(self.user, plenty_book.pk, quantity=100001)

    def test_delivery_fee_threshold_coupons_and_cancellation_restore(self) -> None:
        from decimal import Decimal
        from apps.orders.models import Coupon
        from apps.orders.selectors import calculate_cart_summary

        # Below ₹499 cart (<499) adds ₹49 delivery fee; ₹499+ gives Free Delivery
        low_book = Book.objects.get(slug="deep-work")  # ₹449.00
        high_book = Book.objects.get(slug="governance-in-india")  # ₹510.00
        add_to_cart(self.user, low_book.pk, quantity=1)
        summary_low = calculate_cart_summary(self.user)
        self.assertEqual(summary_low["subtotal_amount"], Decimal("449.00"))
        self.assertEqual(summary_low["delivery_fee"], Decimal("49.00"))
        self.assertEqual(summary_low["total_amount"], Decimal("498.00"))
        self.assertFalse(summary_low["free_delivery_unlocked"])

        # Switch cart to ₹510 book: free delivery unlocked before coupon,
        # but applying unlisted ₹50 SECRET50 drops net to ₹460 (< ₹499) -> triggers ₹49 delivery fee
        CartItem.objects.filter(cart__user=self.user).delete()
        add_to_cart(self.user, high_book.pk, quantity=1)
        summary_free = calculate_cart_summary(self.user)
        self.assertEqual(summary_free["delivery_fee"], Decimal("0.00"))
        self.assertTrue(summary_free["free_delivery_unlocked"])

        # Unlisted SECRET50 never appears in eligible_coupons drawer, yet applies via code
        self.assertNotIn("SECRET50", [c.code for c in summary_free["eligible_coupons"]])
        summary_secret = calculate_cart_summary(self.user, coupon_code="secret50")
        self.assertIsNone(summary_secret["coupon_error"])
        self.assertEqual(summary_secret["discount_amount"], Decimal("50.00"))
        self.assertEqual(summary_secret["net_merchandise_total"], Decimal("460.00"))
        self.assertEqual(summary_secret["delivery_fee"], Decimal("49.00"))
        self.assertEqual(summary_secret["total_amount"], Decimal("509.00"))

        # Other user cannot redeem TARGETED coupon VIPREADER20
        add_to_cart(self.other_user, high_book.pk, quantity=1)
        denied = calculate_cart_summary(self.other_user, coupon_code="VIPREADER20")
        self.assertEqual(denied["coupon_error"], "This promo code is not eligible for your account.")

        # Apply WELCOME15 via HTTP POST, place order, verify Order breakdown and used_count restore on cancel
        self.client.login(username="reader", password="Reader@12345")
        apply_res = self.client.post(
            reverse("orders:apply_coupon"),
            {"coupon_code": "WELCOME15", "next": reverse("orders:cart")},
        )
        self.assertEqual(apply_res.status_code, 302)
        self.assertEqual(self.client.session.get("applied_coupon_code"), "WELCOME15")

        order = place_order(
            self.user,
            shipping_address="42 Archive Lane, Pune 411001",
            payment_method=Order.PaymentMethod.COD,
            coupon_code="WELCOME15",
        )
        self.assertEqual(order.subtotal_amount, Decimal("510.00"))
        self.assertEqual(order.discount_amount, Decimal("76.50"))
        self.assertEqual(order.delivery_fee, Decimal("49.00"))  # 510 - 76.50 = 433.50 < 499
        self.assertEqual(order.total_amount, Decimal("482.50"))

        welcome = Coupon.objects.get(code="WELCOME15")
        self.assertEqual(welcome.used_count, 1)

        cancel_order(self.user, order.pk)
        welcome.refresh_from_db()
        self.assertEqual(welcome.used_count, 0)
