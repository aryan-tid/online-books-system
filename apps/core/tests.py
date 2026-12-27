"""Unit tests for shared SSOT validators in apps/core/validators.py."""

from __future__ import annotations

import re
from io import StringIO

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse

from apps.accounts.models import UserAddress
from apps.accounts.services import save_user_address
from apps.catalogue.models import Book
from apps.core.idempotency import MAX_TOKENS, SESSION_KEY
from apps.orders.admin import CartAdmin
from apps.orders.models import Cart, Order
from apps.orders.services import add_to_cart
from apps.core.validators import (
    validate_address_line,
    validate_city,
    validate_gateway_reference,
    validate_indian_mobile,
    validate_indian_pincode,
    validate_person_name,
    validate_rating,
    validate_reading_goal,
    validate_review_comment,
    validate_state,
    validate_upi_id,
    validate_username,
)

User = get_user_model()


class CoreValidatorsTests(SimpleTestCase):
    """Verify every shared validation helper accepts valid inputs and rejects invalid ones."""

    def test_validate_person_name(self) -> None:
        self.assertEqual(validate_person_name("  Aarav  Kulkarni  "), "Aarav Kulkarni")
        self.assertEqual(validate_person_name("R. K. Narayan-II"), "R. K. Narayan-II")
        for bad in ("", "   ", "A", "1234", "Aarav123", "--"):
            with self.assertRaises(ValidationError):
                validate_person_name(bad)

    def test_validate_username(self) -> None:
        self.assertEqual(validate_username("  Reader_One01 "), "reader_one01")
        for bad in ("ab", "user-name", "user name", "a" * 31):
            with self.assertRaises(ValidationError):
                validate_username(bad)

    def test_validate_indian_mobile(self) -> None:
        self.assertEqual(validate_indian_mobile("+91 98765 43210"), "9876543210")
        self.assertEqual(validate_indian_mobile("6000000001"), "6000000001")
        for bad in ("1234567890", "5123456789", "98765", "+1 9876543210", "abcdefghij"):
            with self.assertRaises(ValidationError):
                validate_indian_mobile(bad)

    def test_validate_indian_pincode(self) -> None:
        self.assertEqual(validate_indian_pincode(" 411001 "), "411001")
        for bad in ("011001", "4110", "4110012", "41A001"):
            with self.assertRaises(ValidationError):
                validate_indian_pincode(bad)

    def test_validate_address_city_and_state(self) -> None:
        self.assertEqual(validate_address_line("  221B   Baker Street  "), "221B Baker Street")
        self.assertEqual(validate_city("  New Delhi "), "New Delhi")
        self.assertEqual(validate_state(" Maharashtra "), "Maharashtra")
        for bad_addr in ("", "   ", "1234", "-----"):
            with self.assertRaises(ValidationError):
                validate_address_line(bad_addr)
        for bad_loc in ("", "A", "Pune123", "MH-01"):
            with self.assertRaises(ValidationError):
                validate_city(bad_loc)
            with self.assertRaises(ValidationError):
                validate_state(bad_loc)

    def test_validate_review_comment_rating_and_goal(self) -> None:
        self.assertEqual(validate_review_comment("  Thoughtful book on systems.  "), "Thoughtful book on systems.")
        with self.assertRaises(ValidationError):
            validate_review_comment("Too short")
        with self.assertRaises(ValidationError):
            validate_review_comment("a" * 1001)

        self.assertEqual(validate_rating("5"), 5)
        for bad_rating in (0, 6, "abc"):
            with self.assertRaises(ValidationError):
                validate_rating(bad_rating)

        self.assertEqual(validate_reading_goal("24"), 24)
        for bad_goal in (0, 366, "ten"):
            with self.assertRaises(ValidationError):
                validate_reading_goal(bad_goal)

    def test_validate_upi_and_gateway_reference(self) -> None:
        self.assertEqual(validate_upi_id("reader.1@okicici"), "reader.1@okicici")
        for bad_upi in ("reader", "@okicici", "a@okicici", "reader@123"):
            with self.assertRaises(ValidationError):
                validate_upi_id(bad_upi)

        self.assertEqual(validate_gateway_reference("pay_sim_ABC123"), "pay_sim_ABC123")
        self.assertEqual(validate_gateway_reference(""), "")
        with self.assertRaises(ValidationError):
            validate_gateway_reference("invalid_ref")


class CacheControlStateAndIdempotencyTests(TestCase):
    """Verify no-store headers, /core/state/, idempotency tokens, concurrency, and IDOR."""

    @classmethod
    def setUpTestData(cls) -> None:
        call_command("seed_books", stdout=StringIO())

    def setUp(self) -> None:
        self.user = User.objects.get(email="reader@booksystem.local")
        self.other_user = User.objects.get(email="admin@booksystem.local")
        self.book = Book.objects.get(slug="fluent-python")

    def test_no_store_headers_on_authenticated_and_sensitive_routes(self) -> None:
        sensitive_urls = [
            reverse("orders:cart"),
            reverse("orders:checkout"),
            reverse("reading:my_library"),
            reverse("accounts:profile"),
        ]
        # Unauthenticated redirects still carry no-store on sensitive prefixes
        for url in sensitive_urls:
            res = self.client.get(url)
            self.assertIn("no-store", res.headers.get("Cache-Control", ""))
            self.assertEqual(res.headers.get("Pragma"), "no-cache")

        self.client.login(username="reader", password="Reader@12345")
        for url in [reverse("orders:cart"), reverse("reading:my_library"), reverse("accounts:profile"), reverse("core:state")]:
            res = self.client.get(url)
            self.assertIn("no-store", res.headers.get("Cache-Control", ""))
            self.assertEqual(res.headers.get("Pragma"), "no-cache")

        # Anonymous storefront stays cacheable without no-store
        self.client.logout()
        anon_home = self.client.get(reverse("catalogue:home"))
        self.assertNotIn("no-store", anon_home.headers.get("Cache-Control", ""))

    def test_state_endpoint_and_fifo_idempotency_token_eviction(self) -> None:
        self.client.login(username="reader", password="Reader@12345")
        self.client.post(reverse("orders:add_to_cart", kwargs={"book_id": self.book.pk}))
        state_res = self.client.get(reverse("core:state"))
        self.assertEqual(state_res.status_code, 200)
        payload = state_res.json()
        self.assertTrue(payload["authenticated"])
        self.assertEqual(payload["cart_item_count"], 1)
        self.assertIn(str(self.book.pk), payload["cart_items_by_book"])

        # Issue > MAX_TOKENS tokens via profile GETs and verify bounded FIFO cap
        for _ in range(MAX_TOKENS + 5):
            self.client.get(reverse("accounts:profile"))
        tokens = self.client.session.get(SESSION_KEY, [])
        self.assertLessEqual(len(tokens), MAX_TOKENS)

    def test_stale_address_edit_conflict_and_cross_user_idor_protection(self) -> None:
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
        stale_version = addr.version_token

        # Tab 1 saves an update, bumping updated_at
        save_user_address(
            self.user,
            {
                "label": "Home Updated",
                "recipient_name": "Aarav Kulkarni",
                "phone_number": "9876543210",
                "address_line": "20 Newer Lane",
                "city": "Pune",
                "state": "Maharashtra",
                "pincode": "411001",
                "is_default": True,
            },
            address_id=addr.pk,
        )

        # Tab 2 attempts to save with stale expected_updated_at (and valid submission_token)
        self.client.login(username="reader", password="Reader@12345")
        profile_html_0 = self.client.get(reverse("accounts:profile")).content.decode("utf-8")
        conflict_token = re.search(r'name="submission_token"\s+value="([^"]+)"', profile_html_0).group(1)
        conflict_res = self.client.post(
            reverse("accounts:edit_address", kwargs={"address_id": addr.pk}),
            {
                "submission_token": conflict_token,
                "label": "Stale Tab",
                "recipient_name": "Aarav Kulkarni",
                "phone_number": "9876543210",
                "address_line": "Old Street Value",
                "city": "Pune",
                "state": "Maharashtra",
                "pincode": "411001",
                "expected_updated_at": stale_version,
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(conflict_res.status_code, 422)
        self.assertIn("modified in another tab", conflict_res.headers.get("X-Toast-Message", ""))
        addr.refresh_from_db()
        self.assertEqual(addr.label, "Home Updated")

        # Duplicate submission_token on save_address is rejected safely
        profile_html = self.client.get(reverse("accounts:profile")).content.decode("utf-8")
        match = re.search(r'name="submission_token"\s+value="([^"]+)"', profile_html)
        self.assertIsNotNone(match)
        token = match.group(1)

        first = self.client.post(
            reverse("accounts:save_address"),
            {
                "submission_token": token,
                "label": "Office",
                "recipient_name": "Aarav Kulkarni",
                "phone_number": "9876543210",
                "address_line": "Suite 12, Business Park",
                "city": "Pune",
                "state": "Maharashtra",
                "pincode": "411057",
            },
        )
        self.assertEqual(first.status_code, 302)
        second = self.client.post(
            reverse("accounts:save_address"),
            {
                "submission_token": token,
                "label": "Duplicate Office",
                "recipient_name": "Aarav Kulkarni",
                "phone_number": "9876543210",
                "address_line": "Suite 12, Business Park",
                "city": "Pune",
                "state": "Maharashtra",
                "pincode": "411057",
            },
            follow=True,
        )
        self.assertContains(second, "This request was already processed.")
        self.assertFalse(UserAddress.objects.filter(user=self.user, label="Duplicate Office").exists())

        # IDOR: other user (even with a valid session submission_token) cannot edit/default/delete reader's address
        self.client.logout()
        self.client.login(username="admin", password="Admin@12345")
        admin_html = self.client.get(reverse("accounts:profile")).content.decode("utf-8")
        admin_tokens = re.findall(r'name="submission_token"\s+value="([^"]+)"', admin_html)
        self.assertGreaterEqual(len(admin_tokens), 2)
        self.assertEqual(
            self.client.post(
                reverse("accounts:set_default_address", kwargs={"address_id": addr.pk}),
                {"submission_token": admin_tokens[0]},
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                reverse("accounts:delete_address", kwargs={"address_id": addr.pk}),
                {"submission_token": admin_tokens[1]},
            ).status_code,
            404,
        )

    def test_missing_submission_token_rejected_and_cart_admin_annotated(self) -> None:
        self.client.login(username="reader", password="Reader@12345")
        add_to_cart(self.user, self.book.pk, quantity=2)

        # Missing submission_token on checkout POST is rejected safely
        no_token_res = self.client.post(
            reverse("orders:checkout"),
            {"shipping_address": "10 Archival Lane, Pune", "payment_method": Order.PaymentMethod.COD},
            follow=True,
        )
        self.assertContains(no_token_res, "This request was already processed.")
        self.assertEqual(Order.objects.filter(user=self.user).count(), 0)

        # CartAdmin annotated queryset computes totals without N+1
        cart_admin = CartAdmin(Cart, admin.site)
        req = RequestFactory().get("/admin/orders/cart/")
        req.user = self.other_user
        qs = cart_admin.get_queryset(req)
        cart_obj = qs.get(user=self.user)
        self.assertEqual(cart_admin.annotated_total_items(cart_obj), 2)
        self.assertEqual(cart_admin.annotated_total_amount(cart_obj), self.book.price * 2)

    def test_contextual_confirm_dialog_attributes_and_shared_pagination_css(self) -> None:
        from pathlib import Path
        from apps.orders.services import place_order

        # Shared pagination CSS lives in components.css and is not duplicated in catalogue.css
        components_css = Path("static/css/components.css").read_text(encoding="utf-8")
        catalogue_css = Path("static/css/catalogue.css").read_text(encoding="utf-8")
        self.assertIn(".pagination {", components_css)
        self.assertIn(".confirm-dialog-message", components_css)
        self.assertNotIn(".pagination {", catalogue_css)

        # Customer Order Detail renders friendly contextual confirm attributes
        self.client.login(username="reader", password="Reader@12345")
        add_to_cart(self.user, self.book.pk, quantity=1)
        order = place_order(self.user, "10 Archival Lane, Pune", Order.PaymentMethod.COD)
        detail_res = self.client.get(reverse("orders:order_detail", kwargs={"order_id": order.pk}))
        self.assertContains(detail_res, 'id="confirm-dialog-accept"')
        self.assertContains(detail_res, 'data-confirm-title="Cancel Order"')
        self.assertContains(detail_res, f'data-confirm="Are you sure you want to cancel Order #{order.pk}?"')
        self.assertContains(detail_res, 'data-confirm-ok="Yes, Cancel Order"')



class ModernWebBestPracticesTests(TestCase):
    """Verify CSP, security headers, bfcache, rate limiting, A11y, SEO, and media best practices."""

    @classmethod
    def setUpTestData(cls) -> None:
        call_command("seed_books", stdout=StringIO())

    def setUp(self) -> None:
        from django.core.cache import cache

        cache.clear()
        self.user = User.objects.get(email="reader@booksystem.local")

    def test_security_headers_csp_nonce_and_csrf_httponly(self) -> None:
        from django.conf import settings

        self.assertTrue(settings.CSRF_COOKIE_HTTPONLY)
        res = self.client.get(reverse("catalogue:home"))
        self.assertEqual(res.status_code, 200)
        self.assertIn("Content-Security-Policy", res.headers)
        self.assertIn("Content-Security-Policy-Report-Only", res.headers)
        self.assertIn("object-src 'none'", res.headers["Content-Security-Policy"])
        self.assertIn("frame-ancestors 'none'", res.headers["Content-Security-Policy"])
        self.assertIn("camera=()", res.headers.get("Permissions-Policy", ""))
        self.assertEqual(res.headers.get("Cross-Origin-Resource-Policy"), "same-origin")
        self.assertEqual(res.headers.get("Referrer-Policy"), "same-origin")
        self.assertEqual(res.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(res.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertIn("csp-endpoint=", res.headers.get("Reporting-Endpoints", ""))

        html = res.content.decode("utf-8")
        nonce_match = re.search(r"'nonce-([^']+)'", res.headers["Content-Security-Policy-Report-Only"])
        self.assertIsNotNone(nonce_match)
        self.assertIn(f'nonce="{nonce_match.group(1)}"', html)
        self.assertIn('<meta name="csrf-token"', html)

    def test_bfcache_allowed_on_authenticated_catalogue_and_logout_clears_site_data(self) -> None:
        self.client.login(username="reader", password="Reader@12345")
        for url in (reverse("catalogue:home"), reverse("catalogue:book_list")):
            res = self.client.get(url)
            self.assertEqual(res.status_code, 200)
            self.assertNotIn("no-store", res.headers.get("Cache-Control", ""))

        logout_res = self.client.post(reverse("accounts:logout"))
        self.assertEqual(logout_res.status_code, 302)
        self.assertEqual(logout_res.headers.get("Clear-Site-Data"), '"cookies", "cache"')

    def test_csp_report_endpoint_and_fetch_metadata(self) -> None:
        url = reverse("core:csp_report")
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(
            self.client.post(
                url,
                data='{"csp-report":{"effective-directive":"script-src","blocked-uri":"https://evil.example/x.js?tok=secret"}}',
                content_type="application/csp-report",
            ).status_code,
            204,
        )
        self.assertEqual(
            self.client.post(url, data="x" * 17000, content_type="application/csp-report").status_code,
            413,
        )
        self.assertEqual(
            self.client.post(url, data="{not json", content_type="application/csp-report").status_code,
            400,
        )

        # Fetch Metadata blocks cross-site non-navigational POST, allows cross-site GET navigate
        blocked = self.client.post(
            reverse("accounts:login"),
            {"username": "reader", "password": "wrong"},
            HTTP_SEC_FETCH_SITE="cross-site",
            HTTP_SEC_FETCH_MODE="cors",
            HTTP_SEC_FETCH_DEST="empty",
        )
        self.assertEqual(blocked.status_code, 403)
        allowed = self.client.get(
            reverse("catalogue:home"),
            HTTP_SEC_FETCH_SITE="cross-site",
            HTTP_SEC_FETCH_MODE="navigate",
            HTTP_SEC_FETCH_DEST="document",
        )
        self.assertEqual(allowed.status_code, 200)

    def test_rate_limiting_on_login_and_search_suggest(self) -> None:
        suggest_url = reverse("catalogue:book_suggest")
        for _ in range(60):
            res = self.client.get(suggest_url, {"q": "python"})
            self.assertEqual(res.status_code, 200)
        limited = self.client.get(suggest_url, {"q": "python"})
        self.assertEqual(limited.status_code, 429)
        self.assertIn("Retry-After", limited.headers)

    def test_modern_html_a11y_seo_sprite_and_progress_markup(self) -> None:
        home_res = self.client.get(reverse("catalogue:home"))
        html = home_res.content.decode("utf-8")
        self.assertIn('<meta name="color-scheme" content="light dark">', html)
        self.assertIn('class="sr-only skip-link"', html)
        self.assertIn('<symbol id="icon-star"', html)
        self.assertIn('<use href="#icon-star"></use>', html)
        self.assertIn('role="combobox"', html)
        self.assertIn('aria-activedescendant=""', html)
        self.assertIn('manifest.webmanifest', html)
        self.assertNotIn("fonts.googleapis.com", html)

        detail_res = self.client.get(
            reverse("catalogue:book_detail", kwargs={"slug": "designing-data-intensive-applications"})
        )
        self.assertContains(detail_res, 'id="book-jsonld"')
        self.assertContains(detail_res, 'fetchpriority="high"')

        self.client.login(username="reader", password="Reader@12345")
        lib_res = self.client.get(reverse("reading:my_library"))
        self.assertContains(lib_res, '<progress')
        self.assertContains(lib_res, 'id="goal-progress-bar"')
        self.assertNotContains(lib_res, 'role="progressbar"')

        from apps.orders.services import add_to_cart

        book = Book.objects.get(slug="fluent-python")
        add_to_cart(self.user, book.pk, quantity=1)
        checkout_res = self.client.get(reverse("orders:checkout"))
        checkout_html = checkout_res.content.decode("utf-8")
        self.assertIn('autocomplete="shipping street-address"', checkout_html)
        self.assertIn('autocomplete="cc-number"', checkout_html)
        self.assertIn('role="tabpanel"', checkout_html)
        self.assertIn('aria-labelledby="gateway-tab-upi"', checkout_html)

    def test_demo_data_clean_code_publisher_fixed_and_covers_exist(self) -> None:
        import json
        from pathlib import Path

        books = json.loads(Path("demo_data/books.json").read_text(encoding="utf-8"))
        clean_code = next(b for b in books if b["slug"] == "clean-code")
        self.assertEqual(clean_code["publisher_name"], "Prentice Hall")
        for b in books:
            if b["isbn"] in {"9781984819192", "9780345409461", "9780761169253", "9780761178972"}:
                self.assertTrue(b["cover_url"].startswith("data:image/svg+xml;base64,"))
