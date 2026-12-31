"""Cross-app regressions for customer journeys and partial-response contracts."""

import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from time import time
from unittest.mock import patch
from urllib.parse import urlsplit

from django.core import mail
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User, UserAddress
from apps.accounts.selectors import get_user_profile_context
from apps.accounts.services import (
    confirm_email, delete_user_address, request_confirmation, save_user_address, set_default_address,
)
from apps.catalogue.models import Book
from apps.catalogue.selectors import get_search_suggestions
from apps.dashboard.models import Notification
from apps.dashboard.services import notify_book_stock_alert
from apps.orders.models import CartItem, Offer, Order, PromoTargetSegment
from apps.orders.selectors import get_checkout_context, is_user_eligible_for_promo, with_effective_paise
from apps.orders.services import add_to_cart, place_order, update_cart_item
from apps.orders.test_integrity import FinanceFixture
from apps.reading.models import ReadingList
from apps.reading.selectors import get_my_library_context
from apps.reading.services import set_reading_status

AJAX = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}


@override_settings(MAIL_AVAILABLE=True, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class AccountAccessTests(TestCase):
    password = " Ink-Journal-983! "

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.user = User.objects.create_user("reader", email="reader@example.org", password=self.password)

    def link(self):
        return urlsplit(re.search(r"https?://\S+", mail.outbox[-1].body)[0]).path

    def test_recovery_preserves_whitespace_uses_neutral_response_and_expires_after_use(self):
        url = reverse("accounts:password_reset")
        for email in ("unknown@example.org", self.user.email):
            response = self.client.post(url, {"email": email})
            self.assertRedirects(response, reverse("accounts:reset_sent"))
        self.assertEqual(len(mail.outbox), 1)
        link = self.link()
        page = self.client.get(link, follow=True)
        self.assertContains(page, "new_password1")
        password = " The-New-Chapter-287! "
        response = self.client.post(page.request["PATH_INFO"], {"new_password1": password, "new_password2": password})
        self.assertRedirects(response, reverse("accounts:reset_complete"))
        self.assertContains(self.client.get(link), "expired or was already used")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(password))
        self.assertFalse(self.user.check_password(password.strip()))

    def test_password_change_keeps_session_and_revokes_pending_link(self):
        self.client.force_login(self.user)
        request_confirmation(self.user, "other@example.org", "https://example.org")
        new = "Revised-Edition-414!"
        response = self.client.post(reverse("accounts:password_change"), {
            "old_password": self.password, "new_password1": new, "new_password2": new,
        })
        self.assertRedirects(response, reverse("accounts:password_changed"))
        self.assertEqual(self.client.get(reverse("accounts:profile")).status_code, 200)
        self.user.refresh_from_db()
        self.assertFalse(self.user.pending_email)
        self.assertTrue(self.user.check_password(new))

    def test_email_change_requires_password_same_account_and_explicit_post(self):
        self.client.force_login(self.user)
        url = reverse("accounts:change_email")
        new = "other@example.org"
        self.client.post(url, {"email": new, "password": "wrong"})
        self.assertFalse(mail.outbox)
        self.client.post(url, {"email": new, "password": self.password})
        path = self.link()
        token = path.split("/")[-2]
        other = User.objects.create_user("second", email="second@example.org")
        with self.assertRaises(ValidationError):
            confirm_email(other, token)
        self.assertContains(self.client.get(path), "Confirm this address")
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "reader@example.org")
        self.client.post(path)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, new)
        self.assertIsNotNone(self.user.email_confirmed_at)
        with self.assertRaises(ValidationError):
            confirm_email(self.user, token)

    def test_only_latest_unexpired_link_works(self):
        tokens = []
        for _ in range(2):
            request_confirmation(self.user, self.user.email, "https://example.org")
            tokens.append(self.link().split("/")[-2])
        with self.assertRaises(ValidationError):
            confirm_email(self.user, tokens[0])
        with patch("django.core.signing.time.time", return_value=time() + 3602), self.assertRaises(ValidationError):
            confirm_email(self.user, tokens[1])

    def test_registration_preserves_password_and_accepts_unicode_name(self):
        password = " Turn-the-Page!923 "
        response = self.client.post(reverse("accounts:register"), {
            "username": "page_turner", "first_name": "अनया सिंह",
            "email": "new@example.org", "password": password,
        })
        self.assertEqual(response.status_code, 302)
        user = User.objects.get(username="page_turner")
        self.assertTrue(user.check_password(password))
        self.assertEqual(mail.outbox[0].to, [user.email])
        self.assertEqual(self.client.get(self.link())["Referrer-Policy"], "strict-origin")

    def test_inactive_account_and_expired_reset_link(self):
        url = reverse("accounts:password_reset")
        with patch("django.contrib.auth.tokens.PasswordResetTokenGenerator._now",
                   return_value=datetime.now() - timedelta(hours=2)):
            self.client.post(url, {"email": self.user.email})
        self.assertContains(self.client.get(self.link()), "expired or was already used")
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assertRedirects(self.client.post(url, {"email": self.user.email}), reverse("accounts:reset_sent"))
        self.assertEqual(len(mail.outbox), 1)

    def test_rate_limited_recovery_has_a_readable_error_and_retry_header(self):
        for _ in range(5):
            response = self.client.post(reverse("accounts:password_reset"), {"email": self.user.email})
        self.assertEqual(response.status_code, 429)
        self.assertGreater(int(response["Retry-After"]), 0)
        self.assertTemplateUsed(response, "429.html")


class CheckoutJourneyTests(FinanceFixture, TestCase):
    def offer(self, value="10.00"):
        now = timezone.now()
        return Offer.objects.create(
            title="Ink", badge_text="Save", discount_value=Decimal(value),
            valid_from=now - timedelta(days=1), valid_until=now + timedelta(days=1),
        )

    def confirm(self, quote):
        return place_order(self.reader, "Mumbai", Order.PaymentMethod.CARD, quote=quote)

    def test_same_total_different_book_requires_new_confirmation(self):
        add_to_cart(self.reader, self.book.pk)
        context = get_checkout_context(self.reader)
        replacement = Book.objects.create(
            title="Later Edition", slug="later", author=self.book.author, genre=self.book.genre,
            isbn="9781234567890", price=self.book.price, stock=3,
        )
        CartItem.objects.update(book=replacement)
        self.assertEqual(context["total_amount"], get_checkout_context(self.reader)["total_amount"])
        with self.assertRaisesMessage(ValidationError, "cart or promotions changed"):
            self.confirm(context["quote"])
        self.assertFalse(Order.objects.exists())
        replacement.refresh_from_db()
        self.assertEqual(replacement.stock, 3)
        self.assertEqual(CartItem.objects.get().book_id, replacement.pk)

    def test_changed_offer_expired_and_edited_quotes_leave_cart_intact(self):
        first = self.offer()
        add_to_cart(self.reader, self.book.pk)
        old = get_checkout_context(self.reader)["quote"]
        first.delete()
        self.offer()
        quote = get_checkout_context(self.reader)["quote"]
        for invalid in (old, quote + "x", ""):
            with self.assertRaises(ValidationError):
                self.confirm(invalid)
        with patch("django.core.signing.time.time", return_value=time() + 1802), self.assertRaises(ValidationError):
            self.confirm(quote)
        self.assertFalse(Order.objects.exists())
        self.confirm(quote)
        self.assertEqual(Order.objects.count(), 1)

    def test_catalogue_suggestions_and_checkout_round_half_paise_together(self):
        offer = self.offer("50.00")
        add_to_cart(self.reader, self.book.pk)
        self.assertEqual(with_effective_paise(Book.objects.all(), [offer]).get().effective_paise, 29967)
        self.assertEqual(get_search_suggestions("Ink", user=self.reader)["books"][0]["price"], "299.67")
        self.assertEqual(get_checkout_context(self.reader)["subtotal_amount"], Decimal("299.67"))

    def test_cart_reconciles_stock_and_restores_checkout_after_decrements(self):
        item = add_to_cart(self.reader, self.book.pk, 4)
        self.assertFalse(item["can_increment"])
        Book.objects.update(stock=2)
        self.client.force_login(self.reader)
        for qty, blocked in ((3, True), (2, False), (1, False)):
            result = update_cart_item(self.reader, item["item_id"], qty)
            self.assertEqual(result["can_increment"], qty < 2)
            response = self.client.get(reverse("orders:cart"), **AJAX)
            self.assertEqual(response["X-Partial"], "replace")
            self.assertEqual(response.context["has_stock_issue"], blocked)
            self.assertEqual(b"checkout-blocked-link" in response.content, blocked)

    def test_loyalty_requires_two_delivered_orders(self):
        self.coupon.target_segment = PromoTargetSegment.REPEAT_READERS
        set_reading_status(self.reader, self.book.pk, "COMPLETED")
        for number in (1, 2):
            add_to_cart(self.reader, self.book.pk)
            order = self.purchase(self.reader)
            self.assertFalse(is_user_eligible_for_promo(self.coupon, self.reader))
            Order.objects.filter(pk=order.pk).update(status=Order.Status.DELIVERED)
            self.assertEqual(is_user_eligible_for_promo(self.coupon, self.reader), number == 2)


class AccountStateTests(FinanceFixture, TestCase):
    def test_local_new_year_and_repeat_completion(self):
        boundary = datetime(timezone.localdate().year - 1, 12, 31, 18, 31, tzinfo=UTC)
        ReadingList.objects.create(user=self.reader, book=self.book, status="COMPLETED", completed_at=boundary)
        metrics = set_reading_status(self.reader, self.book.pk, "COMPLETED")
        self.assertEqual(ReadingList.objects.get().completed_at, boundary)
        for ctx in (metrics, get_my_library_context(self.reader), get_user_profile_context(self.reader)):
            self.assertEqual(ctx["completed_this_year"], 1)
        set_reading_status(self.reader, self.book.pk, "READING")
        self.assertIsNone(ReadingList.objects.get().completed_at)

    def test_default_changes_invalidate_old_versions_and_delete_promotes_fallback(self):
        data = dict(recipient_name="Anita Singh", address_line="24 Reading Street", city="Mumbai",
                    state="Maharashtra", pincode="400001", phone_number="9876543210")
        first = save_user_address(self.reader, data)
        second = save_user_address(self.reader, dict(data, label="Work"))
        set_default_address(self.reader, second.pk)
        for version in (None, first.version_token):
            with self.assertRaises(ValidationError):
                save_user_address(self.reader, data, first.pk, version)
        self.assertEqual(UserAddress.objects.get(is_default=True).pk, second.pk)
        delete_user_address(self.reader, second.pk)
        self.assertEqual(UserAddress.objects.get(is_default=True).pk, first.pk)
        self.assertEqual(self.reader.address, first.formatted_address)

    def test_identity_changes_on_session_rotation_and_history_is_private(self):
        self.client.force_login(self.reader)
        path = reverse("core:state")
        Notification.objects.create(user=self.reader, title="Own message", message="Updated")
        state = self.client.get(path).json()
        self.assertIn("Own message", state["bell"])
        self.assertIn('name="csrfmiddlewaretoken"', state["bell"])
        self.assertIn('name="submission_token"', state["bell"])
        self.assertEqual(state["unread_notification_count"], 1)
        self.assertIn("notification-bell-wrapper", state["bell"])
        self.client.logout()
        self.assertEqual(self.client.get(path).json()["identity"], "guest")
        self.client.force_login(self.reader)
        self.assertNotEqual(state["identity"], self.client.get(path).json()["identity"])
        Notification.objects.create(user=self.other, title="Private title", message="Private message")
        self.assertNotContains(self.client.get(reverse("dashboard:notifications")), "Private title")

    def test_admin_promotion_form_ids_and_edit_row_contract(self):
        self.reader.is_superuser = True
        self.reader.role = User.Role.ADMIN
        self.reader.save(update_fields=["is_superuser", "role"])
        self.client.force_login(self.reader)
        page = self.client.get(reverse("dashboard:manage_promotions"))
        self.assertEqual(page.status_code, 200)
        ids = re.findall(r'\sid="([^"]+)"', page.content.decode())
        self.assertIn("id_offer-title", ids)
        self.assertIn("id_coupon-code", ids)
        self.assertEqual(len(ids), len(set(ids)))
        row = self.client.get(reverse("dashboard:manage_genre_edit", args=[self.book.genre_id]), **AJAX)
        self.assertEqual(row["X-Partial"], "replace")
        self.assertTrue(row.content.strip().startswith(b"<tr "))

    def test_stock_alerts_only_on_downward_threshold_crossings(self):
        User.objects.filter(pk=self.other.pk).update(role=User.Role.ADMIN)
        for previous, stock in [(6, 5), (5, 4), (4, 0), (0, 1), (1, 1)]:
            self.book.stock = stock
            notify_book_stock_alert(self.book, previous)
        self.assertEqual(Notification.objects.filter(user=self.other).count(), 2)
