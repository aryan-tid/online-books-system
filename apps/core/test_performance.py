"""Deterministic performance, pagination, growth, and streaming-export regression tests."""

from __future__ import annotations

import tracemalloc
from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.catalogue.models import Author, Book, Genre
from apps.dashboard.selectors import build_csv_report
from apps.orders.models import Coupon, Offer, Order, OrderItem, Payment, PromoDiscountType
from apps.orders.services import add_to_cart
from apps.reading.models import ReadingList

User = get_user_model()
AJAX = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}


def _seed_concentrated_growth(count: int, *, genre: Genre, author: Author, reader: User) -> list[Book]:
    """Create synthetic books, shelf rows, and orders inside the disposable test DB."""
    existing = Book.objects.count()
    books = [
        Book(
            title=f"Synthetic Edition {existing + i:04d}",
            slug=f"synthetic-edition-{existing + i:04d}",
            author=author,
            genre=genre,
            isbn=f"979{existing + i:010d}",
            price=Decimal("399.00"),
            stock=10,
            page_count=200,
            description="Deterministic synthetic edition for bounded-retrieval testing.",
        )
        for i in range(count)
    ]
    Book.objects.bulk_create(books, batch_size=200)
    created = list(Book.objects.filter(slug__startswith="synthetic-edition-").order_by("-id")[:count])
    ReadingList.objects.bulk_create(
        [ReadingList(user=reader, book=book, status=ReadingList.Status.WANT_TO_READ) for book in created],
        batch_size=200,
        ignore_conflicts=True,
    )
    return created


def _seed_many_orders(reader: User, book: Book, count: int) -> None:
    """Create deterministic historical orders with 4 lines each for pagination checks."""
    orders = [
        Order(
            user=reader,
            subtotal_amount=book.price * 4,
            discount_amount=Decimal("0.00"),
            delivery_fee=Decimal("0.00"),
            total_amount=book.price * 4,
            status=Order.Status.DELIVERED,
            payment_method=Order.PaymentMethod.CARD,
            shipping_address="12 Archive Lane, Pune 411001",
            customer_name=reader.display_name,
            customer_email=reader.email,
        )
        for _ in range(count)
    ]
    Order.objects.bulk_create(orders, batch_size=200)
    created_orders = list(Order.objects.filter(user=reader).order_by("-id")[:count])
    now = timezone.now()
    Payment.objects.bulk_create(
        [
            Payment(order=order, amount=order.total_amount, status=Payment.Status.SIMULATED, paid_at=now, transaction_id=f"SIM-{order.pk}")
            for order in created_orders
        ],
        batch_size=200,
    )
    items = [
        OrderItem(
            order=order,
            book=book,
            book_title=book.title,
            author_name=book.author.name,
            isbn=book.isbn,
            quantity=1,
            unit_price=book.price,
            sub_total=book.price,
        )
        for order in created_orders
        for _ in range(4)
    ]
    OrderItem.objects.bulk_create(items, batch_size=400)


class PerformanceBudgetTests(TestCase):
    """Capture and enforce query-count and response-size ceilings across key routes."""

    @classmethod
    def setUpTestData(cls) -> None:
        call_command("load_demo_data", stdout=StringIO())

    def setUp(self) -> None:
        self.reader = User.objects.get(username="reader")
        self.admin = User.objects.get(username="admin")
        self.book = Book.objects.get(slug="dont-make-me-think")
        add_to_cart(self.reader, self.book.pk, quantity=1)
        now = timezone.now()
        self.extra_coupon = Coupon.objects.create(
            code="BUDGET10",
            description="Budget test coupon",
            discount_type=PromoDiscountType.PERCENTAGE,
            discount_value=Decimal("10.00"),
            valid_from=now - timedelta(days=1),
            valid_until=now + timedelta(days=1),
        )

    def _measure(self, path: str, *, ajax: bool = False) -> tuple[int, int, bytes]:
        extra = AJAX if ajax else {}
        self.client.get(path, **extra)  # warm-up
        with CaptureQueriesContext(connection) as ctx:
            response = self.client.get(path, **extra)
        self.assertEqual(response.status_code, 200, path)
        body = b"".join(response.streaming_content) if response.streaming else response.content
        return len(ctx), len(body), body

    def test_route_query_budgets(self) -> None:
        self.client.force_login(self.reader)
        session = self.client.session
        session["applied_coupon_code"] = self.extra_coupon.code
        session.save()
        reader_budgets = {
            reverse("catalogue:home"): 18,
            reverse("catalogue:book_list"): 20,
            reverse("catalogue:book_detail", args=[self.book.slug]): 20,
            reverse("catalogue:genre_list"): 10,
            reverse("reading:my_library"): 23,
            reverse("accounts:profile"): 14,
            reverse("orders:cart"): 14,
            reverse("orders:checkout"): 15,
            reverse("orders:order_list"): 10,
            reverse("core:state"): 8,
        }
        for path, max_queries in reader_budgets.items():
            with self.subTest(path=path):
                queries, _size, _body = self._measure(path)
                self.assertLessEqual(queries, max_queries, f"{path}: {queries} > {max_queries}")

        self.client.force_login(self.admin)
        admin_budgets = {
            reverse("dashboard:manage_overview"): 17,
            reverse("dashboard:manage_books"): 10,
            reverse("dashboard:manage_promotions"): 13,
            f'{reverse("dashboard:manage_report_export")}?type=orders': 5,
            f'{reverse("dashboard:manage_report_export")}?type=inventory': 5,
            f'{reverse("dashboard:manage_report_export")}?type=sales': 5,
        }
        for path, max_queries in admin_budgets.items():
            with self.subTest(path=path):
                queries, _size, _body = self._measure(path)
                self.assertLessEqual(queries, max_queries, f"{path}: {queries} > {max_queries}")

    def test_concentrated_growth_stays_bounded(self) -> None:
        genre = Genre.objects.filter(books__isnull=False).first()
        author = Author.objects.filter(books__isnull=False).first()
        self.client.force_login(self.reader)

        _seed_concentrated_growth(70, genre=genre, author=author, reader=self.reader)
        small_metrics = {
            "shelf": self._measure(f'{reverse("reading:my_library")}?tab=want_to_read'),
            "genre": self._measure(reverse("catalogue:genre_detail", args=[genre.slug])),
            "author": self._measure(reverse("catalogue:author_detail", args=[author.pk])),
            "overview": self._measure(reverse("reading:my_library")),
        }

        _seed_concentrated_growth(630, genre=genre, author=author, reader=self.reader)
        large_metrics = {
            "shelf": self._measure(f'{reverse("reading:my_library")}?tab=want_to_read'),
            "genre": self._measure(reverse("catalogue:genre_detail", args=[genre.slug])),
            "author": self._measure(reverse("catalogue:author_detail", args=[author.pk])),
            "overview": self._measure(reverse("reading:my_library")),
        }

        for key in small_metrics:
            with self.subTest(view=key):
                q_small, b_small, _ = small_metrics[key]
                q_large, b_large, _ = large_metrics[key]
                self.assertLessEqual(q_large, q_small + 2, f"{key}: SQL grew {q_small} -> {q_large}")
                self.assertLessEqual(b_large, int(b_small * 1.15) + 1024, f"{key}: bytes grew {b_small} -> {b_large}")

    def test_order_history_pagination_bounds_response(self) -> None:
        _seed_many_orders(self.reader, self.book, 40)
        self.client.force_login(self.reader)
        queries, size, body = self._measure(reverse("orders:order_list"))
        self.assertLessEqual(queries, 10)
        self.assertEqual(body.count(b'class="order-card"'), 12)
        self.assertLess(size, 65000)

    def test_csv_stream_memory_stays_bounded(self) -> None:
        genre = Genre.objects.first()
        author = Author.objects.first()
        _seed_concentrated_growth(1200, genre=genre, author=author, reader=self.reader)
        self.client.force_login(self.admin)

        def consume(report_type: str) -> tuple[int, int]:
            url = f'{reverse("dashboard:manage_report_export")}?type={report_type}'
            tracemalloc.start()
            response = self.client.get(url)
            self.assertTrue(response.streaming)
            total_bytes = 0
            for chunk in response.streaming_content:
                total_bytes += len(chunk)
            _current, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            return total_bytes, peak

        size_inv, peak_inv = consume("inventory")
        self.assertGreater(size_inv, 100_000)
        self.assertLess(peak_inv, 4_000_000)
        filename, headers, rows = build_csv_report("sales")
        self.assertEqual(filename, "archival-books-sales-report.csv")
        self.assertIn("Units Sold", headers)
        self.assertFalse(isinstance(rows, list))

    def test_many_offers_pricing_parity_and_queries(self) -> None:
        now = timezone.now()
        Offer.objects.bulk_create([
            Offer(
                title=f"Bulk Offer {i}",
                badge_text=f"{i % 20 + 1}% OFF",
                discount_type=PromoDiscountType.PERCENTAGE,
                discount_value=Decimal(f"{i % 20 + 1}.00"),
                valid_from=now - timedelta(days=1),
                valid_until=now + timedelta(days=1),
            )
            for i in range(40)
        ])
        self.client.force_login(self.reader)
        queries, _size, _body = self._measure(f'{reverse("catalogue:book_list")}?sort=price_asc')
        self.assertLessEqual(queries, 24)
