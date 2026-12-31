"""Unit and integration tests for Thread 2 catalogue seeder, selectors, and views."""

from io import StringIO

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.http import Http404
from django.test import TestCase, override_settings
from django.urls import reverse
from apps.core.testing import form_token
from django.utils import timezone

from apps.catalogue.models import Author, Book, Genre, Review
from apps.catalogue.selectors import (
    get_all_authors_directory,
    get_all_genres_directory,
    get_author_profile,
    get_book_detail_with_related,
    get_featured_books,
    get_genre_highlights,
    get_genre_shelf,
    get_personalized_recommendations,
    get_search_suggestions,
    search_and_filter_books,
)
from apps.catalogue.services import submit_book_review
from apps.orders.models import Order
from apps.orders.services import add_to_cart, cancel_order, place_order
from apps.reading.models import ReadingList

User = get_user_model()


class SeedBooksCommandTests(TestCase):
    """Verify idempotent seeding of genres, authors, books, demo users, and reviews."""

    def test_seed_books_is_idempotent_and_populates_expected_records(self) -> None:
        out = StringIO()
        call_command("seed_books", stdout=out)
        call_command("seed_books", stdout=out)

        self.assertEqual(Genre.objects.count(), 5)
        self.assertEqual(Author.objects.count(), 14)
        self.assertEqual(Book.objects.count(), 24)
        self.assertEqual(Review.objects.count(), 8)

        low_stock_count = Book.objects.filter(stock__gt=0, stock__lte=5).count()
        out_of_stock_count = Book.objects.filter(stock=0).count()
        self.assertGreaterEqual(low_stock_count, 3)
        self.assertEqual(out_of_stock_count, 2)

        for book in Book.objects.all():
            self.assertTrue(book.cover_url.startswith("data:image/svg+xml;base64,"))

        admin_user = User.objects.get(email="admin@booksystem.local")
        self.assertEqual(admin_user.role, User.Role.ADMIN)
        self.assertTrue(admin_user.is_staff)
        self.assertTrue(admin_user.is_superuser)
        self.assertTrue(admin_user.check_password("Admin@12345"))

        reader_user = User.objects.get(email="reader@booksystem.local")
        self.assertEqual(reader_user.role, User.Role.CUSTOMER)
        self.assertFalse(reader_user.is_staff)
        self.assertTrue(reader_user.check_password("Reader@12345"))


class CatalogueSelectorsTests(TestCase):
    """Verify selector read queries, filtering, sorting, and annotations."""

    @classmethod
    def setUpTestData(cls) -> None:
        call_command("seed_books", stdout=StringIO())

    def test_get_featured_books_and_genre_highlights(self) -> None:
        featured = list(get_featured_books(limit=8))
        self.assertEqual(len(featured), 8)
        self.assertTrue(all(hasattr(b, "avg_rating") and hasattr(b, "review_count") for b in featured))

        highlights = list(get_genre_highlights())
        self.assertEqual(len(highlights), 5)
        total_from_genres = sum(g.book_count for g in highlights)
        self.assertEqual(total_from_genres, 24)

    def test_search_across_title_author_isbn_and_description(self) -> None:
        by_title = list(search_and_filter_books(query="fluent python"))
        self.assertEqual([b.slug for b in by_title], ["fluent-python"])

        by_author = list(search_and_filter_books(query="kleppmann"))
        self.assertEqual([b.slug for b in by_author], ["designing-data-intensive-applications"])

        by_isbn = list(search_and_filter_books(query="9788185986173"))
        self.assertEqual([b.slug for b in by_isbn], ["malgudi-days"])

        by_description = list(search_and_filter_books(query="ibis trilogy"))
        self.assertEqual([b.slug for b in by_description], ["sea-of-poppies"])

    def test_filters_genre_author_price_and_in_stock(self) -> None:
        prog_books = search_and_filter_books(genre_slug="programming")
        self.assertEqual(prog_books.count(), 5)

        cal = Author.objects.get(name="Cal Newport")
        cal_all = search_and_filter_books(author_id=cal.pk)
        cal_in_stock = search_and_filter_books(author_id=cal.pk, in_stock_only=True)
        self.assertEqual(cal_all.count(), 3)
        self.assertEqual(cal_in_stock.count(), 2)
        self.assertTrue(all(b.stock > 0 for b in cal_in_stock))

        mid_price = search_and_filter_books(min_price="450", max_price="600")
        self.assertTrue(mid_price.exists())
        self.assertTrue(all(45000 <= b.effective_paise <= 60000 for b in mid_price))

    def test_sorting_options(self) -> None:
        asc = list(search_and_filter_books(sort_by="price_asc"))
        self.assertEqual(asc, sorted(asc, key=lambda b: (b.effective_paise, b.title, b.pk)))

        desc = list(search_and_filter_books(sort_by="price_desc"))
        self.assertEqual(desc, sorted(desc, key=lambda b: (-b.effective_paise, b.title, b.pk)))

        by_rating = list(search_and_filter_books(sort_by="rating"))
        self.assertIsNotNone(by_rating[0].avg_rating)
        self.assertGreaterEqual(by_rating[0].avg_rating, 4.5)

        newest = list(search_and_filter_books(sort_by="newest"))
        self.assertEqual(len(newest), 24)

    def test_get_book_detail_with_related(self) -> None:
        data = get_book_detail_with_related("designing-data-intensive-applications")
        book = data["book"]
        self.assertEqual(book.review_count, 2)
        self.assertAlmostEqual(book.avg_rating, 4.5)
        self.assertEqual(len(data["reviews"]), 2)
        self.assertEqual(data["reviews_page_obj"].paginator.count, 2)
        related = list(data["related_books"])
        self.assertEqual(len(related), 4)
        self.assertNotIn(book, related)
        self.assertTrue(all(r.genre_id == book.genre_id for r in related))

        with self.assertRaises(Http404):
            get_book_detail_with_related("non-existent-book-slug")

    def test_get_genre_shelf_and_author_profile(self) -> None:
        genre_data = get_genre_shelf("fiction", sort_by="price_asc")
        self.assertEqual(genre_data["genre"].book_count, 5)
        self.assertEqual(len(genre_data["books"]), 5)

        laxmikanth = Author.objects.get(name="M. Laxmikanth")
        author_data = get_author_profile(laxmikanth.pk)
        self.assertTrue(author_data["author"].bio)
        self.assertEqual(author_data["author"].book_count, 3)
        self.assertEqual(len(author_data["books"]), 3)


class CatalogueViewsTests(TestCase):
    """Verify HTTP 200 responses and rendered templates across Module 1 routes."""

    @classmethod
    def setUpTestData(cls) -> None:
        call_command("seed_books", stdout=StringIO())

    def test_storefront_home_view(self) -> None:
        response = self.client.get(reverse("catalogue:home"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "catalogue/home.html")
        self.assertContains(response, "Browse by Genre")
        self.assertContains(response, "Designing Data-Intensive Applications")

    def test_book_list_view_with_filters_and_empty_state(self) -> None:
        response = self.client.get(reverse("catalogue:book_list"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "catalogue/book_list.html")
        self.assertContains(response, "24")

        filtered = self.client.get(
            reverse("catalogue:book_list"),
            {"q": "Fluent", "genre": "programming", "in_stock": "1", "sort": "price_desc"},
        )
        self.assertEqual(filtered.status_code, 200)
        self.assertContains(filtered, "Fluent Python")

        empty = self.client.get(reverse("catalogue:book_list"), {"q": "zzzznonexistentbook"})
        self.assertEqual(empty.status_code, 200)
        self.assertContains(empty, "No matching books found")

        # min_price > max_price auto-swaps and displays notice rather than silently failing
        swapped = self.client.get(
            reverse("catalogue:book_list"),
            {"min_price": "900", "max_price": "400"},
        )
        self.assertEqual(swapped.status_code, 200)
        self.assertContains(swapped, "Adjusted price filter")
        self.assertContains(swapped, "Min: \u20b9400")
        self.assertContains(swapped, "Max: \u20b9900")

    def test_book_detail_view(self) -> None:
        url = reverse("catalogue:book_detail", kwargs={"slug": "designing-data-intensive-applications"})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "catalogue/book_detail.html")
        self.assertContains(response, "Martin Kleppmann")
        self.assertContains(response, "9781449373320")
        self.assertContains(response, "Reader Reviews")

    def test_genre_detail_view(self) -> None:
        url = reverse("catalogue:genre_detail", kwargs={"slug": "programming"})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "catalogue/genre_detail.html")
        self.assertContains(response, "Programming")

    def test_author_detail_view(self) -> None:
        author = Author.objects.get(name="R. K. Narayan")
        url = reverse("catalogue:author_detail", kwargs={"author_id": author.pk})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "catalogue/author_detail.html")
        self.assertContains(response, "Malgudi Days")

    def test_styleguide_route_restricted_in_production_and_accessible_in_debug(self) -> None:
        styleguide_url = reverse("dashboard:styleguide")
        with override_settings(DEBUG=True):
            debug_res = self.client.get(styleguide_url)
            self.assertEqual(debug_res.status_code, 200)
            self.assertTemplateUsed(debug_res, "dashboard/styleguide.html")

        with override_settings(DEBUG=False):
            anon_res = self.client.get(styleguide_url)
            self.assertEqual(anon_res.status_code, 302)
            self.assertIn(reverse("accounts:login"), anon_res["Location"])

            self.client.login(username="reader", password="Reader@12345")
            customer_res = self.client.get(styleguide_url)
            self.assertEqual(customer_res.status_code, 403)

            self.client.login(username="admin", password="Admin@12345")
            admin_res = self.client.get(styleguide_url)
            self.assertEqual(admin_res.status_code, 200)

    def test_svg_cover_strips_xml_control_characters(self) -> None:
        import base64
        from apps.catalogue.covers import build_book_cover_data_uri

        uri = build_book_cover_data_uri("Bad\x00Title\x0b&<Test>", "Author\x1fName", "programming", "Programming", "9780132350884")
        self.assertTrue(uri.startswith("data:image/svg+xml;base64,"))
        svg_xml = base64.b64decode(uri.split(",", 1)[1]).decode("utf-8")
        self.assertNotIn("\x00", svg_xml)
        self.assertNotIn("\x0b", svg_xml)
        self.assertNotIn("\x1f", svg_xml)
        self.assertIn("&amp;&lt;Test&gt;", svg_xml)


class VerifiedReviewsAndRecommendationsTests(TestCase):
    """Verify review creation, verified buyer badges, and explainable recommendations."""

    @classmethod
    def setUpTestData(cls) -> None:
        call_command("seed_books", stdout=StringIO())

    def setUp(self) -> None:
        self.user = User.objects.get(email="reader@booksystem.local")
        self.second_user = User.objects.create_user(
            username="reader_two",
            email="readertwo@booksystem.local",
            password="ReaderTwo@12345",
        )
        self.book = Book.objects.get(slug="fluent-python")
        self.second_book = Book.objects.get(slug="deep-work")

    def test_submit_book_review_creates_updates_and_validates(self) -> None:
        with self.assertRaises(ValidationError):
            submit_book_review(self.user, self.book.pk, 6, "Great book with thoughtful ideas")
        with self.assertRaises(ValidationError):
            submit_book_review(self.user, self.book.pk, 5, "Too short")

        review = submit_book_review(self.user, self.book.pk, 4, "Thoughtful Python guide.")
        self.assertEqual(review.rating, 4)
        self.assertEqual(Review.objects.filter(user=self.user, book=self.book).count(), 1)

        updated = submit_book_review(self.user, self.book.pk, 5, "Updated: indispensable reference.")
        self.assertEqual(updated.pk, review.pk)
        self.assertEqual(updated.rating, 5)

    def test_verified_buyer_badge_for_order_or_completed_reading_list(self) -> None:
        # User 1 buys the book; User 2 has neither order nor COMPLETED entry
        add_to_cart(self.user, self.book.pk, quantity=1)
        place_order(self.user, "12 Library Way, Pune", Order.PaymentMethod.UPI)
        submit_book_review(self.user, self.book.pk, 5, "Bought and thoroughly enjoyed.")
        submit_book_review(self.second_user, self.book.pk, 4, "Browsed at a friend's place.")

        detail = get_book_detail_with_related(self.book.slug, user=self.user)
        verified_map = {r.user_id: r.is_verified_buyer for r in detail["reviews"]}
        self.assertFalse(verified_map[self.user.pk])
        self.assertFalse(verified_map[self.second_user.pk])

        # Only delivered purchases can earn a purchase badge.
        Order.objects.filter(user=self.user).update(status=Order.Status.DELIVERED)
        ReadingList.objects.create(
            user=self.second_user,
            book=self.book,
            status=ReadingList.Status.COMPLETED, completed_at=timezone.now(),
        )
        detail_after = get_book_detail_with_related(self.book.slug, user=self.user)
        verified_after = {r.user_id: r.is_verified_buyer for r in detail_after["reviews"]}
        self.assertFalse(verified_after[self.second_user.pk])
        self.assertTrue(verified_after[self.user.pk])

        # Book detail page renders Verified Reader badge and review submission form
        self.client.login(username="reader", password="Reader@12345")
        res = self.client.get(reverse("catalogue:book_detail", kwargs={"slug": self.book.slug}))
        self.assertContains(res, "Verified Purchase")
        self.assertContains(res, "Marked as Read")
        self.assertContains(res, "Update Your Review")

        # POST review endpoint updates review
        detail_url = reverse("catalogue:book_detail", kwargs={"slug": self.book.slug})
        detail_html = self.client.get(detail_url).content.decode("utf-8")
        review_path = reverse("catalogue:submit_review", args=[self.book.slug])
        token = form_token(detail_html, review_path)
        post_res = self.client.post(
            reverse("catalogue:submit_review", kwargs={"slug": self.book.slug}),
            {"submission_token": token, "rating": 5, "comment": "Submitted via detail form."},
        )
        self.assertEqual(post_res.status_code, 302)
        self.assertEqual(
            Review.objects.get(user=self.user, book=self.book).comment,
            "Submitted via detail form.",
        )

        # Invalid review via AJAX preserves rating & returns 422 partial with field error
        detail_html_2 = self.client.get(detail_url).content.decode("utf-8")
        token_2 = form_token(detail_html_2, review_path)
        bad_review = self.client.post(
            reverse("catalogue:submit_review", kwargs={"slug": self.book.slug}),
            {"submission_token": token_2, "rating": 2, "comment": "   "},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(bad_review.status_code, 422)
        self.assertContains(bad_review, '<option value="2" selected>', status_code=422)
        self.assertContains(bad_review, "field-error", status_code=422)

    def test_explainable_recommendations_scoring_exclusions_and_views(self) -> None:
        programming = Genre.objects.get(slug="programming")
        fiction = Genre.objects.get(slug="fiction")
        self.user.favorite_genres.set([programming])

        # Own fluent-python via order & complete one fiction book
        add_to_cart(self.user, self.book.pk, quantity=1)
        place_order(self.user, "12 Library Way, Pune", Order.PaymentMethod.COD)

        completed_fiction = Book.objects.filter(genre=fiction).first()
        ReadingList.objects.create(
            user=self.user,
            book=completed_fiction,
            status=ReadingList.Status.COMPLETED, completed_at=timezone.now(),
        )

        # Cancelled order should NOT exclude the book
        add_to_cart(self.user, self.second_book.pk, quantity=1)
        cancelled_order = place_order(self.user, "12 Library Way, Pune", Order.PaymentMethod.UPI)
        cancel_order(self.user, cancelled_order.pk)

        recs = get_personalized_recommendations(self.user, limit=4)
        self.assertEqual(len(recs), 4)
        rec_ids = {b.pk for b in recs}
        self.assertNotIn(self.book.pk, rec_ids)
        self.assertNotIn(completed_fiction.pk, rec_ids)
        self.assertEqual(recs[0].genre_id, programming.pk)
        self.assertTrue(all(getattr(b, "recommendation_reason", "") for b in recs))
        self.assertIn("Matches your favorite genre: Programming", recs[0].recommendation_reason)

        # Fallback for anonymous user still returns top-rated picks with reasons
        anon_recs = get_personalized_recommendations(None, limit=4)
        self.assertEqual(len(anon_recs), 4)
        self.assertTrue(all(getattr(b, "recommendation_reason", "") for b in anon_recs))

        # Storefront Home & My Library render Recommended for You when logged in
        self.client.login(username="reader", password="Reader@12345")
        home_res = self.client.get(reverse("catalogue:home"))
        self.assertContains(home_res, "Recommended for You")
        self.assertContains(home_res, "Matches your favorite genre: Programming")

        lib_res = self.client.get(reverse("reading:my_library"))
        self.assertContains(lib_res, "Recommended for You")
        self.assertContains(lib_res, "Matches your favorite genre: Programming")

    def test_genres_directory_authors_directory_and_search_suggest(self) -> None:
        genres = get_all_genres_directory()
        self.assertEqual(len(genres), 5)
        self.assertTrue(all(len(g.top_books) <= 3 for g in genres))

        filtered_genres = get_all_genres_directory(query="Program")
        self.assertEqual([g.slug for g in filtered_genres], ["programming"])

        genres_res = self.client.get(reverse("catalogue:genre_list"))
        self.assertEqual(genres_res.status_code, 200)
        self.assertTemplateUsed(genres_res, "catalogue/genre_list.html")
        self.assertContains(genres_res, "Explore Shelf")

        authors_ctx = get_all_authors_directory(letter="M")
        self.assertTrue(any(a.name.startswith("M") for a in authors_ctx["authors"]))
        self.assertTrue(all(a.name.upper().startswith("M") for a in authors_ctx["authors"]))
        self.assertTrue(all(a.initials for a in authors_ctx["authors"]))

        authors_res = self.client.get(reverse("catalogue:author_list"), {"letter": "R"})
        self.assertEqual(authors_res.status_code, 200)
        self.assertTemplateUsed(authors_res, "catalogue/author_list.html")
        self.assertContains(authors_res, "R. K. Narayan")

        # Autocomplete ignores < 2 chars and returns books + genres + authors for >= 2 chars
        short_payload = get_search_suggestions("a")
        self.assertEqual(short_payload["books"], [])
        suggest_res = self.client.get(reverse("catalogue:book_suggest"), {"q": "Python"})
        self.assertEqual(suggest_res.status_code, 200)
        data = suggest_res.json()
        self.assertTrue(any("Python" in b["title"] for b in data["books"]))
        self.assertTrue(all("url" in b and "price" in b for b in data["books"]))

    def test_book_detail_split_author_genre_shelves_and_rating_breakdown(self) -> None:
        # Indian Polity by M. Laxmikanth has sibling books by same author and same genre
        polity = Book.objects.get(slug="indian-polity-for-civil-services")
        detail_ctx = get_book_detail_with_related(polity.slug, user=self.user)
        author_ids = {b.pk for b in detail_ctx["more_by_author"]}
        related_ids = {b.pk for b in detail_ctx["related_books"]}
        self.assertTrue(author_ids)
        self.assertTrue(author_ids.isdisjoint(related_ids))
        self.assertEqual([row["stars"] for row in detail_ctx["rating_breakdown"]], [5, 4, 3, 2, 1])
        self.assertEqual(detail_ctx["rating_breakdown"][0]["count"], 1)
        self.assertEqual(detail_ctx["rating_breakdown"][0]["pct"], 100)

        res = self.client.get(reverse("catalogue:book_detail", kwargs={"slug": polity.slug}))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, f"More by {polity.author.name}")
        self.assertContains(res, f"More in {polity.genre.name}")
        self.assertContains(res, "rating-bar-progress")

    def test_mrp_offer_effective_pricing_and_promo_strip_visibility(self) -> None:
        from decimal import Decimal
        from django.db import IntegrityError, transaction
        from apps.orders.selectors import get_book_effective_pricing

        fluent = Book.objects.get(slug="fluent-python")
        self.assertEqual(fluent.mrp, Decimal("1495.00"))
        self.assertTrue(fluent.has_mrp_discount)
        self.assertEqual(fluent.mrp_discount_percent, 20)

        # DB constraint forbids mrp < price
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Book.objects.filter(pk=fluent.pk).update(mrp=Decimal("500.00"))

        # Fiction book inherits both MRP and the seeded 10% Fiction Shelf offer
        guide = Book.objects.get(slug="the-guide")
        pricing = get_book_effective_pricing(guide, user=self.user)
        self.assertEqual(pricing["selling_price"], Decimal("325.00"))
        self.assertEqual(pricing["effective_price"], Decimal("292.50"))
        self.assertEqual(pricing["strike_price"], Decimal("425.00"))
        self.assertEqual(pricing["offer_badge"], "10% OFF")

        # Home promo strip shows public coupon WELCOME15 and eligible VIPREADER20, never SECRET50
        self.client.login(username="reader", password="Reader@12345")
        home_res = self.client.get(reverse("catalogue:home"))
        self.assertContains(home_res, "WELCOME15")
        self.assertContains(home_res, "VIPREADER20")
        self.assertNotContains(home_res, "SECRET50")

        # Anonymous storefront never leaks SECRET50 or user-targeted VIPREADER20
        self.client.logout()
        anon_home = self.client.get(reverse("catalogue:home"))
        self.assertContains(anon_home, "WELCOME15")
        self.assertNotContains(anon_home, "VIPREADER20")
        self.assertNotContains(anon_home, "SECRET50")


class DemoDataCommandsTests(TestCase):
    """Verify fetch_and_build_demo_data and idempotent load_demo_data pipeline."""

    def test_load_demo_data_is_idempotent_and_populates_full_ecosystem(self) -> None:
        from django.db.models import Count
        from apps.accounts.models import UserAddress
        from apps.dashboard.models import Notification
        from apps.orders.models import Coupon, Offer, Order, Payment
        from apps.reading.models import ReadingList, Wishlist

        out = StringIO()
        call_command("load_demo_data", stdout=out)
        call_command("load_demo_data", stdout=out)

        self.assertEqual(Genre.objects.count(), 10)
        self.assertEqual(Author.objects.count(), 34)
        self.assertEqual(Book.objects.count(), 70)
        self.assertEqual(User.objects.count(), 11)
        self.assertGreaterEqual(UserAddress.objects.count(), 14)
        self.assertEqual(Review.objects.count(), 243)
        self.assertEqual(ReadingList.objects.count(), 135)
        self.assertEqual(Wishlist.objects.count(), 41)
        self.assertEqual(Order.objects.count(), 22)
        self.assertEqual(Payment.objects.count(), 22)
        self.assertEqual(Offer.objects.count(), 5)
        self.assertEqual(Coupon.objects.count(), 6)
        self.assertGreaterEqual(Notification.objects.count(), 14)

        # Every book has 2-5 reviews and an offline-safe local or SVG cover_url
        from pathlib import Path
        from django.conf import settings

        review_counts = list(
            Book.objects.annotate(cnt=Count("reviews")).values_list("cnt", flat=True)
        )
        self.assertTrue(all(2 <= c <= 5 for c in review_counts))
        local_covers = 0
        svg_covers = 0
        for book in Book.objects.all():
            self.assertTrue(bool(book.cover_url))
            self.assertFalse(book.cover_url.startswith(("http://", "https://")))
            if book.cover_url.startswith("/static/images/covers/"):
                rel_path = book.cover_url.removeprefix("/static/")
                self.assertTrue((Path(settings.BASE_DIR) / "static" / rel_path).exists())
                local_covers += 1
            else:
                self.assertTrue(book.cover_url.startswith("data:image/svg+xml;base64,"))
                svg_covers += 1
        self.assertGreaterEqual(local_covers, 50)
        self.assertEqual(local_covers + svg_covers, 70)

        # Low-stock & out-of-stock alerts exist
        self.assertGreaterEqual(Book.objects.filter(stock__gt=0, stock__lte=4).count(), 4)
        self.assertGreaterEqual(Book.objects.filter(stock=0).count(), 2)

        # Primary reader & admin logins and reading goal progress work
        admin_user = User.objects.get(email="admin@booksystem.local")
        self.assertTrue(admin_user.is_admin_role)
        self.assertTrue(admin_user.check_password("Admin@12345"))

        reader_user = User.objects.get(email="reader@booksystem.local")
        self.assertTrue(reader_user.check_password("Reader@12345"))
        self.assertGreater(
            ReadingList.objects.filter(
                user=reader_user,
                status=ReadingList.Status.COMPLETED,
            ).count(),
            0,
        )

    def test_fetch_and_build_demo_data_offline_builds_valid_json_files(self) -> None:
        import json
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmpdir:
            out = StringIO()
            call_command(
                "fetch_and_build_demo_data",
                output_dir=tmpdir,
                skip_network=True,
                stdout=out,
            )
            tmp_path = Path(tmpdir)
            for fname in ("genres.json", "authors.json", "books.json", "users_and_activity.json"):
                self.assertTrue((tmp_path / fname).exists())
            books = json.loads((tmp_path / "books.json").read_text(encoding="utf-8"))
            self.assertEqual(len(books), 70)
            self.assertTrue(
                all(b["cover_url"].startswith("data:image/svg+xml;base64,") for b in books)
            )

    def test_load_demo_data_respects_custom_admin_credentials(self) -> None:
        import os
        from unittest.mock import patch
        from apps.dashboard.models import Notification

        env_overrides = {
            "OBS_ADMIN_EMAIL": "owner@leafandspine.in",
            "OBS_ADMIN_USERNAME": "owner_admin",
            "OBS_ADMIN_FIRST_NAME": "Aryan",
            "OBS_ADMIN_LAST_NAME": "Patel",
            "OBS_ADMIN_PASSWORD": "StrongAdminPassword#2026",
        }
        with patch.dict(os.environ, env_overrides):
            call_command("load_demo_data", stdout=StringIO())

        self.assertFalse(User.objects.filter(email="admin@booksystem.local").exists())
        custom_admin = User.objects.get(email="owner@leafandspine.in")
        self.assertEqual(custom_admin.username, "owner_admin")
        self.assertEqual(custom_admin.first_name, "Aryan")
        self.assertEqual(custom_admin.last_name, "Patel")
        self.assertTrue(custom_admin.is_admin_role)
        self.assertTrue(custom_admin.is_superuser)
        self.assertTrue(custom_admin.check_password("StrongAdminPassword#2026"))
        self.assertGreater(Notification.objects.filter(user=custom_admin).count(), 0)

        # Re-running without OBS_ADMIN_* preserves the custom admin & password
        call_command("load_demo_data", stdout=StringIO())
        self.assertFalse(User.objects.filter(email="admin@booksystem.local").exists())
        custom_admin.refresh_from_db()
        self.assertTrue(custom_admin.check_password("StrongAdminPassword#2026"))
