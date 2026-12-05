"""Unit and integration tests for Thread 2 catalogue seeder, selectors, and views."""

from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.http import Http404
from django.test import TestCase
from django.urls import reverse

from apps.catalogue.models import Author, Book, Genre, Review
from apps.catalogue.selectors import (
    get_author_profile,
    get_book_detail_with_related,
    get_featured_books,
    get_genre_highlights,
    get_genre_shelf,
    search_and_filter_books,
)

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
        self.assertTrue(all(450 <= b.price <= 600 for b in mid_price))

    def test_sorting_options(self) -> None:
        asc = list(search_and_filter_books(sort_by="price_asc"))
        self.assertEqual(asc, sorted(asc, key=lambda b: (b.price, b.title)))

        desc = list(search_and_filter_books(sort_by="price_desc"))
        self.assertEqual(desc, sorted(desc, key=lambda b: (-b.price, b.title)))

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
        self.assertEqual(data["reviews"].count(), 2)
        related = list(data["related_books"])
        self.assertEqual(len(related), 4)
        self.assertNotIn(book, related)
        self.assertTrue(all(r.genre_id == book.genre_id for r in related))

        with self.assertRaises(Http404):
            get_book_detail_with_related("non-existent-book-slug")

    def test_get_genre_shelf_and_author_profile(self) -> None:
        genre_data = get_genre_shelf("fiction", sort_by="price_asc")
        self.assertEqual(genre_data["genre"].book_count, 5)
        self.assertEqual(genre_data["books"].count(), 5)

        laxmikanth = Author.objects.get(name="M. Laxmikanth")
        author_data = get_author_profile(laxmikanth.pk)
        self.assertTrue(author_data["author"].bio)
        self.assertEqual(author_data["author"].book_count, 3)
        self.assertEqual(author_data["books"].count(), 3)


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

    def test_styleguide_route_remains_accessible(self) -> None:
        response = self.client.get(reverse("dashboard:styleguide"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "dashboard/styleguide.html")
