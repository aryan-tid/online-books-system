"""Security regressions for production settings, authorization and form boundaries."""

import json
import os
import runpy
import secrets
import sys
from unittest.mock import patch

from django.contrib.auth.models import Permission
from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django_otp.oath import totp
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.accounts.models import User
from apps.accounts.services import bootstrap_admin, enroll_admin_device, update_user_profile
from apps.catalogue.models import Author, Book, Genre
from apps.dashboard.models import Notification, OperationLog
from apps.dashboard.services import toggle_user_role
from apps.orders.forms import CheckoutForm
from apps.orders.models import CartItem
from apps.reading.models import ReadingList

from .testing import form_token


class ProductionSettingsTests(SimpleTestCase):
    def settings_for(self, **overrides):
        env = {
            "DJANGO_SECRET_KEY": secrets.token_hex(48),
            "DJANGO_ALLOWED_HOSTS": "books.example.org",
            "DATABASE_URL": "postgresql:///books",
            "CACHE_URL": "redis://localhost:6379/1",
            **overrides,
        }
        with patch.dict(os.environ, env, clear=True), patch.object(sys, "argv", ["gunicorn"]), patch("dotenv.load_dotenv"):
            return runpy.run_path("config/settings.py")

    def test_fail_closed(self):
        for name, value in [
            ("DJANGO_DEBUG", "true"), ("DJANGO_SECRET_KEY", ""), ("DJANGO_SECRET_KEY", "change-me" * 10),
            ("DATABASE_URL", ""), ("DATABASE_URL", "sqlite:///x"), ("CACHE_URL", ""),
            ("DJANGO_ALLOWED_HOSTS", "*"), ("DJANGO_ALLOWED_HOSTS", "localhost"),
            ("DJANGO_CSRF_TRUSTED_ORIGINS", "http://books.example.org"),
            ("DJANGO_TRUSTED_PROXY_COUNT", "-1"), ("DJANGO_SECURE_SSL_REDIRECT", "False"),
            ("DJANGO_COOKIE_SECURE", "false"), ("DJANGO_CSP_ENFORCE", "false"),
            ("DJANGO_SECURE_HSTS_SECONDS", "0"), ("DJANGO_HSTS_PRELOAD", "true"),
        ]:
            with self.subTest(setting=name), self.assertRaises(ImproperlyConfigured):
                self.settings_for(**{name: value})

    def test_only_explicit_proxy_is_trusted(self):
        defaults = self.settings_for()
        self.assertNotIn("SECURE_PROXY_SSL_HEADER", defaults)
        self.assertFalse(defaults["USE_X_FORWARDED_HOST"])
        self.assertTrue(defaults["REQUIRE_ADMIN_OTP"])
        self.assertTrue(defaults["SESSION_COOKIE_SECURE"])
        self.assertTrue(defaults["CSRF_COOKIE_SECURE"])
        self.assertFalse(defaults["ALLOW_DEMO_DATA"])
        proxy = self.settings_for(DJANGO_TRUSTED_PROXY_COUNT="1")
        self.assertEqual(proxy["SECURE_PROXY_SSL_HEADER"], ("HTTP_X_FORWARDED_PROTO", "https"))


class BoundaryTests(TestCase):
    def setUp(self):
        cache.clear()
        self.reader = User.objects.create_user(username="reader", email="reader@example.org", password="Read-books-24")
        self.client.force_login(self.reader)
        self.book = Book.objects.create(title="Learning", isbn="9781234567897", slug="learn", price=600, stock=4,
                                        author=Author.objects.create(name="Author"),
                                        genre=Genre.objects.create(name="Books", slug="books"))

    def test_stale_profile_cannot_restore_privileges_or_replace_password(self):
        User.objects.filter(pk=self.reader.pk).update(is_active=False, role="ADMIN", password="changed")
        update_user_profile(self.reader, {"first_name": "Meera", "role": "CUSTOMER", "is_active": True})
        self.reader.refresh_from_db()
        self.assertEqual((self.reader.is_active, self.reader.role, self.reader.password), (False, "ADMIN", "changed"))

    def test_staff_and_unprivileged_admin_cannot_export_or_edit(self):
        self.reader.is_staff = True
        self.reader.save()
        portal = reverse("dashboard:manage_overview")
        export = reverse("dashboard:manage_report_export")
        self.assertEqual(self.client.get("/admin/").status_code, 404)
        self.assertEqual(self.client.get(portal).status_code, 403)
        self.reader.role = User.Role.ADMIN
        self.reader.save()
        self.assertEqual(self.client.get(portal).status_code, 200)
        self.assertEqual(self.client.get(export).status_code, 403)
        self.assertEqual(self.client.get(reverse("dashboard:manage_users")).status_code, 403)
        self.assertEqual(self.client.post(reverse("dashboard:manage_book_stock", args=[self.book.pk])).status_code, 403)
        self.reader.user_permissions.add(Permission.objects.get(codename="export_reports"))
        self.assertEqual(self.client.get(export).status_code, 200)
        root = User.objects.create_superuser(username="root", email="root@example.org")
        self.reader.user_permissions.add(Permission.objects.get(codename="manage_accounts"))
        with self.assertRaises(ValidationError):
            toggle_user_role(self.reader, root.pk, User.Role.CUSTOMER)
        inactive = User.objects.create(username="inactive", email="inactive@example.org",
                                       role=User.Role.ADMIN, is_active=False)
        with self.assertRaises(ValidationError):
            toggle_user_role(self.reader, inactive.pk, User.Role.CUSTOMER)
        edit = reverse("dashboard:manage_user_edit", args=[inactive.pk])
        self.assertEqual(self.client.get(edit).status_code, 403)
        self.assertNotContains(self.client.get(reverse("dashboard:manage_users")), edit)
        root.refresh_from_db()
        self.assertTrue(root.is_superuser)

    def test_all_management_routes_require_portal_and_action_permissions(self):
        from apps.dashboard.urls import urlpatterns

        self.reader.is_staff = True
        self.reader.save()
        routes = {
            route.name: reverse("dashboard:" + route.name, args=[self.book.pk] if route.pattern.converters else [])
            for route in urlpatterns if route.name.startswith("manage_")
        }
        for name, url in routes.items():
            with self.subTest(role="staff", route=name):
                self.assertEqual(self.client.get(url).status_code, 403)
        self.reader.role = User.Role.ADMIN
        self.reader.save()
        for name, url in routes.items():
            if name in {"manage_overview", "manage_books"}:
                continue
            with self.subTest(role="read-only", route=name):
                self.assertEqual(self.client.post(url).status_code, 403)
        self.reader.user_permissions.add(Permission.objects.get(codename="manage_catalogue"))
        empty = self.client.get(routes["manage_books"], {"q": "no-results"})
        self.assertNotContains(empty, routes["manage_book_create"])
        self.assertEqual(self.client.get(routes["manage_book_edit"]).status_code, 200)
        self.assertEqual(self.client.get(routes["manage_book_create"]).status_code, 403)
        self.assertEqual(self.client.post(routes["manage_book_stock"]).status_code, 403)
        self.reader.user_permissions.add(Permission.objects.get(codename="manage_stock"))
        self.assertEqual(self.client.get(routes["manage_book_create"]).status_code, 200)
        self.reader.user_permissions.add(Permission.objects.get(codename="manage_orders"))
        self.assertEqual(self.client.get(routes["manage_orders"]).status_code, 200)
        self.assertEqual(self.client.get(routes["manage_report_export"]).status_code, 403)
        self.reader.user_permissions.add(Permission.objects.get(codename="export_reports"))
        self.assertEqual(self.client.post(routes["manage_report_export"]).status_code, 405)

    @override_settings(REQUIRE_ADMIN_OTP=True)
    def test_privileged_login_requires_fresh_device_code(self):
        self.reader.role = User.Role.ADMIN
        self.reader.save()
        portal = reverse("dashboard:manage_overview")
        self.assertEqual(self.client.get(portal).status_code, 403)
        self.client.logout()
        url = reverse("accounts:login")
        credentials = {"username": self.reader.username, "password": "Read-books-24"}
        self.assertContains(self.client.post(url, credentials), "current administrator code")
        device = TOTPDevice(name="Administrator")
        with patch("time.time", return_value=1800000000), patch("django_otp.oath.time", return_value=1800000000):
            enroll_admin_device(self.reader.username, device, str(totp(device.bin_key)), replace=False)
        with patch("time.time", return_value=1800000030), patch("django_otp.oath.time", return_value=1800000030):
            credentials["admin_code"] = f"{totp(device.bin_key):06d}"
            self.assertRedirects(self.client.post(url, credentials), portal)
            self.client.logout()
            self.assertContains(self.client.post(url, credentials), "current administrator code")

    @override_settings(ALLOW_DEMO_DATA=False)
    def test_seed_commands_and_bootstrap_cannot_promote_an_existing_reader(self):
        for command in ("seed_books", "load_demo_data"):
            with self.assertRaises(CommandError):
                call_command(command)
        with self.assertRaises(ValidationError):
            bootstrap_admin(username="reader", email="other@example.org", password=secrets.token_hex(20),
                            first_name="Store", last_name="")
        self.reader.refresh_from_db()
        self.assertFalse(self.reader.is_superuser)

    def test_invalid_json_never_adds_updates_or_removes(self):
        shelf = ReadingList.objects.create(user=self.reader, book=self.book)
        add = reverse("orders:add_to_cart", args=[self.book.pk])
        change = reverse("reading:set_reading_status", args=[self.book.pk])
        for value in ["{", "null", "[]", "{}", '{"quantity":false}', '{"quantity":1.5}', '{"status":null}']:
            for url in (add, change):
                self.assertEqual(self.client.post(url, value, content_type="application/json").status_code, 400)
        self.assertFalse(CartItem.objects.exists())
        self.assertTrue(ReadingList.objects.filter(pk=shelf.pk).exists())
        form = CheckoutForm({"shipping_address": "Free text", "payment_method": "COD", "expected_total": "0"},
                            user=self.reader)
        self.assertFalse(form.is_valid())

    def test_mark_all_requires_explicit_intent(self):
        notice = Notification.objects.create(user=self.reader, title="Hi", message="Hello")
        path = reverse("dashboard:notifications_mark_read")
        token = form_token(self.client.get("/").content.decode(), path)
        for data in ({}, {"notification_id": "bad"}, {"notification_id": "1", "mark_all": "1"}):
            self.assertEqual(self.client.post(path, {"submission_token": token, **data}).status_code, 400)
        notice.refresh_from_db()
        self.assertFalse(notice.is_read)

    def test_cart_redirects_and_nested_login_next(self):
        for action in ("apply_coupon", "remove_coupon"):
            response = self.client.post(reverse("orders:" + action), {"next": "//other.example"},
                                        HTTP_REFERER="https://other.example")
            self.assertRedirects(response, reverse("orders:cart"), fetch_redirect_response=False)
        self.client.logout()
        response = self.client.get("/manage/books/?q=ink&stock=low")
        self.assertIn("next=/manage/books/%3Fq%3Dink%26stock%3Dlow", response.url)

    def test_csp_input_and_logging(self):
        url = reverse("core:csp_report")
        for data in ("null", "42", '["body"]', '{"body":[]}', '{"effectiveDirective":"x\\ny"}', "[" * 2000):
            self.assertEqual(self.client.post(url, data, content_type="application/reports+json").status_code, 400)
        payload = [{"body": {"effectiveDirective": "style-src", "sample": "private", "documentURL": "?secret"}}]
        with self.assertLogs("obs.security") as logs:
            response = self.client.post(url, json.dumps(payload), content_type="application/reports+json")
        self.assertEqual(response.status_code, 204)
        self.assertEqual(logs.output, ["WARNING:obs.security:CSP violation directive=style-src"])

    def test_session_action_and_target_binding_and_expiry(self):
        self.reader.role = User.Role.ADMIN
        self.reader.save()
        self.reader.user_permissions.add(Permission.objects.get(codename="manage_stock"))
        path = reverse("dashboard:manage_book_stock", args=[self.book.pk])
        page = reverse("dashboard:manage_books")
        data = {"submission_token": form_token(self.client.get(page).content.decode(), path), "delta": "1"}
        self.assertEqual(self.client.post(path.replace(f"/{self.book.pk}/", "/99999/"), data).status_code, 409)
        self.assertEqual(self.client.post(reverse("accounts:profile"), data).status_code, 409)
        with patch("apps.core.idempotency.TOKEN_LIFETIME", -1):
            self.assertContains(self.client.post(path, data), "expired", status_code=409)
        self.client.logout()
        self.client.force_login(self.reader)
        self.assertEqual(self.client.post(path, data).status_code, 409)
        data["submission_token"] = form_token(self.client.get(page).content.decode(), path)
        self.assertEqual(self.client.post(path, data).status_code, 302)
        self.assertEqual(self.client.post(path, data).status_code, 409)
        self.assertEqual(OperationLog.objects.get(actor_id=self.reader.pk).stock_delta, 1)

    def test_budget_covers_account_across_addresses_and_returns_retry_after(self):
        for index in range(13):
            response = self.client.post(reverse("orders:apply_coupon"), {"coupon_code": "unknown"},
                                        REMOTE_ADDR=f"192.0.2.{index}")
        self.assertEqual(response.status_code, 429)
        self.assertGreater(int(response["Retry-After"]), 0)
