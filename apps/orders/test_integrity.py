"""Regression coverage for financial invariants and concurrent PostgreSQL writes."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connections, transaction
from django.http import HttpResponse
from django.test import TestCase, TransactionTestCase, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.catalogue.models import Author, Book, Genre, Review
from apps.core.models import Submission
from apps.core.services import execute_submission
from apps.dashboard.selectors import build_csv_report
from apps.dashboard.services import adjust_book_stock, save_book_from_admin, update_order_status

from .models import Coupon, Order, OrderItem, Payment
from .services import add_to_cart, cancel_order, place_order, restore_order_stock_and_cancel


class FinanceFixture:
    def setUp(self):
        super().setUp()
        self.reader, self.other = [
            User.objects.create(username=name, email=f"{name}@example.org") for name in ("first", "other")
        ]
        self.book = Book.objects.create(
            title="A History of Ink", author=Author.objects.create(name="Ink Writer"),
            genre=Genre.objects.create(name="History", slug="history"),
            isbn="9781234567897", price=Decimal("599.33"), stock=4, slug="history-of-ink",
        )
        now = timezone.now()
        self.coupon = Coupon.objects.create(
            code="BOOK", discount_value=10, valid_from=now - timedelta(days=1),
            valid_until=now + timedelta(days=1), usage_limit=1,
        )

    def purchase(self, user, coupon=None):
        return place_order(user, "Pune, Maharashtra", Order.PaymentMethod.CARD, coupon_code=coupon)


class FinancialIntegrityTests(FinanceFixture, TestCase):
    def test_equal_lines_and_multiple_reviews_do_not_multiply_sales(self):
        for user in (self.reader, self.other):
            Review.objects.create(user=user, book=self.book, rating=4, comment="Worth reading.")
            add_to_cart(user, self.book.pk)
            self.purchase(user)
        add_to_cart(self.reader, self.book.pk)
        cancelled = self.purchase(self.reader)
        cancel_order(self.reader, cancelled.pk)
        row = next(iter(build_csv_report("sales")[2]))
        self.assertEqual(row[5:], [2, "1198.66", "4.00", 2])

    def test_invoice_survives_profile_catalogue_and_coupon_changes(self):
        add_to_cart(self.reader, self.book.pk)
        order = self.purchase(self.reader, self.coupon.code)
        User.objects.filter(pk=self.reader.pk).update(first_name="Edited", email="edited@example.org")
        Author.objects.update(name="Later Author")
        Book.objects.update(title="New Edition", isbn="9781234567890")
        self.coupon.delete()
        self.client.force_login(self.reader)
        response = self.client.get(reverse("orders:order_invoice", args=[order.pk]))
        for original in ("first@example.org", self.book.title, self.book.isbn, "Ink Writer", "(BOOK)", "Simulated payment"):
            self.assertContains(response, original)

    def test_cancellation_is_terminal_and_cannot_restore_twice(self):
        add_to_cart(self.reader, self.book.pk)
        order = self.purchase(self.reader, self.coupon.code)
        reference = order.payment.transaction_id
        cancel_order(self.reader, order.pk)
        with self.assertRaises(ValidationError):
            restore_order_stock_and_cancel(order)
        add_to_cart(self.other, self.book.pk)
        self.purchase(self.other, self.coupon.code)
        with self.assertRaises(ValidationError):
            update_order_status(order.pk, Order.Status.PROCESSING)
        self.coupon.refresh_from_db()
        self.book.refresh_from_db()
        self.assertEqual(self.coupon.used_count, 1)
        self.assertEqual(self.book.stock, 3)
        self.assertTrue(Payment.objects.filter(order=order, status="REFUNDED", transaction_id=reference).exists())

    def test_metadata_edit_preserves_stock_and_stale_absolute_count_is_rejected(self):
        original = self.book
        adjust_book_stock(original.pk, new_stock=2)
        save_book_from_admin({
            "title": "Edited", "stock": original.stock, "isbn": original.isbn,
            "genre": original.genre, "author": original.author, "description": "Revised edition",
            "price": original.price, "page_count": 150,
        }, book_id=original.pk)
        with self.assertRaises(ValidationError):
            adjust_book_stock(original.pk, new_stock=6, expected_stock="4")
        original.refresh_from_db()
        self.assertEqual(original.stock, 2)
        self.assertEqual(original.title, "Edited")

    def test_amount_capacity_and_database_checks(self):
        Book.objects.update(price=Decimal("999999.99"), stock=100000)
        with self.assertRaises(ValidationError):
            add_to_cart(self.reader, self.book.pk, 100001)
        add_to_cart(self.reader, self.book.pk, 100000)
        order = self.purchase(self.reader)
        self.assertEqual(order.total_amount, Decimal("99999999000.00"))
        for model, invalid in (
            (Book, {"price": Decimal("1000000.00")}), (OrderItem, {"quantity": 100001, "unit_price": 0, "sub_total": 0}),
            (Book, {"price": 0}), (Order, {"total_amount": 1}), (OrderItem, {"sub_total": 2}),
            (Coupon, {"used_count": 2}), (Payment, {"paid_at": None}), (User, {"annual_reading_goal": 0}),
        ):
            with self.subTest(model=model), self.assertRaises(IntegrityError), transaction.atomic():
                model.objects.update(**invalid)

    def test_invalid_payment_aborts_transition_and_preserves_inventory(self):
        add_to_cart(self.reader, self.book.pk)
        order = self.purchase(self.reader)
        Payment.objects.filter(order=order).update(amount=1)
        with self.assertRaises(ValidationError):
            cancel_order(self.reader, order.pk)
        self.book.refresh_from_db()
        self.assertEqual(self.book.stock, 3)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PLACED)


@skipUnlessDBFeature("has_select_for_update")
class ConcurrentWritesTests(FinanceFixture, TransactionTestCase):
    def race(self, operation):
        barrier = Barrier(2)

        def worker(user):
            try:
                with connections["default"].cursor() as cursor:
                    cursor.execute("SET lock_timeout TO '5s'")
                barrier.wait(timeout=10)
                return operation(user)
            except ValidationError:
                return False
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(worker, (self.reader, self.other)))
        self.assertCountEqual(outcomes, [True, False])

    def test_last_copy(self):
        Book.objects.update(stock=1)
        for user in (self.reader, self.other):
            add_to_cart(user, self.book.pk)
        self.race(lambda user: bool(self.purchase(user)))
        self.assertEqual(Order.objects.count(), 1)
        self.book.refresh_from_db()
        self.assertEqual(self.book.stock, 0)

    def test_last_coupon_on_different_books(self):
        another = Book.objects.get(pk=self.book.pk)
        another.pk, another.slug, another.isbn = None, "second", "9781234567890"
        another.save()
        add_to_cart(self.reader, self.book.pk)
        add_to_cart(self.other, another.pk)
        self.race(lambda user: bool(self.purchase(user, self.coupon.code)))
        self.coupon.refresh_from_db()
        self.assertEqual(self.coupon.used_count, 1)
        self.assertEqual(Order.objects.count(), 1)

    def test_simultaneous_cancellation(self):
        add_to_cart(self.reader, self.book.pk)
        order = self.purchase(self.reader, self.coupon.code)
        self.race(lambda _: bool(cancel_order(self.reader, order.pk)))
        self.book.refresh_from_db()
        self.coupon.refresh_from_db()
        self.assertEqual((self.book.stock, self.coupon.used_count), (4, 0))

    def test_submission_is_consumed_once_across_connections(self):
        def operation():
            adjust_book_stock(self.book.pk, delta=1)
            return HttpResponse()

        def submit(_):
            _, response = execute_submission(key="same", user=self.reader, action="/adjust/",
                                             fingerprint="same", lifetime=60, operation=operation)
            return response is not None

        self.race(submit)
        self.book.refresh_from_db()
        self.assertEqual(self.book.stock, 5)
        self.assertEqual(Submission.objects.count(), 1)

    def test_two_absolute_inventory_edits_cannot_both_replace_the_same_count(self):
        def edit(user):
            return bool(adjust_book_stock(self.book.pk, new_stock=8 if user == self.reader else 9,
                                          expected_stock="4", actor=user))

        self.race(edit)
        self.book.refresh_from_db()
        self.assertIn(self.book.stock, [8, 9])

    def test_revoked_role_cannot_authorize_a_waiting_admin_write(self):
        from django.contrib.auth.models import Permission
        from apps.dashboard.services import toggle_user_role

        owner = User.objects.create_superuser(username="owner", email="owner@example.org")
        self.reader.role = User.Role.ADMIN
        self.reader.save()
        self.reader.user_permissions.add(Permission.objects.get(codename="manage_accounts"))
        ready = Barrier(2)

        def promote():
            try:
                actor = User.objects.get(pk=self.reader.pk)
                ready.wait(timeout=10)
                toggle_user_role(actor, self.other.pk, User.Role.ADMIN)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                User.objects.select_for_update().get(pk=self.reader.pk)
                waiting = pool.submit(promote)
                ready.wait(timeout=10)
                toggle_user_role(owner, self.reader.pk, User.Role.CUSTOMER)
            with self.assertRaises(ValidationError):
                waiting.result(timeout=10)
        self.other.refresh_from_db()
        self.assertFalse(self.other.is_admin_role)
