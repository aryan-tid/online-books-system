"""Unit and integration tests for Module 2: authentication, profile, and genre preferences."""

import re
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.core.testing import form_token

from apps.accounts.models import UserAddress
from apps.accounts.services import (
    delete_user_address,
    register_customer,
    save_user_address,
    set_default_address,
    update_user_profile,
)
from apps.catalogue.models import Genre
from apps.orders.models import Cart

User = get_user_model()


class AccountsServiceTests(TestCase):
    """Verify service-layer registration, Cart creation, and profile updates."""

    @classmethod
    def setUpTestData(cls) -> None:
        call_command("seed_books", stdout=StringIO())

    def test_register_customer_creates_user_genres_and_empty_cart(self) -> None:
        genres = Genre.objects.filter(slug__in=["programming", "fiction"])
        user = register_customer(
            {
                "first_name": "Meera Joshi",
                "username": "meera_j",
                "email": "MEERA@Example.com",
                "password": "StrongPassword!23",
                "favorite_genres": genres,
            }
        )

        self.assertEqual(user.role, User.Role.CUSTOMER)
        self.assertEqual(user.email, "meera@example.com")
        self.assertTrue(user.check_password("StrongPassword!23"))
        self.assertEqual(set(user.favorite_genres.values_list("slug", flat=True)), {"programming", "fiction"})
        self.assertTrue(Cart.objects.filter(user=user).exists())
        self.assertEqual(user.cart.total_items, 0)

    def test_update_user_profile_updates_fields_and_validates_goal(self) -> None:
        user = User.objects.get(email="reader@booksystem.local")
        edu_genre = Genre.objects.get(slug="education")

        update_user_profile(
            user,
            {
                "first_name": "Aarav",
                "last_name": "Deshmukh",
                "email": "reader@booksystem.local",
                "address": "42 Bookshop Lane, Pune",
                "annual_reading_goal": 24,
                "favorite_genres": [edu_genre],
            },
        )
        user.refresh_from_db()
        self.assertEqual(user.last_name, "Deshmukh")
        self.assertEqual(user.address, "42 Bookshop Lane, Pune")
        self.assertEqual(user.annual_reading_goal, 24)
        self.assertEqual(list(user.favorite_genres.values_list("slug", flat=True)), ["education"])

        with self.assertRaises(ValidationError):
            update_user_profile(user, {"annual_reading_goal": 400})

    def test_saved_addresses_lifecycle_and_single_default_invariant(self) -> None:
        user = User.objects.get(email="reader@booksystem.local")

        home = save_user_address(
            user,
            {
                "label": "Home",
                "recipient_name": "Aarav Kulkarni",
                "phone_number": "9876543210",
                "address_line": "12 Heritage Lane",
                "city": "Pune",
                "state": "Maharashtra",
                "pincode": "411001",
                "is_default": False,
            },
        )
        # First address is automatically marked default
        self.assertTrue(home.is_default)

        # Second address with same phone number and is_default=True switches default cleanly
        hostel = save_user_address(
            user,
            {
                "label": "Hostel",
                "recipient_name": "Aarav Kulkarni",
                "phone_number": "9876543210",
                "address_line": "Room 204, Sahyadri Hostel",
                "city": "Latur",
                "state": "Maharashtra",
                "pincode": "413512",
                "is_default": True,
            },
        )
        home.refresh_from_db()
        self.assertFalse(home.is_default)
        self.assertTrue(hostel.is_default)

        # Switching default back to Home
        set_default_address(user, home.pk)
        home.refresh_from_db()
        hostel.refresh_from_db()
        self.assertTrue(home.is_default)
        self.assertFalse(hostel.is_default)

        # Deleting default promotes remaining address and keeps User.address in sync
        delete_user_address(user, home.pk)
        hostel.refresh_from_db()
        user.refresh_from_db()
        self.assertTrue(hostel.is_default)
        self.assertEqual(UserAddress.objects.filter(user=user).count(), 1)
        self.assertIn("Room 204, Sahyadri Hostel", user.address)

        delete_user_address(user, hostel.pk)
        user.refresh_from_db()
        self.assertEqual(user.address, "")


class AccountsViewTests(TestCase):
    """Verify registration, email/username login, POST-only logout, profile, and navbar."""

    @classmethod
    def setUpTestData(cls) -> None:
        call_command("seed_books", stdout=StringIO())

    def test_registration_view_creates_account_cart_and_logs_in(self) -> None:
        prog = Genre.objects.get(slug="programming")
        response = self.client.post(
            reverse("accounts:register"),
            {
                "first_name": "Kavya Rao",
                "username": "kavya_r",
                "email": "kavya@example.com",
                "password": "ArchivePassword#99",
                "favorite_genres": [prog.pk],
            },
        )
        self.assertRedirects(response, reverse("catalogue:home"))
        user = User.objects.get(email="kavya@example.com")
        self.assertEqual(user.role, User.Role.CUSTOMER)
        self.assertTrue(Cart.objects.filter(user=user).exists())
        self.assertIn("_auth_user_id", self.client.session)

    def test_login_supports_email_and_username_without_exposing_demo_credentials(self) -> None:
        login_page = self.client.get(reverse("accounts:login"))
        self.assertEqual(login_page.status_code, 200)
        self.assertNotContains(login_page, "reader@booksystem.local")
        self.assertNotContains(login_page, "Reader@12345")
        self.assertNotContains(login_page, "admin@booksystem.local")
        self.assertNotContains(login_page, "Admin@12345")
        self.assertNotContains(login_page, "fill-demo-credentials")

        # Email login
        res_email = self.client.post(
            reverse("accounts:login"),
            {"username": "reader@booksystem.local", "password": "Reader@12345"},
        )
        self.assertRedirects(res_email, reverse("catalogue:home"))
        self.client.post(reverse("accounts:logout"))

        # Username login
        res_username = self.client.post(
            reverse("accounts:login"),
            {"username": "reader", "password": "Reader@12345"},
        )
        self.assertRedirects(res_username, reverse("catalogue:home"))

    def test_logout_requires_post_and_clears_session(self) -> None:
        self.client.login(username="reader", password="Reader@12345")
        get_res = self.client.get(reverse("accounts:logout"))
        self.assertEqual(get_res.status_code, 405)
        self.assertIn("_auth_user_id", self.client.session)

        post_res = self.client.post(reverse("accounts:logout"))
        self.assertRedirects(post_res, reverse("catalogue:home"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def _get_form_token(self, url: str) -> str:
        res = self.client.get(url)
        match = re.search(r'name="submission_token"\s+value="([^"]+)"', res.content.decode("utf-8"))
        self.assertIsNotNone(match)
        return match.group(1)

    def test_profile_view_requires_login_and_updates_preferences(self) -> None:
        profile_url = reverse("accounts:profile")
        anon_res = self.client.get(profile_url)
        self.assertRedirects(anon_res, f"{reverse('accounts:login')}?next={profile_url}")

        self.client.login(username="reader", password="Reader@12345")
        self_help = Genre.objects.get(slug="self-help")
        token = self._get_form_token(profile_url)
        update_res = self.client.post(
            profile_url,
            {
                "submission_token": token,
                "first_name": "Aarav",
                "last_name": "Kulkarni",
                "email": "reader@booksystem.local",
                "annual_reading_goal": 25,
                "favorite_genres": [self_help.pk],
            },
        )
        self.assertRedirects(update_res, profile_url)

        user = User.objects.get(email="reader@booksystem.local")
        self.assertEqual(user.annual_reading_goal, 25)
        self.assertEqual(list(user.favorite_genres.values_list("slug", flat=True)), ["self-help"])

        # Free-text address field is removed from profile form (UserAddress is SSOT)
        profile_get = self.client.get(profile_url)
        self.assertNotContains(profile_get, 'name="address"')
        self.assertNotContains(profile_get, 'data-reload-on-restore')

        # AJAX profile update returns partial HTML with X-Toast-Message
        ajax_token = self._get_form_token(profile_url)
        ajax_res = self.client.post(
            profile_url,
            {
                "submission_token": ajax_token,
                "first_name": "Aarav",
                "last_name": "Deshmukh",
                "email": "reader@booksystem.local",
                "annual_reading_goal": 28,
                "favorite_genres": [self_help.pk],
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(ajax_res.status_code, 200)
        self.assertIn("X-Toast-Message", ajax_res.headers)
        self.assertContains(ajax_res, 'id="profile-form-section"')

    def test_navbar_reflects_authentication_state(self) -> None:
        anon_home = self.client.get(reverse("catalogue:home"))
        self.assertContains(anon_home, reverse("accounts:login"))
        self.assertContains(anon_home, "nav-signin-pill")
        self.assertNotContains(anon_home, reverse("accounts:logout"))

        login_page = self.client.get(reverse("accounts:login"))
        self.assertContains(login_page, reverse("accounts:register"))

        self.client.login(username="reader", password="Reader@12345")
        auth_home = self.client.get(reverse("catalogue:home"))
        self.assertContains(auth_home, reverse("reading:my_library"))
        self.assertContains(auth_home, reverse("orders:order_list"))
        self.assertContains(auth_home, reverse("accounts:profile"))
        self.assertContains(auth_home, reverse("accounts:logout"))
        self.assertContains(auth_home, "avatar-circle")
        self.assertContains(auth_home, "nav-cart-dot")

    def test_profile_address_book_views_create_edit_default_and_delete(self) -> None:
        self.client.login(username="reader", password="Reader@12345")
        profile_url = reverse("accounts:profile")

        create_res = self.client.post(
            reverse("accounts:save_address"),
            {
                "submission_token": form_token(self.client.get(profile_url).content.decode(), reverse("accounts:save_address")),
                "label": "Office",
                "recipient_name": "Aarav Kulkarni",
                "phone_number": "9123456789",
                "address_line": "Floor 3, Tech Park",
                "city": "Pune",
                "state": "Maharashtra",
                "pincode": "411057",
                "is_default": "on",
            },
        )
        self.assertEqual(create_res.status_code, 302)
        office = UserAddress.objects.get(label="Office")
        self.assertTrue(office.is_default)

        self.client.post(
            reverse("accounts:save_address"),
            {
                "submission_token": form_token(self.client.get(profile_url).content.decode(), reverse("accounts:save_address")),
                "label": "Home",
                "recipient_name": "Aarav Kulkarni",
                "phone_number": "9123456789",
                "address_line": "21 Book Street",
                "city": "Latur",
                "state": "Maharashtra",
                "pincode": "413512",
            },
        )
        home = UserAddress.objects.get(label="Home")
        self.assertFalse(home.is_default)

        # AJAX edit GET returns _address_section.html cleanly without full page
        edit_ajax = self.client.get(
            f"{profile_url}?edit_address={home.pk}",
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(edit_ajax.status_code, 200)
        self.assertContains(edit_ajax, 'id="address-book-section"')
        self.assertContains(edit_ajax, 'name="expected_updated_at"')

        self.client.post(
            reverse("accounts:set_default_address", kwargs={"address_id": home.pk}),
            {"submission_token": form_token(self.client.get(profile_url).content.decode(), reverse("accounts:set_default_address", args=[home.pk]))},
        )
        home.refresh_from_db()
        office.refresh_from_db()
        self.assertTrue(home.is_default)
        self.assertFalse(office.is_default)

        profile_res = self.client.get(profile_url)
        self.assertContains(profile_res, "Saved Delivery Addresses")
        self.assertContains(profile_res, 'data-confirm=')

        self.client.post(
            reverse("accounts:delete_address", kwargs={"address_id": home.pk}),
            {"submission_token": form_token(self.client.get(profile_url).content.decode(), reverse("accounts:delete_address", args=[home.pk]))},
        )
        self.assertFalse(UserAddress.objects.filter(pk=home.pk).exists())

        # Invalid address submission preserves typed fields and shows field errors (422 on AJAX)
        invalid_res = self.client.post(
            reverse("accounts:save_address"),
            {
                "submission_token": form_token(self.client.get(profile_url).content.decode(), reverse("accounts:save_address")),
                "label": "Campus Hostel",
                "recipient_name": "Aarav Student",
                "phone_number": "12",
                "address_line": "Block B",
                "city": "Latur",
                "state": "Maharashtra",
                "pincode": "000001",
            },
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(invalid_res.status_code, 422)
        self.assertContains(invalid_res, "Campus Hostel", status_code=422)
        self.assertContains(invalid_res, "Aarav Student", status_code=422)
        self.assertContains(invalid_res, "field-error", status_code=422)
        self.assertContains(invalid_res, "Enter a valid 10-digit Indian mobile number starting with 6-9.", status_code=422)
        self.assertContains(invalid_res, "Enter a valid 6-digit Indian PIN code.", status_code=422)

    def test_login_preserves_safe_next_across_failed_attempt_and_blocks_open_redirect(self) -> None:
        login_url = reverse("accounts:login")
        target_next = reverse("orders:checkout")

        # Initial GET embeds safe next
        get_res = self.client.get(f"{login_url}?next={target_next}")
        self.assertContains(get_res, f'name="next" value="{target_next}"')

        # Failed login POST preserves safe next in re-rendered form
        failed_res = self.client.post(
            login_url,
            {"username": "reader", "password": "WrongPassword!", "next": target_next},
        )
        self.assertEqual(failed_res.status_code, 200)
        self.assertContains(failed_res, f'name="next" value="{target_next}"')

        # Subsequent valid login redirects to preserved safe next
        ok_res = self.client.post(
            login_url,
            {"username": "reader", "password": "Reader@12345", "next": target_next},
        )
        self.assertRedirects(ok_res, target_next, fetch_redirect_response=False)

        # Open-redirect external URL is stripped/rejected
        self.client.logout()
        evil_get = self.client.get(f"{login_url}?next=https://evil.example.com/phish")
        self.assertNotContains(evil_get, "evil.example.com")
        evil_post = self.client.post(
            login_url,
            {"username": "reader", "password": "Reader@12345", "next": "https://evil.example.com/phish"},
        )
        self.assertRedirects(evil_post, reverse("catalogue:home"), fetch_redirect_response=False)

    def test_admin_login_redirects_directly_to_manage_overview_without_next(self) -> None:
        User.objects.create_user(
            username="admin_direct",
            email="admin_direct@example.com",
            password="StrongPassword!1",
            role=User.Role.ADMIN,
            is_staff=True,
        )
        login_url = reverse("accounts:login")
        admin_res = self.client.post(
            login_url,
            {"username": "admin_direct", "password": "StrongPassword!1"},
        )
        self.assertRedirects(admin_res, reverse("dashboard:manage_overview"), fetch_redirect_response=False)

        self.client.logout()
        book_list_next = reverse("catalogue:book_list")
        next_res = self.client.post(
            login_url,
            {"username": "admin_direct", "password": "StrongPassword!1", "next": book_list_next},
        )
        self.assertRedirects(next_res, book_list_next, fetch_redirect_response=False)
