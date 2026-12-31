"""Unit and integration tests for Module 6: Custom Admin Portal, Reports, CSV & Notifications."""

from __future__ import annotations

import csv
import re
from decimal import Decimal
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.core.testing import form_token

from apps.catalogue.models import Author, Book, Genre
from apps.dashboard.models import Notification
from apps.dashboard.services import (
    adjust_book_stock,
    delete_user_from_admin,
    toggle_user_role,
    update_order_status,
    update_user_from_admin,
)
from apps.orders.models import Order, Payment
from apps.orders.services import add_to_cart, place_order

User = get_user_model()


def _extract_tokens(html: str) -> list[str]:
    """Return all idempotency submission_token values embedded in rendered HTML."""
    return re.findall(r'name="submission_token"\s+value="([^"]+)"', html)


class AdminRoleAccessControlTests(TestCase):
    """Verify /manage/* endpoints enforce strict ADMIN/staff role-based access control."""

    @classmethod
    def setUpTestData(cls) -> None:
        call_command("seed_books", stdout=StringIO())

    def setUp(self) -> None:
        self.customer = User.objects.get(email="reader@booksystem.local")
        self.admin = User.objects.get(email="admin@booksystem.local")

    def test_anonymous_and_customer_blocked_from_manage_routes(self) -> None:
        protected_urls = [
            reverse("dashboard:manage_overview"),
            reverse("dashboard:manage_books"),
            reverse("dashboard:manage_book_create"),
            reverse("dashboard:manage_orders"),
            reverse("dashboard:manage_users"),
            reverse("dashboard:manage_report_export"),
        ]
        for url in protected_urls:
            anon_res = self.client.get(url)
            self.assertEqual(anon_res.status_code, 302)
            self.assertIn(reverse("accounts:login"), anon_res["Location"])

        self.client.login(username="reader", password="Reader@12345")
        for url in protected_urls:
            customer_res = self.client.get(url)
            self.assertEqual(customer_res.status_code, 403)

    def test_admin_can_access_all_manage_pages(self) -> None:
        self.client.login(username="admin", password="Admin@12345")
        for url in [
            reverse("dashboard:manage_overview"),
            reverse("dashboard:manage_books"),
            reverse("dashboard:manage_book_create"),
            reverse("dashboard:manage_orders"),
            reverse("dashboard:manage_users"),
        ]:
            res = self.client.get(url)
            self.assertEqual(res.status_code, 200)
            self.assertIn("no-store", res.headers.get("Cache-Control", ""))


class AdminCatalogueAndStockTests(TestCase):
    """Verify book CRUD, SSOT validation, auto SVG cover, and stock alert notifications."""

    @classmethod
    def setUpTestData(cls) -> None:
        call_command("seed_books", stdout=StringIO())

    def setUp(self) -> None:
        self.admin = User.objects.get(email="admin@booksystem.local")
        self.author = Author.objects.first()
        self.genre = Genre.objects.first()

    def test_admin_create_edit_stock_update_and_delete_book(self) -> None:
        self.client.login(username="admin", password="Admin@12345")
        create_page = self.client.get(reverse("dashboard:manage_book_create"))
        token = _extract_tokens(create_page.content.decode("utf-8"))[0]

        create_res = self.client.post(
            reverse("dashboard:manage_book_create"),
            {
                "submission_token": token,
                "title": "Archival Patterns in Django",
                "new_author_name": "Siddharth Deshmukh",
                "genre": self.genre.pk,
                "publisher_name": "Latur Academic Press",
                "isbn": "9781234567897",
                "price": "549.00",
                "stock": "12",
                "page_count": "320",
                "language": "English",
                "description": "A concise guide to clean four-layer Django services and selectors.",
            },
        )
        self.assertEqual(create_res.status_code, 302)
        created_book = Book.objects.get(isbn="9781234567897")
        self.assertEqual(created_book.author.name, "Siddharth Deshmukh")
        self.assertTrue(created_book.cover_url.startswith("data:image/svg+xml;base64,"))

        # Edit book and verify validation + update
        edit_page = self.client.get(
            reverse("dashboard:manage_book_edit", kwargs={"book_id": created_book.pk})
        )
        edit_token = _extract_tokens(edit_page.content.decode("utf-8"))[0]
        edit_res = self.client.post(
            reverse("dashboard:manage_book_edit", kwargs={"book_id": created_book.pk}),
            {
                "submission_token": edit_token,
                "title": "Archival Patterns in Django (2nd Ed.)",
                "author": created_book.author_id,
                "genre": self.genre.pk,
                "publisher_name": "Latur Academic Press",
                "isbn": "9781234567897",
                "price": "599.00",
                "stock": "12",
                "page_count": "360",
                "language": "English",
                "description": "Updated edition covering idempotency tokens and reporting.",
            },
        )
        self.assertEqual(edit_res.status_code, 302)
        created_book.refresh_from_db()
        self.assertEqual(created_book.price, Decimal("599.00"))

        # Stock update via AJAX dropping to low stock triggers STOCK alert for admin
        Notification.objects.filter(user=self.admin).delete()
        books_page = self.client.get(reverse("dashboard:manage_books"))
        stock_token = _extract_tokens(books_page.content.decode("utf-8"))[0]
        stock_res = self.client.post(
            reverse("dashboard:manage_book_stock", kwargs={"book_id": created_book.pk}),
            {
                "submission_token": stock_token,
                "partial_mode": "books",
                "stock": "3", "expected_stock": "12",
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(stock_res.status_code, 200)
        created_book.refresh_from_db()
        self.assertEqual(created_book.stock, 3)
        self.assertTrue(
            Notification.objects.filter(
                user=self.admin,
                category=Notification.Category.STOCK,
                title__icontains="Low stock alert",
            ).exists()
        )

        # Delete unpurchased book
        del_page = self.client.get(reverse("dashboard:manage_books"))
        del_token = form_token(del_page.content.decode(), reverse("dashboard:manage_book_delete", args=[created_book.pk]))
        del_res = self.client.post(
            reverse("dashboard:manage_book_delete", kwargs={"book_id": created_book.pk}),
            {"submission_token": del_token},
        )
        self.assertEqual(del_res.status_code, 302)
        self.assertFalse(Book.objects.filter(pk=created_book.pk).exists())

    def test_invalid_book_isbn_or_price_rejected(self) -> None:
        self.client.login(username="admin", password="Admin@12345")
        page = self.client.get(reverse("dashboard:manage_book_create"))
        token = _extract_tokens(page.content.decode("utf-8"))[0]
        bad_res = self.client.post(
            reverse("dashboard:manage_book_create"),
            {
                "submission_token": token,
                "title": "Bad Book",
                "author": self.author.pk,
                "genre": self.genre.pk,
                "isbn": "12345",
                "price": "-10.00",
                "stock": "5",
                "page_count": "0",
                "description": "Short",
            },
        )
        self.assertEqual(bad_res.status_code, 200)
        self.assertContains(bad_res, "ISBN-13")
        self.assertFalse(Book.objects.filter(title="Bad Book").exists())


class AdminOrderLifecycleAndNotificationsTests(TestCase):
    """Verify order status progression, cancellation stock restore, notifications, CSV, and users."""

    @classmethod
    def setUpTestData(cls) -> None:
        call_command("seed_books", stdout=StringIO())

    def setUp(self) -> None:
        self.customer = User.objects.get(email="reader@booksystem.local")
        self.admin = User.objects.get(email="admin@booksystem.local")
        self.book = Book.objects.get(slug="fluent-python")
        # Set stock to 6 so buying 2 copies drops stock to 4 (triggers low-stock alert)
        adjust_book_stock(self.book.pk, new_stock=6)
        Notification.objects.all().delete()

    def test_order_placement_triggers_customer_admin_and_stock_notifications(self) -> None:
        add_to_cart(self.customer, self.book.pk, quantity=2)
        order = place_order(
            self.customer,
            shipping_address="42 Archival Road, Pune 411001",
            payment_method=Order.PaymentMethod.COD,
        )

        cust_notif = Notification.objects.get(user=self.customer, category=Notification.Category.ORDER)
        self.assertIn(f"Order #{order.pk} placed", cust_notif.title)
        self.assertEqual(cust_notif.link, reverse("orders:order_detail", kwargs={"order_id": order.pk}))

        self.assertTrue(
            Notification.objects.filter(
                user=self.admin,
                category=Notification.Category.ORDER,
                title=f"New order #{order.pk} received",
            ).exists()
        )
        self.assertTrue(
            Notification.objects.filter(
                user=self.admin,
                category=Notification.Category.STOCK,
                title__icontains=self.book.title,
            ).exists()
        )

    def test_admin_order_status_progression_and_notifications(self) -> None:
        add_to_cart(self.customer, self.book.pk, quantity=1)
        order = place_order(
            self.customer,
            shipping_address="42 Archival Road, Pune 411001",
            payment_method=Order.PaymentMethod.COD,
        )
        Notification.objects.all().delete()

        self.client.login(username="admin", password="Admin@12345")
        for target_status in [Order.Status.PROCESSING, Order.Status.SHIPPED, Order.Status.DELIVERED]:
            orders_html = self.client.get(reverse("dashboard:manage_orders")).content.decode("utf-8")
            token = _extract_tokens(orders_html)[0]
            res = self.client.post(
                reverse("dashboard:manage_order_status", kwargs={"order_id": order.pk}),
                {"submission_token": token, "status": target_status},
                HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            )
            self.assertEqual(res.status_code, 200)

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.DELIVERED)
        self.assertEqual(order.payment.status, Payment.Status.SIMULATED)

        cust_notifs = list(
            Notification.objects.filter(user=self.customer, category=Notification.Category.ORDER).order_by("created_at")
        )
        self.assertEqual(len(cust_notifs), 3)
        self.assertEqual(cust_notifs[-1].link, f"/orders/{order.pk}/")
        self.assertIn("Delivered", cust_notifs[-1].title)

    def test_admin_order_cancellation_restores_stock_and_notifies_customer(self) -> None:
        add_to_cart(self.customer, self.book.pk, quantity=2)
        order = place_order(
            self.customer,
            shipping_address="42 Archival Road, Pune 411001",
            payment_method=Order.PaymentMethod.UPI,
        )
        self.book.refresh_from_db()
        self.assertEqual(self.book.stock, 4)

        update_order_status(order.pk, Order.Status.PROCESSING)
        cancelled = update_order_status(order.pk, Order.Status.CANCELLED)
        self.book.refresh_from_db()
        self.assertEqual(cancelled.status, Order.Status.CANCELLED)
        self.assertEqual(self.book.stock, 6)
        self.assertEqual(cancelled.payment.status, Payment.Status.REFUNDED)

        latest_notif = Notification.objects.filter(user=self.customer).first()
        self.assertIn("Cancelled", latest_notif.title)

        for status in Order.Status.values:
            with self.assertRaises(ValidationError):
                update_order_status(order.pk, status)
        self.book.refresh_from_db()
        self.assertEqual(self.book.stock, 6)

    def test_csv_report_exports_for_orders_inventory_and_sales(self) -> None:
        add_to_cart(self.customer, self.book.pk, quantity=2)
        order = place_order(
            self.customer,
            shipping_address="42 Archival Road, Pune 411001",
            payment_method=Order.PaymentMethod.UPI,
        )

        self.client.login(username="admin", password="Admin@12345")
        for report_type, expected_header in [
            ("orders", "Order ID"),
            ("inventory", "Availability"),
            ("sales", "Units Sold"),
        ]:
            res = self.client.get(
                reverse("dashboard:manage_report_export"),
                {"type": report_type},
            )
            self.assertEqual(res.status_code, 200)
            self.assertTrue(res["Content-Type"].startswith("text/csv"))
            self.assertIn(f"{report_type}-report.csv", res["Content-Disposition"])

            self.assertTrue(res.streaming)
            rows = list(csv.reader(StringIO(b"".join(res.streaming_content).decode("utf-8"))))
            self.assertGreaterEqual(len(rows), 2)
            self.assertIn(expected_header, rows[0])
            if report_type == "orders":
                self.assertTrue(any(str(order.pk) == row[0] for row in rows[1:]))
            else:
                self.assertTrue(any(self.book.title in row for row in rows[1:]))

        bad_res = self.client.get(reverse("dashboard:manage_report_export"), {"type": "unknown"})
        self.assertEqual(bad_res.status_code, 400)

    def test_notification_bell_unread_count_and_mark_all_read(self) -> None:
        add_to_cart(self.customer, self.book.pk, quantity=1)
        place_order(
            self.customer,
            shipping_address="42 Archival Road, Pune 411001",
            payment_method=Order.PaymentMethod.COD,
        )

        self.client.login(username="reader", password="Reader@12345")
        home_res = self.client.get(reverse("catalogue:home"))
        self.assertEqual(home_res.context["unread_notification_count"], 1)
        self.assertContains(home_res, "nav-notification-badge")

        tokens = _extract_tokens(home_res.content.decode("utf-8"))
        self.assertTrue(tokens)
        mark_res = self.client.post(
            reverse("dashboard:notifications_mark_read"),
            {"submission_token": tokens[0], "mark_all": "1"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(mark_res.status_code, 200)
        self.assertEqual(Notification.objects.filter(user=self.customer, is_read=False).count(), 0)
        self.assertIn("All notifications marked as read.", mark_res.headers.get("X-Toast-Message", ""))

        # Replays are rejected without touching later notifications
        replay_res = self.client.post(
            reverse("dashboard:notifications_mark_read"),
            {"submission_token": tokens[0], "mark_all": "1"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(replay_res.status_code, 409)

    def test_user_role_toggle_and_self_demotion_guard(self) -> None:
        self.client.login(username="admin", password="Admin@12345")
        users_html = self.client.get(reverse("dashboard:manage_users")).content.decode("utf-8")
        token = _extract_tokens(users_html)[0]

        promote_res = self.client.post(
            reverse("dashboard:manage_user_role", kwargs={"user_id": self.customer.pk}),
            {"submission_token": token, "role": User.Role.ADMIN},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(promote_res.status_code, 200)
        self.customer.refresh_from_db()
        self.assertTrue(self.customer.is_admin_role)

        # Self-demotion blocked at both service and HTTP layer
        with self.assertRaises(ValidationError):
            toggle_user_role(self.admin, self.admin.pk, User.Role.CUSTOMER)

        users_html_2 = self.client.get(reverse("dashboard:manage_users")).content.decode("utf-8")
        token_2 = _extract_tokens(users_html_2)[0]
        self_demote = self.client.post(
            reverse("dashboard:manage_user_role", kwargs={"user_id": self.admin.pk}),
            {"submission_token": token_2, "role": User.Role.CUSTOMER},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(self_demote.status_code, 409)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_admin_role)

    def test_navbar_signin_pill_and_login_register_cta(self) -> None:
        home_html = self.client.get(reverse("catalogue:home")).content.decode("utf-8")
        self.assertIn("nav-signin-pill", home_html)
        self.assertIn("Sign In", home_html)
        self.assertNotIn("nav-signup-btn", home_html)
        nav_match = re.search(r'<nav id="primary-nav".*?</nav>', home_html, flags=re.S)
        self.assertIsNotNone(nav_match)
        self.assertNotIn("Log In", nav_match.group(0))
        self.assertNotIn("Sign Up", nav_match.group(0))

        login_res = self.client.get(reverse("accounts:login"))
        self.assertContains(login_res, "New here? Create an account / Register")

    def test_admin_user_edit_delete_and_protection_guards(self) -> None:
        extra_user = User.objects.create_user(
            username="extra_reader",
            email="extra@booksystem.local",
            password="Reader@12345",
            first_name="Meera",
            last_name="Joshi",
            role=User.Role.CUSTOMER,
        )
        self.client.login(username="admin", password="Admin@12345")

        # Load inline edit partial via AJAX GET
        edit_get = self.client.get(
            reverse("dashboard:manage_user_edit", kwargs={"user_id": extra_user.pk}),
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(edit_get.status_code, 200)
        edit_token = _extract_tokens(edit_get.content.decode("utf-8"))[0]

        # Submit AJAX user edit
        edit_post = self.client.post(
            reverse("dashboard:manage_user_edit", kwargs={"user_id": extra_user.pk}),
            {
                "submission_token": edit_token,
                "first_name": "Meera",
                "last_name": "Desai",
                "email": "meera.desai@booksystem.local",
                "role": User.Role.ADMIN,
                "annual_reading_goal": "24",
                "is_active": "on",
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(edit_post.status_code, 200)
        extra_user.refresh_from_db()
        self.assertEqual(extra_user.last_name, "Desai")
        self.assertEqual(extra_user.email, "extra@booksystem.local")
        self.assertTrue(extra_user.is_admin_role)
        self.assertEqual(extra_user.annual_reading_goal, 24)

        # Self-deactivation and self-demotion via edit service blocked
        with self.assertRaises(ValidationError):
            update_user_from_admin(
                self.admin,
                self.admin.pk,
                {
                    "first_name": self.admin.first_name or "Archival",
                    "last_name": self.admin.last_name or "Admin",
                    "email": self.admin.email,
                    "role": User.Role.ADMIN,
                    "annual_reading_goal": 12,
                    "is_active": False,
                },
            )

        # Self-delete blocked at both service and HTTP layer
        with self.assertRaises(ValidationError):
            delete_user_from_admin(self.admin, self.admin.pk)

        users_html = self.client.get(reverse("dashboard:manage_users")).content.decode("utf-8")
        tokens = _extract_tokens(users_html)
        self_del_res = self.client.post(
            reverse("dashboard:manage_user_delete", kwargs={"user_id": self.admin.pk}),
            {"submission_token": tokens[0]},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(self_del_res.status_code, 409)
        self.assertTrue(User.objects.filter(pk=self.admin.pk).exists())

        # User with existing order cannot be deleted
        add_to_cart(self.customer, self.book.pk, quantity=1)
        place_order(
            self.customer,
            shipping_address="42 Archival Road, Pune 411001",
            payment_method=Order.PaymentMethod.COD,
        )
        with self.assertRaises(ValidationError):
            delete_user_from_admin(self.admin, self.customer.pk)

        # Delete extra_user cleanly via AJAX
        del_res = self.client.post(
            reverse("dashboard:manage_user_delete", kwargs={"user_id": extra_user.pk}),
            {"submission_token": form_token(users_html, reverse("dashboard:manage_user_delete", args=[extra_user.pk]))},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(del_res.status_code, 200)
        self.assertEqual(del_res.content.decode("utf-8"), "")
        self.assertIn("Deleted user", del_res.headers.get("X-Toast-Message", ""))
        self.assertFalse(User.objects.filter(pk=extra_user.pk).exists())

    def test_admin_book_form_cover_url_and_image_security_validation(self) -> None:
        from io import BytesIO
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        from apps.dashboard.forms import AdminBookForm
        from apps.dashboard.services import save_book_from_admin

        base_data = {
            "title": "Secure Systems Design",
            "author": self.book.author.pk,
            "genre": self.book.genre.pk,
            "publisher_name": "Archival Press",
            "isbn": "9780134093413",
            "price": "599.00",
            "stock": "10",
            "page_count": "250",
            "language": "English",
            "description": "Detailed guide to secure application engineering and validation.",
        }

        for bad_url in (
            "javascript:alert(1)",
            "data:text/html,<script>alert(1)</script>",
            "data:image/svg+xml;base64,PHN2Zz48c2NyaXB0PmFsZXJ0KDEpPC9zY3JpcHQ+PC9zdmc+",
            "ftp://example.com/cover.png",
        ):
            form = AdminBookForm(data={**base_data, "cover_url": bad_url})
            self.assertFalse(form.is_valid(), f"Expected cover_url {bad_url!r} to be rejected")
            self.assertIn("__all__", form.errors)

        gif_buf = BytesIO()
        Image.new("RGB", (10, 10)).save(gif_buf, format="GIF")
        gif_file = SimpleUploadedFile("cover.gif", gif_buf.getvalue(), content_type="image/gif")
        bad_fmt_form = AdminBookForm(data=base_data, files={"cover_image": gif_file})
        self.assertFalse(bad_fmt_form.is_valid())
        self.assertIn("cover_image", bad_fmt_form.errors)

        png_buf = BytesIO()
        Image.new("RGB", (10, 10)).save(png_buf, format="PNG")
        oversized = SimpleUploadedFile(
            "big.png",
            png_buf.getvalue() + b"0" * (2 * 1024 * 1024 + 10),
            content_type="image/png",
        )
        big_form = AdminBookForm(data=base_data, files={"cover_image": oversized})
        self.assertFalse(big_form.is_valid())
        self.assertIn("cover_image", big_form.errors)

        too_wide = BytesIO()
        Image.new("RGB", (5001, 1)).save(too_wide, format="PNG")
        for raw in (too_wide.getvalue(), b"invalid image", b"<svg/>"):
            with self.subTest(raw_length=len(raw)):
                uploaded = SimpleUploadedFile("cover.jpg", raw, content_type="image/jpeg")
                invalid = AdminBookForm(data=base_data, files={"cover_image": uploaded})
                self.assertIn("cover_image", invalid.errors)

        remote = AdminBookForm(data={**base_data, "cover_url": "https://example.com/cover.jpg"})
        self.assertFalse(remote.is_valid())
        image = SimpleUploadedFile("odd.png", png_buf.getvalue() + b"trailing data", content_type="image/png")
        valid_form = AdminBookForm(data=base_data, files={"cover_image": image})
        self.assertTrue(valid_form.is_valid(), valid_form.errors)
        normalized = valid_form.cleaned_data["cover_image"]
        self.assertTrue(normalized.name.endswith(".jpg"))
        self.assertNotIn(b"trailing data", normalized.read())
        fallback = AdminBookForm(data=base_data)
        self.assertTrue(fallback.is_valid(), fallback.errors)
        self.assertTrue(save_book_from_admin(fallback.cleaned_data).cover_url.startswith("data:image/svg+xml;base64,"))

    def test_security_regressions_last_admin_open_redirect_csv_and_overview_stars(self) -> None:
        from apps.dashboard.selectors import _safe_csv_cell

        with self.assertRaises(ValidationError):
            toggle_user_role(self.customer, self.admin.pk, User.Role.CUSTOMER)

        self.client.login(username="admin", password="Admin@12345")
        users_html = self.client.get(reverse("dashboard:manage_users")).content.decode("utf-8")
        token = _extract_tokens(users_html)[0]
        missing_res = self.client.post(
            reverse("dashboard:manage_user_role", kwargs={"user_id": 999999}),
            {"submission_token": token, "role": User.Role.CUSTOMER},
        )
        self.assertEqual(missing_res.status_code, 409)

        Notification.objects.create(user=self.admin, title="Test", message="Body")
        home_html = self.client.get(reverse("catalogue:home")).content.decode("utf-8")
        bell_token = _extract_tokens(home_html)[0]
        notif_res = self.client.post(
            reverse("dashboard:notifications_mark_read"),
            {"submission_token": bell_token, "mark_all": "1"},
            HTTP_REFERER="https://evil.example.com/steal",
        )
        self.assertRedirects(notif_res, reverse("catalogue:home"), fetch_redirect_response=False)

        for dangerous in ("=1+1", "+cmd", "-2+3", "@SUM(1,2)", "\t=1", "\r=1", "  -1+1"):
            self.assertTrue(_safe_csv_cell(dangerous).startswith("'"))

        overview_res = self.client.get(reverse("dashboard:manage_overview"))
        self.assertEqual(overview_res.status_code, 200)
        self.assertContains(overview_res, "star-icon--filled")

    def test_admin_genre_and_author_crud_with_book_assignment_guards(self) -> None:
        # Customer blocked from /manage/genres/ and /manage/authors/
        self.client.login(username="reader", password="Reader@12345")
        self.assertEqual(self.client.get(reverse("dashboard:manage_genres")).status_code, 403)
        self.assertEqual(self.client.get(reverse("dashboard:manage_authors")).status_code, 403)

        self.client.login(username="admin", password="Admin@12345")

        # Create, edit, and delete an unused Genre
        genres_html = self.client.get(reverse("dashboard:manage_genres")).content.decode("utf-8")
        g_token = _extract_tokens(genres_html)[0]
        create_g = self.client.post(
            reverse("dashboard:manage_genres"),
            {"submission_token": g_token, "name": "Historical Essays", "description": "Long-form essays."},
        )
        self.assertRedirects(create_g, reverse("dashboard:manage_genres"))
        new_genre = Genre.objects.get(name="Historical Essays")

        edit_g_page = self.client.get(
            reverse("dashboard:manage_genre_edit", kwargs={"genre_id": new_genre.pk}),
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        edit_g_token = _extract_tokens(edit_g_page.content.decode("utf-8"))[0]
        self.client.post(
            reverse("dashboard:manage_genre_edit", kwargs={"genre_id": new_genre.pk}),
            {"submission_token": edit_g_token, "name": "Modern Essays", "description": "Updated desc."},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        new_genre.refresh_from_db()
        self.assertEqual(new_genre.name, "Modern Essays")

        # Assigned genre cannot be deleted
        assigned_genre = self.book.genre
        g_page_2 = self.client.get(reverse("dashboard:manage_genres")).content.decode("utf-8")
        blocked_g_del = self.client.post(
            reverse("dashboard:manage_genre_delete", kwargs={"genre_id": assigned_genre.pk}),
            {"submission_token": form_token(g_page_2, reverse("dashboard:manage_genre_delete", args=[assigned_genre.pk]))},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(blocked_g_del.status_code, 422)
        self.assertTrue(Genre.objects.filter(pk=assigned_genre.pk).exists())

        # Unused genre deletes cleanly
        g_page_3 = self.client.get(reverse("dashboard:manage_genres")).content.decode("utf-8")
        del_g_url = reverse("dashboard:manage_genre_delete", kwargs={"genre_id": new_genre.pk})
        del_g_res = self.client.post(
            del_g_url,
            {"submission_token": form_token(g_page_3, reverse("dashboard:manage_genre_delete", args=[new_genre.pk]))},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(del_g_res.status_code, 200)
        self.assertFalse(Genre.objects.filter(pk=new_genre.pk).exists())

        # Create, edit, and delete guard for Author
        authors_html = self.client.get(reverse("dashboard:manage_authors")).content.decode("utf-8")
        a_token = _extract_tokens(authors_html)[0]
        create_a = self.client.post(
            reverse("dashboard:manage_authors"),
            {"submission_token": a_token, "name": "Vikram Seth", "bio": "Indian novelist and poet."},
        )
        self.assertRedirects(create_a, reverse("dashboard:manage_authors"))
        new_author = Author.objects.get(name="Vikram Seth")

        edit_a_page = self.client.get(
            reverse("dashboard:manage_author_edit", kwargs={"author_id": new_author.pk}),
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        edit_a_token = _extract_tokens(edit_a_page.content.decode("utf-8"))[0]
        self.client.post(
            reverse("dashboard:manage_author_edit", kwargs={"author_id": new_author.pk}),
            {"submission_token": edit_a_token, "name": "Vikram Seth II", "bio": "Updated bio."},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        new_author.refresh_from_db()
        self.assertEqual(new_author.name, "Vikram Seth II")

        assigned_author = self.book.author
        a_page_2 = self.client.get(reverse("dashboard:manage_authors")).content.decode("utf-8")
        blocked_a_del = self.client.post(
            reverse("dashboard:manage_author_delete", kwargs={"author_id": assigned_author.pk}),
            {"submission_token": form_token(a_page_2, reverse("dashboard:manage_author_delete", args=[assigned_author.pk]))},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(blocked_a_del.status_code, 422)
        self.assertTrue(Author.objects.filter(pk=assigned_author.pk).exists())

        a_page_3 = self.client.get(reverse("dashboard:manage_authors"), {"q": new_author.name}).content.decode("utf-8")
        del_a_res = self.client.post(
            reverse("dashboard:manage_author_delete", kwargs={"author_id": new_author.pk}),
            {"submission_token": form_token(a_page_3, reverse("dashboard:manage_author_delete", args=[new_author.pk]))},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(del_a_res.status_code, 200)
        self.assertFalse(Author.objects.filter(pk=new_author.pk).exists())

    def test_delivered_order_is_final(self):
        add_to_cart(self.customer, self.book.pk, quantity=2)
        order = place_order(self.customer, "42 Archival Road, Pune 411001", Order.PaymentMethod.COD)
        for status in (Order.Status.PROCESSING, Order.Status.SHIPPED, Order.Status.DELIVERED):
            update_order_status(order.pk, status)
        for status in Order.Status.values:
            with self.assertRaises(ValidationError):
                update_order_status(order.pk, status)
        self.book.refresh_from_db()
        self.assertEqual(self.book.stock, 4)
        self.assertEqual(Payment.objects.get(order=order).status, Payment.Status.SIMULATED)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("dashboard:manage_orders")), "Finalized")

    def test_admin_book_mrp_validation_and_promotions_crud(self) -> None:
        from datetime import timedelta
        from decimal import Decimal
        from django.utils import timezone
        from apps.dashboard.forms import AdminBookForm
        from apps.orders.models import Coupon, Offer, PromoDiscountType, PromoTargetSegment

        self.client.login(username="admin", password="Admin@12345")

        # AdminBookForm rejects MRP lower than Selling Price
        invalid_book_form = AdminBookForm(
            data={
                "title": "Test Edition",
                "author": self.book.author_id,
                "genre": self.book.genre_id,
                "isbn": "9789999999911",
                "price": "500.00",
                "mrp": "400.00",
                "stock": 5,
                "page_count": 200,
                "description": "Valid description with plenty of characters.",
            }
        )
        self.assertFalse(invalid_book_form.is_valid())
        self.assertIn("mrp", invalid_book_form.errors)

        promos_url = reverse("dashboard:manage_promotions")
        res = self.client.get(promos_url)
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, "WELCOME15")

        # Create Coupon via Admin Console
        now = timezone.localtime().replace(second=0, microsecond=0)
        create_coupon_res = self.client.post(
            reverse("dashboard:manage_coupon_create"),
            {
                "submission_token": form_token(res.content.decode(), reverse("dashboard:manage_coupon_create")),
                "coupon-code": "SPRING25",
                "coupon-description": "Spring 25% off",
                "coupon-visibility": Coupon.Visibility.PUBLIC,
                "coupon-target_segment": PromoTargetSegment.ALL_USERS,
                "coupon-discount_type": PromoDiscountType.PERCENTAGE,
                "coupon-discount_value": "25.00",
                "coupon-min_order_amount": "300.00",
                "coupon-per_user_limit": 1,
                "coupon-valid_from": now.strftime("%Y-%m-%dT%H:%M"),
                "coupon-valid_until": (now + timedelta(days=15)).strftime("%Y-%m-%dT%H:%M"),
                "coupon-is_active": "on",
            },
        )
        self.assertEqual(create_coupon_res.status_code, 302)
        spring = Coupon.objects.get(code="SPRING25")
        self.assertEqual(spring.discount_value, Decimal("25.00"))

        # Create Offer via Admin Console
        res_2 = self.client.get(promos_url).content.decode("utf-8")
        create_offer_res = self.client.post(
            reverse("dashboard:manage_offer_create"),
            {
                "submission_token": _extract_tokens(res_2)[0],
                "offer-title": "Weekend Archive Deal",
                "offer-badge_text": "₹50 OFF",
                "offer-scope": Offer.Scope.ALL_BOOKS,
                "offer-target_segment": PromoTargetSegment.ALL_USERS,
                "offer-discount_type": PromoDiscountType.FIXED,
                "offer-discount_value": "50.00",
                "offer-valid_from": now.strftime("%Y-%m-%dT%H:%M"),
                "offer-valid_until": (now + timedelta(days=5)).strftime("%Y-%m-%dT%H:%M"),
                "offer-is_active": "on",
            },
        )
        self.assertEqual(create_offer_res.status_code, 302)
        offer = Offer.objects.get(title="Weekend Archive Deal")

        # Toggle active & Delete Offer via AJAX
        res_3 = self.client.get(promos_url).content.decode("utf-8")
        toggle_res = self.client.post(
            reverse("dashboard:manage_offer_toggle", kwargs={"offer_id": offer.pk}),
            {"submission_token": form_token(res_3, reverse("dashboard:manage_offer_toggle", args=[offer.pk]))},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(toggle_res.status_code, 200)
        offer.refresh_from_db()
        self.assertFalse(offer.is_active)

        res_4 = self.client.get(promos_url).content.decode("utf-8")
        delete_res = self.client.post(
            reverse("dashboard:manage_offer_delete", kwargs={"offer_id": offer.pk}),
            {"submission_token": form_token(res_4, reverse("dashboard:manage_offer_delete", args=[offer.pk]))},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(delete_res.status_code, 200)
        self.assertFalse(Offer.objects.filter(pk=offer.pk).exists())
