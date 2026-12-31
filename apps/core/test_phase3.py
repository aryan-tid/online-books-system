"""Phase 3 regression tests: pricing parity, SQL recommendations, scoped state, promos, static hashing, TT."""

from __future__ import annotations

import csv
import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.staticfiles.storage import ManifestStaticFilesStorage
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from apps.catalogue.models import Author, Book, Genre, Review
from apps.catalogue.selectors import get_personalized_recommendations, get_storefront_home_context
from apps.dashboard.forms import AdminCouponForm, AdminOfferForm
from apps.dashboard.selectors import build_csv_report, get_admin_promotions_context
from apps.dashboard.services import save_coupon_from_admin, save_offer_from_admin
from apps.orders.models import CartItem, Coupon, Offer, Order, PromoDiscountType, PromoTargetSegment
from apps.orders.selectors import (
    _get_user_promo_eligibility_context,
    calculate_cart_summary,
    compute_order_quote,
    get_active_offers_for_user,
    get_checkout_context,
)
from apps.orders.services import add_to_cart, place_order
from apps.reading.models import ReadingList, Wishlist

User = get_user_model()


class PricingAndQuoteParityTests(TestCase):
    """Ensure compute_order_quote runs zero queries and governs cart, checkout, and orders identically."""

    @classmethod
    def setUpTestData(cls) -> None:
        call_command("seed_books", stdout=StringIO())

    def setUp(self) -> None:
        self.reader = User.objects.get(username="reader")
        self.other = User.objects.get(username="admin")
        self.genre = Genre.objects.first()
        self.author = Author.objects.first()
        self.book = Book.objects.create(
            title="Boundary Edition",
            slug="boundary-edition",
            author=self.author,
            genre=self.genre,
            isbn="9790000000011",
            price=Decimal("500.00"),
            stock=10,
        )
        self.now = timezone.now()

    def test_compute_order_quote_executes_zero_queries_and_matches_delivery_thresholds(self) -> None:
        add_to_cart(self.reader, self.book.pk, quantity=1)
        items = list(CartItem.objects.filter(cart__user=self.reader).select_related("book"))
        user_ctx = _get_user_promo_eligibility_context(self.reader)
        active_offers = get_active_offers_for_user(self.reader, user_ctx=user_ctx)

        for discount, expected_fee, expected_total in (
            (Decimal("1.01"), Decimal("49.00"), Decimal("547.99")),   # net 498.99
            (Decimal("1.00"), Decimal("0.00"), Decimal("499.00")),    # net 499.00
            (Decimal("0.99"), Decimal("0.00"), Decimal("499.01")),    # net 499.01
            (Decimal("500.00"), Decimal("0.00"), Decimal("0.00")),    # zero merchandise
        ):
            coupon = Coupon(
                code=f"BOUND{int(discount * 100)}",
                description="Boundary test",
                discount_type=PromoDiscountType.FIXED,
                discount_value=discount,
                valid_from=self.now - timedelta(days=1),
                valid_until=self.now + timedelta(days=1),
                target_segment=PromoTargetSegment.ALL_USERS,
                per_user_limit=5,
                is_active=True,
            )
            with self.subTest(discount=str(discount)):
                with CaptureQueriesContext(connection) as ctx:
                    quote = compute_order_quote(
                        items=items,
                        active_offers=active_offers,
                        user_ctx=user_ctx,
                        coupon=coupon,
                        now=self.now,
                    )
                self.assertEqual(len(ctx), 0)
                self.assertEqual(quote.delivery_fee, expected_fee)
                self.assertEqual(quote.total_amount, expected_total)

    def test_tied_offers_percentage_cap_and_restricted_coupon_match_order(self) -> None:
        Offer.objects.create(
            title="Ten Percent A",
            badge_text="10% A",
            discount_type=PromoDiscountType.PERCENTAGE,
            discount_value=Decimal("10.00"),
            valid_from=self.now - timedelta(days=1),
            valid_until=self.now + timedelta(days=1),
        )
        Offer.objects.create(
            title="Fifty Off Tie",
            badge_text="50 OFF",
            discount_type=PromoDiscountType.FIXED,
            discount_value=Decimal("50.00"),
            valid_from=self.now - timedelta(days=1),
            valid_until=self.now + timedelta(days=1),
        )
        capped = Coupon.objects.create(
            code="CAPPED20",
            description="20% capped at 40",
            discount_type=PromoDiscountType.PERCENTAGE,
            discount_value=Decimal("20.00"),
            max_discount_amount=Decimal("40.00"),
            target_segment=PromoTargetSegment.SPECIFIC_USERS,
            valid_from=self.now - timedelta(days=1),
            valid_until=self.now + timedelta(days=1),
        )
        capped.allowed_users.add(self.reader)

        add_to_cart(self.reader, self.book.pk, quantity=1)
        cart_summary = calculate_cart_summary(self.reader, coupon_code="CAPPED20")
        checkout_ctx = get_checkout_context(self.reader, coupon_code="CAPPED20")
        order = place_order(
            self.reader,
            "12 Archival Lane, Pune",
            Order.PaymentMethod.CARD,
            coupon_code="CAPPED20",
            quote=checkout_ctx["quote"],
        )
        self.assertEqual(cart_summary["subtotal_amount"], Decimal("450.00"))
        self.assertEqual(cart_summary["discount_amount"], Decimal("40.00"))
        self.assertEqual(cart_summary["delivery_fee"], Decimal("49.00"))
        self.assertEqual(cart_summary["total_amount"], Decimal("459.00"))
        self.assertEqual(order.total_amount, cart_summary["total_amount"])
        self.assertEqual(order.payment.amount, cart_summary["total_amount"])

        # Restricted coupon denied for another user
        add_to_cart(self.other, self.book.pk, quantity=1)
        denied = calculate_cart_summary(self.other, coupon_code="CAPPED20")
        self.assertEqual(denied["coupon_error"], "This promo code is not eligible for your account.")

    def test_checkout_page_omits_payment_js_on_non_checkout_routes(self) -> None:
        self.client.force_login(self.reader)
        home_html = self.client.get(reverse("catalogue:home")).content.decode()
        self.assertNotIn("checkout.js", home_html)
        self.assertNotIn("checkout.css", home_html)

        add_to_cart(self.reader, self.book.pk, quantity=1)
        checkout_html = self.client.get(reverse("orders:checkout")).content.decode()
        self.assertIn("checkout.js", checkout_html)
        self.assertIn("checkout.css", checkout_html)


class RecommendationsAndScopedStateTests(TestCase):
    """Verify SQL-ranked recommendations and scoped /core/state/ payloads."""

    @classmethod
    def setUpTestData(cls) -> None:
        call_command("seed_books", stdout=StringIO())

    def setUp(self) -> None:
        self.reader = User.objects.get(username="reader")
        self.programming = Genre.objects.get(slug="programming")
        self.fiction = Genre.objects.get(slug="fiction")
        self.books = list(Book.objects.order_by("pk"))

    def test_sql_recommendations_respect_exclusions_weights_and_precedence(self) -> None:
        self.reader.favorite_genres.set([self.programming])
        prog_book = Book.objects.filter(genre=self.programming).first()
        fic_book = Book.objects.filter(genre=self.fiction).first()
        Review.objects.create(user=self.reader, book=fic_book, rating=5, comment="Loved every chapter.")
        ReadingList.objects.create(user=self.reader, book=prog_book, status=ReadingList.Status.READING)
        Wishlist.objects.create(user=self.reader, book=self.books[0])

        with CaptureQueriesContext(connection) as ctx:
            recs = get_personalized_recommendations(self.reader, limit=4)
        self.assertEqual(len(ctx), 1)
        self.assertEqual(len(recs), 4)
        self.assertNotIn(prog_book.pk, [b.pk for b in recs])
        self.assertEqual(recs[0].genre_id, self.programming.pk)
        self.assertIn("Matches your favorite genre: Programming", recs[0].recommendation_reason)

    def test_home_reuses_single_active_offer_query(self) -> None:
        self.client.force_login(self.reader)
        with CaptureQueriesContext(connection) as ctx:
            get_storefront_home_context(user=self.reader)
        offer_reads = [q["sql"] for q in ctx if 'FROM "orders_offer"' in q["sql"]]
        self.assertEqual(len(offer_reads), 1)

    def test_state_view_scopes_per_book_maps_while_keeping_full_badge_count(self) -> None:
        add_to_cart(self.reader, self.books[0].pk, quantity=2)
        add_to_cart(self.reader, self.books[1].pk, quantity=1)
        Wishlist.objects.create(user=self.reader, book=self.books[0])
        Wishlist.objects.create(user=self.reader, book=self.books[1])

        self.client.force_login(self.reader)
        scoped = self.client.get(reverse("core:state"), {"book_ids": str(self.books[0].pk)}).json()
        self.assertEqual(scoped["cart_item_count"], 3)
        self.assertEqual(list(scoped["cart_items_by_book"].keys()), [str(self.books[0].pk)])
        self.assertEqual(scoped["wishlisted_ids"], [self.books[0].pk])


class AdminPromoScalingAndStreamingCsvTests(TestCase):
    """Verify promo pagination, bounded user picker search, and shared promo validators."""

    @classmethod
    def setUpTestData(cls) -> None:
        call_command("seed_books", stdout=StringIO())

    def setUp(self) -> None:
        cache.clear()
        self.addCleanup(cache.clear)
        self.admin = User.objects.get(username="admin")
        self.reader = User.objects.get(username="reader")
        now = timezone.now()
        self.base_offer_count = Offer.objects.count()
        self.base_coupon_count = Coupon.objects.count()
        Offer.objects.bulk_create([
            Offer(
                title=f"Promo Offer {i:02d}",
                badge_text="5% OFF",
                discount_type=PromoDiscountType.PERCENTAGE,
                discount_value=Decimal("5.00"),
                valid_from=now - timedelta(days=1),
                valid_until=now + timedelta(days=5),
            )
            for i in range(16)
        ])
        Coupon.objects.bulk_create([
            Coupon(
                code=f"PROMO{i:02d}",
                description=f"Coupon {i:02d}",
                discount_type=PromoDiscountType.FIXED,
                discount_value=Decimal("10.00"),
                valid_from=now - timedelta(days=1),
                valid_until=now + timedelta(days=5),
            )
            for i in range(16)
        ])

    def test_promotions_page_independently_and_forms_do_not_dump_all_users(self) -> None:
        ctx = get_admin_promotions_context(offer_page=2, coupon_page=1)
        self.assertEqual(len(ctx["offers"]), (self.base_offer_count + 16) - 12)
        self.assertEqual(ctx["coupons_page_obj"].paginator.count, self.base_coupon_count + 16)
        self.assertEqual(len(ctx["coupons"]), 12)
        self.assertEqual(AdminOfferForm().fields["allowed_users"].queryset.count(), 0)
        self.assertEqual(AdminCouponForm().fields["allowed_users"].queryset.count(), 0)

        self.client.force_login(self.reader)
        search_url = reverse("dashboard:manage_promo_user_search")
        self.assertEqual(self.client.get(search_url, {"q": "read"}).status_code, 403)

        self.client.force_login(self.admin)
        res = self.client.get(search_url, {"q": "read"})
        self.assertEqual(res.status_code, 200)
        payload = res.json()
        self.assertTrue(any(u["username"] == "reader" for u in payload["results"]))
        self.assertNotIn("password", payload["results"][0])

    def test_shared_promo_service_validation_returns_field_errors(self) -> None:
        now = timezone.now()
        with self.assertRaises(ValidationError) as offer_err:
            save_offer_from_admin({
                "title": "Bad",
                "badge_text": "Bad",
                "scope": Offer.Scope.GENRE,
                "target_segment": PromoTargetSegment.SPECIFIC_USERS,
                "discount_type": PromoDiscountType.PERCENTAGE,
                "discount_value": Decimal("150.00"),
                "valid_from": now,
                "valid_until": now - timedelta(days=1),
                "allowed_users": [],
            })
        self.assertIn("discount_value", offer_err.exception.message_dict)
        self.assertIn("valid_until", offer_err.exception.message_dict)
        self.assertIn("allowed_users", offer_err.exception.message_dict)
        self.assertIn("genre", offer_err.exception.message_dict)

        with self.assertRaises(ValidationError) as coupon_err:
            save_coupon_from_admin({
                "code": "X",
                "description": "Bad",
                "visibility": Coupon.Visibility.PUBLIC,
                "target_segment": PromoTargetSegment.ALL_USERS,
                "discount_type": PromoDiscountType.FIXED,
                "discount_value": Decimal("10.00"),
                "min_order_amount": Decimal("-5.00"),
                "valid_from": now,
                "valid_until": now + timedelta(days=1),
            })
        self.assertIn("code", coupon_err.exception.message_dict)
        self.assertIn("min_order_amount", coupon_err.exception.message_dict)

    def test_streaming_csv_preserves_escaping_and_rejects_invalid_type_before_headers(self) -> None:
        Book.objects.filter(pk=Book.objects.first().pk).update(title="=HYPERLINK('http://bad')")
        self.client.force_login(self.admin)
        bad = self.client.get(reverse("dashboard:manage_report_export"), {"type": "invalid"})
        self.assertEqual(bad.status_code, 400)
        self.assertFalse(bad.streaming)

        res = self.client.get(reverse("dashboard:manage_report_export"), {"type": "inventory"})
        self.assertTrue(res.streaming)
        self.assertEqual(res["X-Content-Type-Options"], "nosniff")
        body = b"".join(res.streaming_content).decode("utf-8")
        rows = list(csv.reader(StringIO(body)))
        self.assertTrue(any(r[1].startswith("'=HYPERLINK") for r in rows[1:]))
        filename, _headers, row_iter = build_csv_report("orders")
        self.assertEqual(filename, "archival-books-orders-report.csv")
        self.assertFalse(isinstance(row_iter, list))


class CoverStorageAndTrustedTypesTests(TestCase):
    """Verify ManifestStaticFilesStorage hashes cover formats independently and TT stays toggleable."""

    def test_cover_variants_resolve_separate_manifest_hashes(self) -> None:
        isbn = "9781111111111"
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            src_covers = root / "static" / "images" / "covers"
            src_covers.mkdir(parents=True)
            (src_covers / f"{isbn}.jpg").write_bytes(b"jpg-bytes-v1")
            (src_covers / f"{isbn}.webp").write_bytes(b"webp-bytes-v1")
            (src_covers / f"{isbn}.avif").write_bytes(b"avif-bytes-v1")
            static_root = root / "collected"

            with override_settings(
                BASE_DIR=root,
                STATICFILES_DIRS=[root / "static"],
                STATIC_ROOT=static_root,
                DEBUG=False,
                STORAGES={
                    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
                    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.ManifestStaticFilesStorage"},
                },
            ):
                call_command("collectstatic", interactive=False, verbosity=0)
                storage = ManifestStaticFilesStorage()
                book = Book(title="Cover Test", cover_url=f"/static/images/covers/{isbn}.jpg")
                with patch("apps.catalogue.models.staticfiles_storage", storage):
                    jpg_url = book.display_cover
                    webp_url = book.display_cover_webp
                    avif_url = book.display_cover_avif
                self.assertRegex(jpg_url, rf"/static/images/covers/{isbn}\.[a-f0-9]{{12}}\.jpg")
                self.assertRegex(webp_url, rf"/static/images/covers/{isbn}\.[a-f0-9]{{12}}\.webp")
                self.assertRegex(avif_url, rf"/static/images/covers/{isbn}\.[a-f0-9]{{12}}\.avif")
                hashes = {Path(u).name.split(".")[1] for u in (jpg_url, webp_url, avif_url)}
                self.assertEqual(len(hashes), 3)

                # Missing derivative returns empty string cleanly
                (src_covers / f"{isbn}.avif").unlink()
                with patch("apps.catalogue.models.staticfiles_storage", storage):
                    self.assertEqual(book.display_cover_avif, "")

                # Replacing content produces a fresh hash on next collectstatic
                (src_covers / f"{isbn}.jpg").write_bytes(b"jpg-bytes-v2-changed")
                call_command("collectstatic", interactive=False, verbosity=0)
                storage_v2 = ManifestStaticFilesStorage()
                with patch("apps.catalogue.models.staticfiles_storage", storage_v2):
                    self.assertNotEqual(book.display_cover, jpg_url)

                # SVG fallback leaves variants empty
                svg_book = Book(title="SVG", cover_url="data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=")
                self.assertEqual(svg_book.display_cover_webp, "")
                self.assertEqual(svg_book.display_cover_avif, "")
            shutil.rmtree(static_root, ignore_errors=True)

    def test_hero_prioritizes_only_first_cover_and_trusted_types_default_report_only(self) -> None:
        call_command("seed_books", stdout=StringIO())
        res = self.client.get(reverse("catalogue:home"))
        html = res.content.decode("utf-8")
        self.assertEqual(html.count('fetchpriority="high"'), 1)
        self.assertIn("Content-Security-Policy-Report-Only", res.headers)
        self.assertIn("require-trusted-types-for 'script'", res.headers["Content-Security-Policy-Report-Only"])
        self.assertNotIn("require-trusted-types-for", res.headers.get("Content-Security-Policy", ""))
        self.assertTrue(bool(getattr(settings, "SECURE_CSP_REPORT_ONLY", None)))
