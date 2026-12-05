"""Unit and integration tests for Module 2: authentication, profile, and genre preferences."""

from io import StringIO

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.accounts.services import register_customer, update_user_profile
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

    def test_login_supports_email_and_username_and_shows_demo_box(self) -> None:
        login_page = self.client.get(reverse("accounts:login"))
        self.assertEqual(login_page.status_code, 200)
        self.assertContains(login_page, "reader@booksystem.local")
        self.assertContains(login_page, "Reader@12345")
        self.assertContains(login_page, "admin@booksystem.local")
        self.assertContains(login_page, "Admin@12345")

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

    def test_profile_view_requires_login_and_updates_preferences(self) -> None:
        profile_url = reverse("accounts:profile")
        anon_res = self.client.get(profile_url)
        self.assertRedirects(anon_res, f"{reverse('accounts:login')}?next={profile_url}")

        self.client.login(username="reader", password="Reader@12345")
        self_help = Genre.objects.get(slug="self-help")
        update_res = self.client.post(
            profile_url,
            {
                "first_name": "Aarav",
                "last_name": "Kulkarni",
                "email": "reader@booksystem.local",
                "address": "14 Reading Room Road",
                "annual_reading_goal": 25,
                "favorite_genres": [self_help.pk],
            },
        )
        self.assertRedirects(update_res, profile_url)

        user = User.objects.get(email="reader@booksystem.local")
        self.assertEqual(user.address, "14 Reading Room Road")
        self.assertEqual(user.annual_reading_goal, 25)
        self.assertEqual(list(user.favorite_genres.values_list("slug", flat=True)), ["self-help"])

    def test_navbar_reflects_authentication_state(self) -> None:
        anon_home = self.client.get(reverse("catalogue:home"))
        self.assertContains(anon_home, reverse("accounts:login"))
        self.assertContains(anon_home, reverse("accounts:register"))
        self.assertNotContains(anon_home, reverse("accounts:logout"))

        self.client.login(username="reader", password="Reader@12345")
        auth_home = self.client.get(reverse("catalogue:home"))
        self.assertContains(auth_home, reverse("reading:my_library"))
        self.assertContains(auth_home, reverse("accounts:profile"))
        self.assertContains(auth_home, reverse("accounts:logout"))
