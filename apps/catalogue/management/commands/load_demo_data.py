"""Idempotent offline loader pouring demo_data/*.json into SQLite or PostgreSQL."""

from __future__ import annotations

import calendar
import json
import os
import re
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Q
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import UserAddress
from apps.catalogue.covers import build_book_cover_data_uri
from apps.catalogue.models import Author, Book, Genre, Review
from apps.core.validators import (
    validate_address_line,
    validate_book_description,
    validate_book_title,
    validate_city,
    validate_indian_mobile,
    validate_indian_pincode,
    validate_isbn13,
    validate_non_negative_stock,
    validate_page_count,
    validate_person_name,
    validate_positive_price,
    validate_rating,
    validate_reading_goal,
    validate_review_comment,
    validate_state,
    validate_username,
)
from apps.dashboard.models import Notification
from apps.orders.models import Cart, Coupon, Offer, Order, OrderItem, Payment
from apps.reading.models import ReadingList, Wishlist

User = get_user_model()


def _read_json(path: Path) -> Any:
    if not path.exists():
        raise CommandError(f"Missing required demo fixture file: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _resolve_completed_at(month: int | None, day: int | None) -> datetime | None:
    """Resolve a deterministic timestamp in the current calendar year <= today."""
    if not month or not day:
        return None
    today = timezone.localdate()
    clamped_month = min(max(1, int(month)), today.month)
    max_day = calendar.monthrange(today.year, clamped_month)[1]
    clamped_day = min(max(1, int(day)), max_day)
    if clamped_month == today.month:
        clamped_day = min(clamped_day, today.day)
    target_dt = datetime.combine(date(today.year, clamped_month, clamped_day), time(18, 30))
    return timezone.make_aware(target_dt, timezone.get_current_timezone())


def _resolve_anchor_dt(anchor: datetime, days_ago: int, minute_offset: int = 0) -> datetime:
    return anchor - timedelta(days=int(days_ago)) + timedelta(minutes=minute_offset)


class Command(BaseCommand):
    """Idempotently load demo_data/*.json into the configured database without network calls."""

    help = "Load committed demo_data/*.json fixtures idempotently into SQLite or PostgreSQL."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--data-dir",
            default=str(Path(settings.BASE_DIR) / "demo_data"),
            help="Directory containing genres.json, authors.json, books.json, users_and_activity.json.",
        )
        parser.add_argument(
            "--admin-email",
            default="",
            help="Override administrator email (or set OBS_ADMIN_EMAIL).",
        )
        parser.add_argument(
            "--admin-username",
            default="",
            help="Override administrator username (or set OBS_ADMIN_USERNAME).",
        )
        parser.add_argument(
            "--admin-first-name",
            default="",
            help="Override administrator first name (or set OBS_ADMIN_FIRST_NAME).",
        )
        parser.add_argument(
            "--admin-last-name",
            default="",
            help="Override administrator last name (or set OBS_ADMIN_LAST_NAME).",
        )
        parser.add_argument(
            "--admin-only",
            action="store_true",
            help="Create/update only the administrator account without loading demo fixtures.",
        )

    def _resolve_admin_override(self, options: dict[str, Any]) -> dict[str, str] | None:
        """Read and validate custom admin details from CLI flags or OBS_ADMIN_* env vars."""
        email = (options.get("admin_email") or os.getenv("OBS_ADMIN_EMAIL", "")).strip().lower()
        username = (options.get("admin_username") or os.getenv("OBS_ADMIN_USERNAME", "")).strip()
        first_name = (
            options.get("admin_first_name") or os.getenv("OBS_ADMIN_FIRST_NAME", "")
        ).strip()
        last_name = (
            options.get("admin_last_name") or os.getenv("OBS_ADMIN_LAST_NAME", "")
        ).strip()
        password = os.getenv("OBS_ADMIN_PASSWORD", "")

        if not any([email, username, first_name, last_name, password]):
            return None

        if not email:
            raise CommandError("Admin email is required when configuring a custom administrator.")
        try:
            validate_email(email)
            validated_username = validate_username(username or "admin")
            validated_first = validate_person_name(first_name or "Store")
            validated_last = validate_person_name(last_name) if last_name else ""
        except ValidationError as exc:
            raise CommandError("; ".join(exc.messages)) from exc

        if password and len(password) < 8:
            raise CommandError("Admin password must be at least 8 characters.")

        return {
            "email": email,
            "username": validated_username,
            "first_name": validated_first,
            "last_name": validated_last,
            "password": password,
        }

    def _upsert_custom_admin(self, override: dict[str, str]) -> Any:
        """Create or update the administrator account using deployer-provided credentials."""
        existing = (
            User.objects.filter(email=override["email"]).first()
            or User.objects.filter(username=override["username"]).first()
        )
        if existing is None and not override["password"]:
            raise CommandError(
                "OBS_ADMIN_PASSWORD must be provided when creating a new administrator account."
            )

        if existing is not None:
            if not existing.is_superuser or existing.email != override["email"] or existing.username != override["username"]:
                raise CommandError("Administrator identity conflicts with an existing account.")
            admin_user = existing
            admin_user.email = override["email"]
            admin_user.username = override["username"]
            admin_user.first_name = override["first_name"]
            admin_user.last_name = override["last_name"]
            admin_user.role = User.Role.ADMIN
            admin_user.is_staff = True
            admin_user.is_superuser = True
            admin_user.is_active = True
            admin_user.save()
        else:
            admin_user = User.objects.create_user(
                username=override["username"],
                email=override["email"],
                password=override["password"],
                first_name=override["first_name"],
                last_name=override["last_name"],
                role=User.Role.ADMIN,
                is_staff=True,
                is_superuser=True,
                is_active=True,
                annual_reading_goal=24,
            )

        if override["password"]:
            admin_user.set_password(override["password"])
            admin_user.save(update_fields=["password"])

        Cart.objects.get_or_create(user=admin_user)
        return admin_user

    @transaction.atomic
    def handle(self, *args, **options) -> None:
        if not settings.ALLOW_DEMO_DATA:
            raise CommandError("Demo fixtures require DJANGO_ENV=demo and DJANGO_DEBUG=True. Use createsuperuser.")
        admin_override = self._resolve_admin_override(options)
        if options.get("admin_only"):
            if admin_override is None:
                raise CommandError(
                    "Pass --admin-email (and OBS_ADMIN_PASSWORD) when using --admin-only."
                )
            admin_user = self._upsert_custom_admin(admin_override)
            self.stdout.write(
                self.style.SUCCESS(
                    f"Configured administrator account: {admin_user.email} (@{admin_user.username})"
                )
            )
            return

        data_dir = Path(options["data_dir"])
        genres_data: list[dict[str, Any]] = _read_json(data_dir / "genres.json")
        authors_data: list[dict[str, Any]] = _read_json(data_dir / "authors.json")
        books_data: list[dict[str, Any]] = _read_json(data_dir / "books.json")
        activity: dict[str, Any] = _read_json(data_dir / "users_and_activity.json")

        today_local = timezone.localdate()
        anchor_dt = timezone.make_aware(
            datetime.combine(today_local, time(11, 0)),
            timezone.get_current_timezone(),
        )

        # 1. Genres
        genres_by_slug: dict[str, Genre] = {}
        for g in genres_data:
            genre, _ = Genre.objects.update_or_create(
                slug=g["slug"],
                defaults={
                    "name": g["name"],
                    "description": g.get("description", ""),
                },
            )
            genres_by_slug[genre.slug] = genre

        # 2. Authors
        authors_by_name: dict[str, Author] = {}
        for a in authors_data:
            author, _ = Author.objects.update_or_create(
                name=a["name"],
                defaults={"bio": a.get("bio", "")},
            )
            authors_by_name[author.name] = author

        # 3. Books
        books_by_slug: dict[str, Book] = {}
        for b in books_data:
            genre = genres_by_slug[b["genre"]]
            author = authors_by_name[b["author"]]
            isbn = validate_isbn13(b["isbn"])
            title = validate_book_title(b["title"])
            description = validate_book_description(b["description"])
            price = validate_positive_price(b["price"])
            mrp = validate_positive_price(b["mrp"]) if b.get("mrp") else None
            if mrp is not None and mrp < price:
                mrp = price
            stock = validate_non_negative_stock(b["stock"])
            page_count = validate_page_count(b["page_count"])
            pub_date = (
                date.fromisoformat(b["publication_date"])
                if b.get("publication_date")
                else None
            )
            cover_url = (b.get("cover_url") or "").strip()
            if not re.fullmatch(r"/static/images/covers/[0-9]{13}\.(?:jpg|jpeg|png|webp)", cover_url):
                cover_url = ""
            if cover_url:
                rel_static = cover_url.removeprefix("/static/")
                static_file = Path(settings.BASE_DIR) / "static" / rel_static
                cover_url = static(rel_static) if static_file.exists() else ""
            if not cover_url:
                cover_url = build_book_cover_data_uri(
                    title=title,
                    author_name=author.name,
                    genre_slug=genre.slug,
                    genre_name=genre.name,
                    isbn=isbn,
                )

            book, _ = Book.objects.update_or_create(
                isbn=isbn,
                defaults={
                    "title": title,
                    "slug": b["slug"],
                    "author": author,
                    "genre": genre,
                    "publisher_name": b.get("publisher_name", ""),
                    "mrp": mrp,
                    "price": price,
                    "stock": stock,
                    "cover_url": cover_url,
                    "publication_date": pub_date,
                    "language": b.get("language", "English"),
                    "page_count": page_count,
                    "description": description,
                },
            )
            books_by_slug[book.slug] = book

        # 4. Users & Addresses
        users_by_email: dict[str, Any] = {}
        existing_custom_admin = (
            User.objects.filter(Q(role=User.Role.ADMIN) | Q(is_superuser=True))
            .exclude(email="admin@booksystem.local")
            .order_by("id")
            .first()
        )
        active_admin_email = "admin@booksystem.local"
        custom_admin_mode = False
        address_count = 0

        for u in activity["users"]:
            template_email = u["email"].strip().lower()
            if u["role"] == "ADMIN":
                if admin_override is not None:
                    admin_user = self._upsert_custom_admin(admin_override)
                    admin_user.favorite_genres.set(
                        [
                            genres_by_slug[slug]
                            for slug in u.get("favorite_genres", [])
                            if slug in genres_by_slug
                        ]
                    )
                    users_by_email[admin_user.email] = admin_user
                    users_by_email[template_email] = admin_user
                    active_admin_email = admin_user.email
                    custom_admin_mode = True
                    continue
                if existing_custom_admin is not None:
                    Cart.objects.get_or_create(user=existing_custom_admin)
                    users_by_email[existing_custom_admin.email] = existing_custom_admin
                    users_by_email[template_email] = existing_custom_admin
                    active_admin_email = existing_custom_admin.email
                    custom_admin_mode = True
                    continue

            email = template_email
            username = validate_username(u["username"])
            first_name = validate_person_name(u["first_name"])
            last_name = validate_person_name(u["last_name"])
            goal = validate_reading_goal(u["annual_reading_goal"])

            user, _ = User.objects.update_or_create(
                email=email,
                defaults={
                    "username": username,
                    "first_name": first_name,
                    "last_name": last_name,
                    "role": u["role"],
                    "is_staff": bool(u["is_staff"]),
                    "is_superuser": bool(u["is_superuser"]),
                    "is_active": True,
                    "annual_reading_goal": goal,
                },
            )
            user.set_password(u["password"])
            user.save(update_fields=["password"])
            user.favorite_genres.set(
                [genres_by_slug[slug] for slug in u.get("favorite_genres", []) if slug in genres_by_slug]
            )
            Cart.objects.get_or_create(user=user)

            default_formatted = ""
            for addr in u.get("addresses", []):
                cleaned_addr = {
                    "recipient_name": validate_person_name(addr["recipient_name"]),
                    "phone_number": validate_indian_mobile(addr["phone_number"]),
                    "address_line": validate_address_line(addr["address_line"]),
                    "city": validate_city(addr["city"]),
                    "state": validate_state(addr["state"]),
                    "pincode": validate_indian_pincode(addr["pincode"]),
                    "is_default": bool(addr.get("is_default", False)),
                }
                saved_addr, _ = UserAddress.objects.update_or_create(
                    user=user,
                    label=addr["label"],
                    defaults=cleaned_addr,
                )
                address_count += 1
                if saved_addr.is_default or not default_formatted:
                    default_formatted = saved_addr.formatted_address

            if default_formatted and user.address != default_formatted:
                user.address = default_formatted
                user.save(update_fields=["address"])

            users_by_email[email] = user

        # 5. Reviews
        for idx, r in enumerate(activity.get("reviews", [])):
            user = users_by_email[r["user_email"]]
            book = books_by_slug[r["book_slug"]]
            review, _ = Review.objects.update_or_create(
                user=user,
                book=book,
                defaults={
                    "rating": validate_rating(r["rating"]),
                    "comment": validate_review_comment(r["comment"]),
                },
            )
            target_created = _resolve_anchor_dt(anchor_dt, r.get("days_ago", 7), idx % 45)
            Review.objects.filter(pk=review.pk).update(created_at=target_created)

        # 6. Reading Lists & Wishlists
        for entry in activity.get("reading_lists", []):
            user = users_by_email[entry["user_email"]]
            book = books_by_slug[entry["book_slug"]]
            status = entry["status"]
            completed_at = (
                _resolve_completed_at(entry.get("completed_month"), entry.get("completed_day"))
                if status == ReadingList.Status.COMPLETED
                else None
            )
            ReadingList.objects.update_or_create(
                user=user,
                book=book,
                defaults={
                    "status": status,
                    "completed_at": completed_at,
                },
            )

        for wish in activity.get("wishlists", []):
            user = users_by_email[wish["user_email"]]
            book = books_by_slug[wish["book_slug"]]
            Wishlist.objects.get_or_create(user=user, book=book)

        # 7. Offers & Coupons
        for offer_data in activity.get("offers", []):
            valid_from = anchor_dt + timedelta(days=int(offer_data["valid_from_offset_days"]))
            valid_until = anchor_dt + timedelta(days=int(offer_data["valid_until_offset_days"]))
            genre = (
                genres_by_slug[offer_data["genre_slug"]]
                if offer_data.get("genre_slug")
                else None
            )
            book = (
                books_by_slug[offer_data["book_slug"]]
                if offer_data.get("book_slug")
                else None
            )
            offer, _ = Offer.objects.update_or_create(
                title=offer_data["title"],
                defaults={
                    "badge_text": offer_data["badge_text"],
                    "scope": offer_data["scope"],
                    "genre": genre,
                    "book": book,
                    "target_segment": offer_data["target_segment"],
                    "discount_type": offer_data["discount_type"],
                    "discount_value": Decimal(offer_data["discount_value"]),
                    "valid_from": valid_from,
                    "valid_until": valid_until,
                    "is_active": bool(offer_data["is_active"]),
                },
            )
            offer.allowed_users.set(
                [users_by_email[e] for e in offer_data.get("allowed_user_emails", []) if e in users_by_email]
            )

        coupons_by_code: dict[str, Coupon] = {}
        for coupon_data in activity.get("coupons", []):
            valid_from = anchor_dt + timedelta(days=int(coupon_data["valid_from_offset_days"]))
            valid_until = anchor_dt + timedelta(days=int(coupon_data["valid_until_offset_days"]))
            max_disc = (
                Decimal(coupon_data["max_discount_amount"])
                if coupon_data.get("max_discount_amount") is not None
                else None
            )
            coupon, _ = Coupon.objects.update_or_create(
                code=coupon_data["code"],
                defaults={
                    "description": coupon_data["description"],
                    "visibility": coupon_data["visibility"],
                    "target_segment": coupon_data["target_segment"],
                    "discount_type": coupon_data["discount_type"],
                    "discount_value": Decimal(coupon_data["discount_value"]),
                    "min_order_amount": Decimal(coupon_data["min_order_amount"]),
                    "max_discount_amount": max_disc,
                    "usage_limit": coupon_data.get("usage_limit"),
                    "per_user_limit": int(coupon_data["per_user_limit"]),
                    "valid_from": valid_from,
                    "valid_until": valid_until,
                    "is_active": bool(coupon_data["is_active"]),
                },
            )
            coupon.allowed_users.set(
                [users_by_email[e] for e in coupon_data.get("allowed_user_emails", []) if e in users_by_email]
            )
            coupons_by_code[coupon.code] = coupon

        # 8. Orders, OrderItems & Payments
        orders_by_ref: dict[str, Order] = {}
        for idx, o in enumerate(activity.get("orders", [])):
            user = users_by_email[o["user_email"]]
            coupon = coupons_by_code.get(o["coupon_code"]) if o.get("coupon_code") else None
            subtotal = Decimal(o["subtotal_amount"])
            discount = Decimal(o["discount_amount"])
            delivery_fee = Decimal(o["delivery_fee"])
            total = Decimal(o["total_amount"])
            pay_info = o["payment"]
            tx_id = pay_info.get("transaction_id", "")

            existing_order = None
            if tx_id and tx_id != "CANCELLED":
                existing_order = Order.objects.filter(
                    user=user,
                    payment__transaction_id=tx_id,
                ).first()
            if existing_order is None:
                existing_order = Order.objects.filter(
                    user=user,
                    subtotal_amount=subtotal,
                    discount_amount=discount,
                    delivery_fee=delivery_fee,
                    total_amount=total,
                    status=o["status"],
                    payment_method=o["payment_method"],
                    shipping_address=o["shipping_address"],
                ).first()

            target_order_date = _resolve_anchor_dt(anchor_dt, o["days_ago"], idx)

            if existing_order is not None:
                order = existing_order
                order.subtotal_amount = subtotal
                order.discount_amount = discount
                order.delivery_fee = delivery_fee
                order.total_amount = total
                order.coupon = coupon
                order.status = o["status"]
                order.payment_method = o["payment_method"]
                order.shipping_address = o["shipping_address"]
                order.save()
                order.items.all().delete()
            else:
                order = Order.objects.create(
                    user=user,
                    subtotal_amount=subtotal,
                    discount_amount=discount,
                    delivery_fee=delivery_fee,
                    total_amount=total,
                    coupon=coupon,
                    status=o["status"],
                    payment_method=o["payment_method"],
                    shipping_address=o["shipping_address"],
                )

            Order.objects.filter(pk=order.pk).update(order_date=target_order_date)

            for item in o["items"]:
                OrderItem.objects.create(
                    order=order,
                    book=books_by_slug[item["book_slug"]],
                    quantity=int(item["quantity"]),
                    unit_price=Decimal(item["unit_price"]),
                    sub_total=Decimal(item["sub_total"]),
                )

            paid_at = target_order_date + timedelta(minutes=2) if pay_info.get("paid") else None
            Payment.objects.update_or_create(
                order=order,
                defaults={
                    "transaction_id": tx_id,
                    "amount": Decimal(pay_info["amount"]),
                    "status": {
                        "FAILED": Payment.Status.CANCELLED,
                        "PENDING": Payment.Status.PENDING,
                        "COMPLETED": Payment.Status.SIMULATED,
                    }[pay_info["status"]],
                    "paid_at": paid_at,
                },
            )
            orders_by_ref[o["ref"]] = order

        # Sync coupon used_count deterministically from actual non-cancelled orders
        for coupon in coupons_by_code.values():
            used = Order.objects.filter(coupon=coupon).exclude(status=Order.Status.CANCELLED).count()
            if coupon.used_count != used:
                coupon.used_count = used
                coupon.save(update_fields=["used_count"])

        # 9. Notifications
        for idx, n in enumerate(activity.get("notifications", [])):
            user = users_by_email[n["user_email"]]
            link_type = n.get("link_type", "")
            link_ref = n.get("link_ref", "")
            link = ""
            if link_type == "order" and link_ref in orders_by_ref:
                link = reverse("orders:order_detail", kwargs={"order_id": orders_by_ref[link_ref].pk})
            elif link_type == "book_edit" and link_ref in books_by_slug:
                link = reverse("dashboard:manage_book_edit", kwargs={"book_id": books_by_slug[link_ref].pk})
            elif link_type == "manage_orders":
                link = reverse("dashboard:manage_orders")

            notif, _ = Notification.objects.update_or_create(
                user=user,
                title=n["title"][:120],
                category=n["category"],
                defaults={
                    "message": n["message"][:280],
                    "link": link[:255],
                    "is_read": bool(n.get("is_read", False)),
                },
            )
            target_created = _resolve_anchor_dt(anchor_dt, n.get("days_ago", 1), idx % 30)
            Notification.objects.filter(pk=notif.pk).update(created_at=target_created)

        self._print_summary_table(
            admin_email=active_admin_email,
            custom_admin_mode=custom_admin_mode,
        )

    def _print_summary_table(
        self,
        *,
        admin_email: str = "admin@booksystem.local",
        custom_admin_mode: bool = False,
    ) -> None:
        rows = [
            ("Genres", Genre.objects.count()),
            ("Authors", Author.objects.count()),
            ("Books", Book.objects.count()),
            ("Users", User.objects.count()),
            ("Saved Addresses", UserAddress.objects.count()),
            ("Reviews", Review.objects.count()),
            ("Reading Entries", ReadingList.objects.count()),
            ("Wishlists", Wishlist.objects.count()),
            ("Orders", Order.objects.count()),
            ("Payments", Payment.objects.count()),
            ("Offers", Offer.objects.count()),
            ("Coupons", Coupon.objects.count()),
            ("Notifications", Notification.objects.count()),
        ]
        border = "+----------------------+----------+"
        self.stdout.write("")
        self.stdout.write(border)
        self.stdout.write("| Demo Entity          |    Count |")
        self.stdout.write(border)
        for label, count in rows:
            self.stdout.write(f"| {label:<20} | {count:>8} |")
        self.stdout.write(border)
        if custom_admin_mode:
            summary_msg = f"Demo dataset loaded successfully. Admin account: {admin_email}"
        else:
            summary_msg = (
                "Demo dataset loaded successfully. "
                "Logins: admin@booksystem.local / Admin@12345, reader@booksystem.local / Reader@12345"
            )
        self.stdout.write(self.style.SUCCESS(summary_msg))
