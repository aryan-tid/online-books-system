"""Unit and integration tests for Module 3: My Library, Wishlist, Reading List & Goals."""

import json
import re
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.catalogue.models import Book
from apps.reading.models import ReadingList, Wishlist
from apps.reading.selectors import get_my_library_context, get_user_book_states
from apps.reading.services import set_reading_status, toggle_wishlist, update_reading_goal

User = get_user_model()


class ReadingServicesAndSelectorsTests(TestCase):
    """Verify reading list transitions, completed_at logic, wishlist toggles, and selectors."""

    @classmethod
    def setUpTestData(cls) -> None:
        call_command("seed_books", stdout=StringIO())

    def setUp(self) -> None:
        self.user = User.objects.get(email="reader@booksystem.local")
        self.book = Book.objects.get(slug="fluent-python")
        self.second_book = Book.objects.get(slug="deep-work")

    def test_toggle_wishlist_adds_and_removes_atomically(self) -> None:
        added = toggle_wishlist(self.user, self.book.pk)
        self.assertEqual(added["status"], "added")
        self.assertEqual(added["wishlist_count"], 1)
        self.assertTrue(Wishlist.objects.filter(user=self.user, book=self.book).exists())

        removed = toggle_wishlist(self.user, self.book.pk)
        self.assertEqual(removed["status"], "removed")
        self.assertEqual(removed["wishlist_count"], 0)
        self.assertFalse(Wishlist.objects.filter(user=self.user, book=self.book).exists())

    def test_set_reading_status_manages_completed_at_and_deletes_on_none(self) -> None:
        res_want = set_reading_status(self.user, self.book.pk, ReadingList.Status.WANT_TO_READ)
        self.assertEqual(res_want["status"], "WANT_TO_READ")
        entry = ReadingList.objects.get(user=self.user, book=self.book)
        self.assertIsNone(entry.completed_at)

        res_done = set_reading_status(self.user, self.book.pk, ReadingList.Status.COMPLETED)
        self.assertEqual(res_done["status"], "COMPLETED")
        self.assertEqual(res_done["completed_this_year"], 1)
        self.assertEqual(res_done["goal"], self.user.annual_reading_goal)
        entry.refresh_from_db()
        self.assertIsNotNone(entry.completed_at)

        # Switching back to READING clears completed_at
        res_reading = set_reading_status(self.user, self.book.pk, ReadingList.Status.READING)
        self.assertEqual(res_reading["completed_this_year"], 0)
        entry.refresh_from_db()
        self.assertIsNone(entry.completed_at)

        # NONE deletes the entry
        res_none = set_reading_status(self.user, self.book.pk, "NONE")
        self.assertEqual(res_none["status"], "NONE")
        self.assertFalse(ReadingList.objects.filter(user=self.user, book=self.book).exists())

    def test_update_reading_goal_validates_bounds(self) -> None:
        self.assertEqual(update_reading_goal(self.user, 30), 30)
        self.user.refresh_from_db()
        self.assertEqual(self.user.annual_reading_goal, 30)

        with self.assertRaises(ValidationError):
            update_reading_goal(self.user, 0)
        with self.assertRaises(ValidationError):
            update_reading_goal(self.user, 366)

    def test_get_user_book_states_and_my_library_context(self) -> None:
        toggle_wishlist(self.user, self.book.pk)
        set_reading_status(self.user, self.second_book.pk, ReadingList.Status.COMPLETED)

        states = get_user_book_states(self.user, [self.book.pk, self.second_book.pk])
        self.assertEqual(states["wishlisted_ids"], {self.book.pk})
        self.assertEqual(states["reading_statuses"], {self.second_book.pk: ReadingList.Status.COMPLETED})

        ctx = get_my_library_context(self.user, active_tab="overview")
        self.assertEqual(ctx["completed_this_year"], 1)
        self.assertEqual(ctx["counts"]["wishlist"], 1)
        self.assertEqual(ctx["counts"]["completed"], 1)
        self.assertEqual(ctx["books_remaining"], self.user.annual_reading_goal - 1)


class ReadingViewsAndAjaxTests(TestCase):
    """Verify AJAX endpoints, /library/ dashboard tabs, goal form, and catalogue sync."""

    @classmethod
    def setUpTestData(cls) -> None:
        call_command("seed_books", stdout=StringIO())

    def setUp(self) -> None:
        self.user = User.objects.get(email="reader@booksystem.local")
        self.book = Book.objects.get(slug="designing-data-intensive-applications")

    def test_ajax_endpoints_require_authentication(self) -> None:
        wishlist_url = reverse("reading:toggle_wishlist", kwargs={"book_id": self.book.pk})
        status_url = reverse("reading:set_reading_status", kwargs={"book_id": self.book.pk})

        w_res = self.client.post(wishlist_url)
        self.assertEqual(w_res.status_code, 401)
        self.assertIn("login_url", w_res.json())

        s_res = self.client.post(
            status_url,
            data=json.dumps({"status": "READING"}),
            content_type="application/json",
        )
        self.assertEqual(s_res.status_code, 401)

    def test_ajax_wishlist_and_reading_status_sync_with_catalogue(self) -> None:
        self.client.login(username="reader", password="Reader@12345")

        wishlist_url = reverse("reading:toggle_wishlist", kwargs={"book_id": self.book.pk})
        res_add = self.client.post(wishlist_url)
        self.assertEqual(res_add.status_code, 200)
        self.assertEqual(res_add.json()["status"], "added")
        self.assertEqual(res_add.json()["wishlist_count"], 1)

        status_url = reverse("reading:set_reading_status", kwargs={"book_id": self.book.pk})
        res_status = self.client.post(
            status_url,
            data=json.dumps({"status": "COMPLETED"}),
            content_type="application/json",
        )
        self.assertEqual(res_status.status_code, 200)
        payload = res_status.json()
        self.assertEqual(payload["status"], "COMPLETED")
        self.assertEqual(payload["completed_this_year"], 1)
        self.assertGreater(payload["progress_pct"], 0)

        # Book detail page reflects saved wishlist bookmark icon and completed reading state
        detail_res = self.client.get(reverse("catalogue:book_detail", kwargs={"slug": self.book.slug}))
        self.assertEqual(detail_res.status_code, 200)
        self.assertContains(detail_res, "bookmark-icon")
        self.assertContains(detail_res, f"Remove {self.book.title} from Wishlist")
        self.assertContains(detail_res, '<option value="COMPLETED" selected>')

        # Book list reflects saved wishlist state on card
        list_res = self.client.get(reverse("catalogue:book_list"), {"q": "Data-Intensive"})
        self.assertContains(list_res, "is-saved")
        self.assertContains(list_res, "bookmark-icon")

    def test_my_library_tabs_and_goal_update_view(self) -> None:
        library_url = reverse("reading:my_library")
        anon_res = self.client.get(library_url)
        self.assertRedirects(anon_res, f"{reverse('accounts:login')}?next={library_url}")

        self.client.login(username="reader", password="Reader@12345")
        toggle_wishlist(self.user, self.book.pk)
        set_reading_status(self.user, self.book.pk, ReadingList.Status.READING)

        current_year = timezone.localdate().year
        overview_res = self.client.get(library_url)
        self.assertEqual(overview_res.status_code, 200)
        self.assertTemplateUsed(overview_res, "reading/my_library.html")
        self.assertContains(overview_res, f"0 of {self.user.annual_reading_goal} books completed in {current_year}")
        self.assertContains(overview_res, self.book.title)

        wishlist_tab = self.client.get(library_url, {"tab": "wishlist"})
        self.assertEqual(wishlist_tab.status_code, 200)
        self.assertContains(wishlist_tab, "Add to Cart")
        self.assertContains(wishlist_tab, "Remove from Wishlist")

        lib_html = overview_res.content.decode("utf-8")
        token = re.search(r'name="submission_token"\s+value="([^"]+)"', lib_html).group(1)
        goal_res = self.client.post(
            reverse("reading:update_goal"),
            {"submission_token": token, "annual_reading_goal": 20},
        )
        self.assertRedirects(goal_res, library_url)
        self.user.refresh_from_db()
        self.assertEqual(self.user.annual_reading_goal, 20)

        # Invalid goal via AJAX preserves typed input and returns 422 partial with field error
        lib_html_2 = self.client.get(library_url).content.decode("utf-8")
        token_2 = re.search(r'name="submission_token"\s+value="([^"]+)"', lib_html_2).group(1)
        bad_goal = self.client.post(
            reverse("reading:update_goal"),
            {"submission_token": token_2, "annual_reading_goal": 999},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(bad_goal.status_code, 422)
        self.assertContains(bad_goal, 'value="999"', status_code=422)
        self.assertContains(bad_goal, "field-error", status_code=422)

    def test_set_reading_status_returns_live_shelf_counts_and_toggles_cleanly(self) -> None:
        self.client.login(username="reader", password="Reader@12345")
        status_url = reverse("reading:set_reading_status", kwargs={"book_id": self.book.pk})
        res = self.client.post(
            status_url,
            data=json.dumps({"status": ReadingList.Status.READING}),
            content_type="application/json",
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(res.status_code, 200)
        payload = res.json()
        self.assertEqual(payload["counts"]["reading"], 1)
        self.assertEqual(payload["counts"]["want_to_read"], 0)
        self.assertEqual(payload["counts"]["completed"], 0)

    def test_my_library_reading_insights_pages_read_and_genre_breakdown(self) -> None:
        from apps.reading.selectors import get_my_library_context

        second_book = Book.objects.get(slug="malgudi-days")
        set_reading_status(self.user, self.book.pk, ReadingList.Status.COMPLETED)
        set_reading_status(self.user, second_book.pk, ReadingList.Status.COMPLETED)

        ctx = get_my_library_context(self.user)
        expected_pages = self.book.page_count + second_book.page_count
        self.assertEqual(ctx["total_pages_read"], expected_pages)
        self.assertEqual(len(ctx["genre_breakdown"]), 2)
        self.assertTrue(all(item["pct"] == 50 for item in ctx["genre_breakdown"]))

        self.client.login(username="reader", password="Reader@12345")
        res = self.client.get(reverse("reading:my_library"))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, f"{expected_pages} pages read")
        self.assertContains(res, "Reading Taste by Genre")
        self.assertContains(res, "genre-taste-progress")
