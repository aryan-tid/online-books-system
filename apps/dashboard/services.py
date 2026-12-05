"""State-changing business logic for notifications and the custom Admin Operations Portal."""

from __future__ import annotations

from typing import Any

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Q
from django.db.models.deletion import ProtectedError
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from apps.catalogue.covers import build_book_cover_data_uri
from apps.catalogue.models import Author, Book, Genre
from apps.core.validators import (
    validate_non_negative_stock,
    validate_person_name,
    validate_reading_goal,
)
from apps.orders.models import Coupon, Offer, Order, Payment, PromoDiscountType, PromoTargetSegment

from .models import Notification

User = get_user_model()

ACTIVE_ORDER_STATUSES = {
    Order.Status.PLACED,
    Order.Status.PROCESSING,
    Order.Status.SHIPPED,
    Order.Status.DELIVERED,
}

ALLOWED_ORDER_TRANSITIONS: dict[str, tuple[str, ...]] = {
    Order.Status.PLACED: (
        Order.Status.PROCESSING,
        Order.Status.SHIPPED,
        Order.Status.DELIVERED,
        Order.Status.CANCELLED,
    ),
    Order.Status.PROCESSING: (
        Order.Status.SHIPPED,
        Order.Status.DELIVERED,
        Order.Status.PLACED,
        Order.Status.CANCELLED,
    ),
    Order.Status.SHIPPED: (
        Order.Status.DELIVERED,
        Order.Status.PROCESSING,
        Order.Status.PLACED,
        Order.Status.CANCELLED,
    ),
    Order.Status.DELIVERED: (
        Order.Status.SHIPPED,
        Order.Status.PROCESSING,
        Order.Status.PLACED,
        Order.Status.CANCELLED,
    ),
    Order.Status.CANCELLED: (
        Order.Status.PLACED,
        Order.Status.PROCESSING,
        Order.Status.SHIPPED,
        Order.Status.DELIVERED,
    ),
}


def notify_user(
    user: Any,
    title: str,
    message: str,
    link: str = "",
    category: str = Notification.Category.SYSTEM,
) -> Notification:
    """Create an in-app notification for a single active user."""
    return Notification.objects.create(
        user=user,
        title=title[:120],
        message=message[:280],
        link=link[:255],
        category=category,
    )


def notify_admins(
    title: str,
    message: str,
    link: str = "",
    category: str = Notification.Category.SYSTEM,
) -> list[Notification]:
    """Create in-app notifications for all active administrators."""
    admins = list(
        User.objects.filter(is_active=True).filter(
            Q(role=User.Role.ADMIN) | Q(is_staff=True)
        )
    )
    if not admins:
        return []
    records = [
        Notification(
            user=admin_user,
            title=title[:120],
            message=message[:280],
            link=link[:255],
            category=category,
        )
        for admin_user in admins
    ]
    return Notification.objects.bulk_create(records)


def notify_book_stock_alert(book: Book) -> list[Notification]:
    """Notify admins when a book reaches low-stock (<= 5) or out-of-stock (0)."""
    edit_link = reverse("dashboard:manage_book_edit", kwargs={"book_id": book.pk})
    if book.stock == 0:
        return notify_admins(
            title=f"Out of stock: {book.title}",
            message=f'"{book.title}" has reached 0 copies and needs restocking.',
            link=edit_link,
            category=Notification.Category.STOCK,
        )
    if book.stock <= 5:
        unit = "copy" if book.stock == 1 else "copies"
        return notify_admins(
            title=f"Low stock alert: {book.title}",
            message=f'"{book.title}" has only {book.stock} {unit} left in inventory.',
            link=edit_link,
            category=Notification.Category.STOCK,
        )
    return []


def mark_notification_read(user: Any, notification_id: int) -> bool:
    """Mark one notification owned by user as read; return True if updated."""
    updated = Notification.objects.filter(pk=notification_id, user=user, is_read=False).update(
        is_read=True
    )
    return updated > 0


def mark_all_notifications_read(user: Any) -> int:
    """Mark all unread notifications owned by user as read."""
    return Notification.objects.filter(user=user, is_read=False).update(is_read=True)


def _unique_book_slug(title: str, exclude_pk: int | None = None) -> str:
    """Generate a unique URL slug for a Book from its title."""
    base = slugify(title)[:240] or "archival-edition"
    candidate = base
    counter = 2
    queryset = Book.objects.all()
    if exclude_pk is not None:
        queryset = queryset.exclude(pk=exclude_pk)
    while queryset.filter(slug=candidate).exists():
        suffix = f"-{counter}"
        candidate = f"{base[:240 - len(suffix)]}{suffix}"
        counter += 1
    return candidate


def _unique_genre_slug(name: str) -> str:
    """Generate a unique URL slug for a newly created Genre."""
    base = slugify(name)[:120] or "genre"
    candidate = base
    counter = 2
    while Genre.objects.filter(slug=candidate).exists():
        suffix = f"-{counter}"
        candidate = f"{base[:120 - len(suffix)]}{suffix}"
        counter += 1
    return candidate


def _resolve_author(cleaned_data: dict[str, Any]) -> Author:
    """Return selected Author or create/reuse one from new_author_name."""
    new_name = " ".join(str(cleaned_data.get("new_author_name") or "").split())
    if new_name:
        existing = Author.objects.filter(name__iexact=new_name).first()
        if existing is not None:
            return existing
        return Author.objects.create(name=new_name)
    author = cleaned_data.get("author")
    if author is None:
        raise ValidationError("Please choose an author or enter a new author name.")
    return author


def _resolve_genre(cleaned_data: dict[str, Any]) -> Genre:
    """Return selected Genre or create/reuse one from new_genre_name."""
    new_name = " ".join(str(cleaned_data.get("new_genre_name") or "").split())
    if new_name:
        existing = Genre.objects.filter(name__iexact=new_name).first()
        if existing is not None:
            return existing
        return Genre.objects.create(name=new_name, slug=_unique_genre_slug(new_name))
    genre = cleaned_data.get("genre")
    if genre is None:
        raise ValidationError("Please choose a genre or enter a new genre name.")
    return genre


@transaction.atomic
def save_book_from_admin(cleaned_data: dict[str, Any], book_id: int | None = None) -> Book:
    """Create or update a catalogue Book record with auto-generated cover fallback."""
    author = _resolve_author(cleaned_data)
    genre = _resolve_genre(cleaned_data)

    if book_id is not None:
        book = Book.objects.select_for_update().get(pk=book_id)
    else:
        book = Book()
        book.slug = _unique_book_slug(cleaned_data["title"])

    book.title = cleaned_data["title"]
    book.author = author
    book.genre = genre
    book.publisher_name = cleaned_data.get("publisher_name", "")
    book.isbn = cleaned_data["isbn"]
    book.price = cleaned_data["price"]
    book.mrp = cleaned_data.get("mrp")
    book.stock = cleaned_data["stock"]
    book.page_count = cleaned_data["page_count"]
    book.publication_date = cleaned_data.get("publication_date")
    book.language = cleaned_data.get("language") or "English"
    book.description = cleaned_data["description"]

    cover_image_val = cleaned_data.get("cover_image")
    if cover_image_val is False:
        book.cover_image = None
    elif cover_image_val:
        book.cover_image = cover_image_val

    has_cover_url = "cover_url" in cleaned_data
    cover_url = (cleaned_data.get("cover_url") or "").strip()
    if cover_url:
        book.cover_url = cover_url
    elif has_cover_url or (not book.cover_image and not book.cover_url):
        book.cover_url = (
            ""
            if book.cover_image
            else build_book_cover_data_uri(
                title=book.title,
                author_name=author.name,
                genre_slug=genre.slug,
                genre_name=genre.name,
                isbn=book.isbn,
            )
        )

    book.save()
    notify_book_stock_alert(book)
    return book


@transaction.atomic
def adjust_book_stock(
    book_id: int,
    *,
    new_stock: int | str | None = None,
    delta: int | str | None = None,
) -> Book:
    """Atomically update book stock by exact count or relative delta."""
    book = Book.objects.select_for_update().get(pk=book_id)
    if new_stock is not None and str(new_stock).strip() != "":
        target_stock = validate_non_negative_stock(new_stock)
    elif delta is not None and str(delta).strip() != "":
        try:
            parsed_delta = int(delta)
        except (TypeError, ValueError) as exc:
            raise ValidationError("Stock adjustment must be a whole number.") from exc
        target_stock = validate_non_negative_stock(book.stock + parsed_delta)
    else:
        raise ValidationError("Provide a stock quantity or adjustment amount.")

    book.stock = target_stock
    book.save(update_fields=["stock"])
    notify_book_stock_alert(book)
    return book


@transaction.atomic
def delete_book_from_admin(book_id: int) -> str:
    """Delete a catalogue book if no customer orders reference it."""
    book = Book.objects.select_for_update().get(pk=book_id)
    if book.order_items.exists():
        raise ValidationError(
            f'"{book.title}" cannot be deleted because it appears in existing orders. Set stock to 0 instead.'
        )
    title = book.title
    try:
        book.delete()
    except ProtectedError as exc:
        raise ValidationError(
            f'"{title}" cannot be deleted because it is referenced by existing orders.'
        ) from exc
    return title


def _deduct_stock_for_reactivated_order(order: Order) -> None:
    """Verify stock and re-deduct Book inventory when rolling back from CANCELLED."""
    order_items = list(order.items.order_by("book_id"))
    book_ids = [item.book_id for item in order_items]
    locked_books = {
        book.pk: book
        for book in Book.objects.select_for_update().filter(pk__in=book_ids).order_by("pk")
    }
    for item in order_items:
        book = locked_books[item.book_id]
        if book.stock < item.quantity:
            raise ValidationError(
                f'Cannot restore Order #{order.pk}: only {book.stock} cop{"y" if book.stock == 1 else "ies"} of "{book.title}" in stock (needs {item.quantity}).'
            )
    for item in order_items:
        book = locked_books[item.book_id]
        book.stock -= item.quantity
        book.save(update_fields=["stock"])


def _sync_payment_on_admin_status_change(order: Order, previous_status: str, new_status: str) -> None:
    """Keep Payment status consistent across cancellations, rollbacks, and deliveries."""
    payment = Payment.objects.select_for_update().filter(order=order).first()
    if payment is None:
        return

    if previous_status == Order.Status.CANCELLED and new_status in ACTIVE_ORDER_STATUSES:
        if payment.transaction_id.endswith(" (Refunded)"):
            payment.transaction_id = payment.transaction_id[: -len(" (Refunded)")]
        elif payment.transaction_id == "CANCELLED":
            payment.transaction_id = ""

        if order.payment_method in {Order.PaymentMethod.UPI, Order.PaymentMethod.CARD}:
            payment.status = Payment.Status.COMPLETED
            payment.paid_at = payment.paid_at or timezone.now()
        elif new_status == Order.Status.DELIVERED:
            payment.status = Payment.Status.COMPLETED
            payment.paid_at = payment.paid_at or timezone.now()
        else:
            payment.status = Payment.Status.PENDING
            payment.paid_at = None
        payment.save(update_fields=["status", "transaction_id", "paid_at"])
        return

    if new_status == Order.Status.DELIVERED and payment.status == Payment.Status.PENDING:
        payment.status = Payment.Status.COMPLETED
        payment.paid_at = timezone.now()
        payment.save(update_fields=["status", "paid_at"])
    elif (
        previous_status == Order.Status.DELIVERED
        and new_status != Order.Status.DELIVERED
        and order.payment_method == Order.PaymentMethod.COD
        and payment.status == Payment.Status.COMPLETED
        and not payment.transaction_id
    ):
        payment.status = Payment.Status.PENDING
        payment.paid_at = None
        payment.save(update_fields=["status", "paid_at"])


@transaction.atomic
def update_order_status(order_id: int, new_status: str) -> Order:
    """Update or roll back an order status atomically with strict stock & payment consistency."""
    from apps.orders.services import restore_order_stock_and_cancel

    order = Order.objects.select_for_update().get(pk=order_id)
    normalized = str(new_status or "").strip().upper()
    if normalized not in Order.Status.values:
        raise ValidationError("Invalid order status.")

    if normalized == order.status:
        raise ValidationError(f"Order #{order.pk} is already in {order.get_status_display()} status.")

    previous_status = order.status
    allowed = ALLOWED_ORDER_TRANSITIONS.get(previous_status, ())
    if normalized not in allowed:
        raise ValidationError(
            f"Cannot transition Order #{order.pk} from {order.get_status_display()} to {Order.Status(normalized).label}."
        )

    if normalized == Order.Status.CANCELLED:
        restore_order_stock_and_cancel(order)
    else:
        if previous_status == Order.Status.CANCELLED:
            _deduct_stock_for_reactivated_order(order)
        order.status = normalized
        order.save(update_fields=["status"])
        _sync_payment_on_admin_status_change(order, previous_status, normalized)

    order_link = reverse("orders:order_detail", kwargs={"order_id": order.pk})
    status_label = order.get_status_display()
    notify_user(
        order.user,
        title=f"Order #{order.pk} {status_label}",
        message=f"Your order #{order.pk} status has been updated to {status_label}.",
        link=order_link,
        category=Notification.Category.ORDER,
    )
    return order


def _lock_target_and_active_admins(target_user_id: int) -> tuple[Any, list[Any]]:
    """Lock target user and all active admins in deterministic pk order."""
    locked_rows = list(
        User.objects.select_for_update()
        .filter(Q(pk=target_user_id) | (Q(is_active=True) & (Q(role=User.Role.ADMIN) | Q(is_staff=True))))
        .order_by("pk")
    )
    target = next((u for u in locked_rows if u.pk == target_user_id), None)
    if target is None:
        raise User.DoesNotExist("User not found.")
    other_admins = [u for u in locked_rows if u.pk != target.pk and u.is_active and u.is_admin_role]
    return target, other_admins


@transaction.atomic
def toggle_user_role(acting_user: Any, target_user_id: int, new_role: str | None = None) -> Any:
    """Switch a user between CUSTOMER and ADMIN roles while preventing self/last-admin demotion."""
    target, other_admins = _lock_target_and_active_admins(target_user_id)
    if new_role is None:
        desired_role = User.Role.CUSTOMER if target.is_admin_role else User.Role.ADMIN
    else:
        desired_role = str(new_role).strip().upper()

    if desired_role not in User.Role.values:
        raise ValidationError("Invalid user role.")

    if target.pk == acting_user.pk and desired_role != User.Role.ADMIN:
        raise ValidationError("You cannot demote your own administrator account.")

    if target.is_admin_role and target.is_active and desired_role != User.Role.ADMIN and not other_admins:
        raise ValidationError("Cannot demote the last remaining administrator.")

    target.role = desired_role
    target.is_staff = desired_role == User.Role.ADMIN
    if desired_role != User.Role.ADMIN and target.is_superuser:
        target.is_superuser = False
    target.save(update_fields=["role", "is_staff", "is_superuser"])

    notify_user(
        target,
        title="Account role updated",
        message=f"Your account role is now {target.get_role_display()}.",
        link=reverse("accounts:profile"),
        category=Notification.Category.SYSTEM,
    )
    return target


@transaction.atomic
def update_user_from_admin(acting_admin: Any, target_user_id: int, data: dict[str, Any]) -> Any:
    """Validate and update a user's profile, role, goal, and active status atomically."""
    target, other_admins = _lock_target_and_active_admins(target_user_id)

    first_name = validate_person_name(data.get("first_name", ""))
    raw_last = str(data.get("last_name") or "").strip()
    last_name = validate_person_name(raw_last) if raw_last else ""

    email = str(data.get("email") or "").strip().lower()
    validate_email(email)
    if User.objects.filter(email__iexact=email).exclude(pk=target.pk).exists():
        raise ValidationError("Another account already uses this email address.")

    role = str(data.get("role") or target.role).strip().upper()
    if role not in User.Role.values:
        raise ValidationError("Invalid user role.")

    goal = validate_reading_goal(data.get("annual_reading_goal", target.annual_reading_goal))
    is_active = bool(data.get("is_active", True))

    if target.pk == acting_admin.pk:
        if role != User.Role.ADMIN:
            raise ValidationError("You cannot remove your own administrator role.")
        if not is_active:
            raise ValidationError("You cannot deactivate your own administrator account.")

    if target.is_admin_role and target.is_active and (role != User.Role.ADMIN or not is_active):
        if not other_admins:
            raise ValidationError("Cannot demote or deactivate the last remaining administrator.")

    target.first_name = first_name
    target.last_name = last_name
    target.email = email
    target.role = role
    target.is_staff = role == User.Role.ADMIN
    if role != User.Role.ADMIN and target.is_superuser:
        target.is_superuser = False
    target.annual_reading_goal = goal
    target.is_active = is_active
    target.save(
        update_fields=[
            "first_name",
            "last_name",
            "email",
            "role",
            "is_staff",
            "is_superuser",
            "annual_reading_goal",
            "is_active",
        ]
    )
    return target


@transaction.atomic
def delete_user_from_admin(acting_admin: Any, target_user_id: int) -> str:
    """Delete a non-self, non-last-admin user without existing orders."""
    target, other_admins = _lock_target_and_active_admins(target_user_id)
    if target.pk == acting_admin.pk:
        raise ValidationError("You cannot delete your own administrator account.")

    if target.is_admin_role and not other_admins:
        raise ValidationError("Cannot delete the last remaining administrator account.")

    if target.orders.exists():
        raise ValidationError(
            f'"{target.display_name}" has existing orders and cannot be deleted. Deactivate the account instead.'
        )

    display = target.display_name
    username = target.username
    try:
        target.delete()
    except ProtectedError as exc:
        raise ValidationError(
            f'"{display}" is referenced by protected records and cannot be deleted.'
        ) from exc
    return f'Deleted user "{display}" (@{username}).'


@transaction.atomic
def save_genre_from_admin(cleaned_data: dict[str, Any], genre_id: int | None = None) -> Genre:
    """Create or update a catalogue Genre atomically with unique name & slug validation."""
    name = " ".join(str(cleaned_data.get("name") or "").split())
    if len(name) < 2 or sum(ch.isalpha() for ch in name) < 2:
        raise ValidationError("Genre name must contain at least 2 alphabetic characters.")
    description = str(cleaned_data.get("description") or "").strip()

    dup_qs = Genre.objects.filter(name__iexact=name)
    if genre_id is not None:
        dup_qs = dup_qs.exclude(pk=genre_id)
    if dup_qs.exists():
        raise ValidationError("A genre with this name already exists.")

    if genre_id is not None:
        genre = Genre.objects.select_for_update().get(pk=genre_id)
    else:
        genre = Genre(slug=_unique_genre_slug(name))

    genre.name = name
    genre.description = description
    genre.save()
    return genre


@transaction.atomic
def delete_genre_from_admin(genre_id: int) -> str:
    """Delete a genre only if no books are currently assigned to it."""
    genre = Genre.objects.select_for_update().get(pk=genre_id)
    book_count = genre.books.count()
    if book_count > 0:
        unit = "book" if book_count == 1 else "books"
        raise ValidationError(
            f'"{genre.name}" cannot be deleted because {book_count} {unit} belong to this genre.'
        )
    name = genre.name
    try:
        genre.delete()
    except ProtectedError as exc:
        raise ValidationError(
            f'"{name}" cannot be deleted because books reference it.'
        ) from exc
    return name


def _validate_promo_business_rules(cleaned_data: dict[str, Any]) -> None:
    """Enforce domain invariants for Offer/Coupon discount, window, and targeting."""
    discount_value = cleaned_data.get("discount_value")
    if discount_value is None or discount_value <= 0:
        raise ValidationError("Discount value must be greater than zero.")
    if cleaned_data.get("discount_type") == PromoDiscountType.PERCENTAGE and discount_value > 100:
        raise ValidationError("Percentage discount cannot exceed 100%.")
    if cleaned_data["valid_until"] <= cleaned_data["valid_from"]:
        raise ValidationError("End date/time must be after start date/time.")
    if cleaned_data.get("target_segment") == PromoTargetSegment.SPECIFIC_USERS:
        users = cleaned_data.get("allowed_users")
        if not users or len(list(users)) == 0:
            raise ValidationError("Specific Users targeting requires at least one user.")


@transaction.atomic
def save_offer_from_admin(cleaned_data: dict[str, Any], offer_id: int | None = None) -> Offer:
    """Create or update an Offer and its allowed_users M2M assignments atomically."""
    _validate_promo_business_rules(cleaned_data)
    scope = cleaned_data["scope"]
    genre = cleaned_data.get("genre") if scope == Offer.Scope.GENRE else None
    book = cleaned_data.get("book") if scope == Offer.Scope.BOOK else None
    if scope == Offer.Scope.GENRE and genre is None:
        raise ValidationError("Choose a genre for a Genre-scoped offer.")
    if scope == Offer.Scope.BOOK and book is None:
        raise ValidationError("Choose a book for a Book-scoped offer.")

    offer = Offer.objects.select_for_update().get(pk=offer_id) if offer_id else Offer()
    offer.title = cleaned_data["title"].strip()
    offer.badge_text = cleaned_data["badge_text"].strip()
    offer.scope = scope
    offer.genre = genre
    offer.book = book
    offer.target_segment = cleaned_data["target_segment"]
    offer.discount_type = cleaned_data["discount_type"]
    offer.discount_value = cleaned_data["discount_value"]
    offer.valid_from = cleaned_data["valid_from"]
    offer.valid_until = cleaned_data["valid_until"]
    offer.is_active = bool(cleaned_data.get("is_active", True))
    offer.save()
    allowed = cleaned_data.get("allowed_users") if offer.target_segment == PromoTargetSegment.SPECIFIC_USERS else []
    offer.allowed_users.set(allowed or [])
    return offer


@transaction.atomic
def toggle_offer_active(offer_id: int) -> Offer:
    """Toggle an Offer's active flag atomically."""
    offer = Offer.objects.select_for_update().get(pk=offer_id)
    offer.is_active = not offer.is_active
    offer.save(update_fields=["is_active"])
    return offer


@transaction.atomic
def delete_offer_from_admin(offer_id: int) -> str:
    """Delete an Offer record atomically."""
    offer = Offer.objects.select_for_update().get(pk=offer_id)
    title = offer.title
    offer.delete()
    return title


@transaction.atomic
def save_coupon_from_admin(cleaned_data: dict[str, Any], coupon_id: int | None = None) -> Coupon:
    """Create or update a Coupon and its allowed_users M2M assignments atomically."""
    _validate_promo_business_rules(cleaned_data)
    code = str(cleaned_data["code"]).strip().upper()
    dup_qs = Coupon.objects.filter(code=code)
    if coupon_id:
        dup_qs = dup_qs.exclude(pk=coupon_id)
    if dup_qs.exists():
        raise ValidationError("A coupon with this code already exists.")

    coupon = Coupon.objects.select_for_update().get(pk=coupon_id) if coupon_id else Coupon()
    coupon.code = code
    coupon.description = cleaned_data["description"].strip()
    coupon.visibility = cleaned_data["visibility"]
    coupon.target_segment = cleaned_data["target_segment"]
    coupon.discount_type = cleaned_data["discount_type"]
    coupon.discount_value = cleaned_data["discount_value"]
    coupon.min_order_amount = cleaned_data.get("min_order_amount") or 0
    coupon.max_discount_amount = cleaned_data.get("max_discount_amount")
    coupon.usage_limit = cleaned_data.get("usage_limit")
    coupon.per_user_limit = cleaned_data.get("per_user_limit") or 1
    coupon.valid_from = cleaned_data["valid_from"]
    coupon.valid_until = cleaned_data["valid_until"]
    coupon.is_active = bool(cleaned_data.get("is_active", True))
    coupon.save()
    allowed = cleaned_data.get("allowed_users") if coupon.target_segment == PromoTargetSegment.SPECIFIC_USERS else []
    coupon.allowed_users.set(allowed or [])
    return coupon


@transaction.atomic
def toggle_coupon_active(coupon_id: int) -> Coupon:
    """Toggle a Coupon's active flag atomically."""
    coupon = Coupon.objects.select_for_update().get(pk=coupon_id)
    coupon.is_active = not coupon.is_active
    coupon.save(update_fields=["is_active"])
    return coupon


@transaction.atomic
def delete_coupon_from_admin(coupon_id: int) -> str:
    """Delete a Coupon atomically (historical orders preserve NULL FK via SET_NULL)."""
    coupon = Coupon.objects.select_for_update().get(pk=coupon_id)
    code = coupon.code
    coupon.delete()
    return code


@transaction.atomic
def save_author_from_admin(cleaned_data: dict[str, Any], author_id: int | None = None) -> Author:
    """Create or update a catalogue Author atomically with unique name validation."""
    name = " ".join(str(cleaned_data.get("name") or "").split())
    if len(name) < 2 or sum(ch.isalpha() for ch in name) < 2:
        raise ValidationError("Author name must contain at least 2 alphabetic characters.")
    bio = str(cleaned_data.get("bio") or "").strip()

    dup_qs = Author.objects.filter(name__iexact=name)
    if author_id is not None:
        dup_qs = dup_qs.exclude(pk=author_id)
    if dup_qs.exists():
        raise ValidationError("An author with this name already exists.")

    if author_id is not None:
        author = Author.objects.select_for_update().get(pk=author_id)
    else:
        author = Author()

    author.name = name
    author.bio = bio
    author.save()
    return author


@transaction.atomic
def delete_author_from_admin(author_id: int) -> str:
    """Delete an author only if no books are currently assigned to them."""
    author = Author.objects.select_for_update().get(pk=author_id)
    book_count = author.books.count()
    if book_count > 0:
        unit = "book" if book_count == 1 else "books"
        raise ValidationError(
            f'"{author.name}" cannot be deleted because {book_count} {unit} are linked to this author.'
        )
    name = author.name
    try:
        author.delete()
    except ProtectedError as exc:
        raise ValidationError(
            f'"{name}" cannot be deleted because books reference this author.'
        ) from exc
    return name


def _validate_promo_business_rules(cleaned_data: dict[str, Any]) -> None:
    """Enforce domain invariants for Offer/Coupon discount, window, and targeting."""
    discount_value = cleaned_data.get("discount_value")
    if discount_value is None or discount_value <= 0:
        raise ValidationError("Discount value must be greater than zero.")
    if cleaned_data.get("discount_type") == PromoDiscountType.PERCENTAGE and discount_value > 100:
        raise ValidationError("Percentage discount cannot exceed 100%.")
    if cleaned_data["valid_until"] <= cleaned_data["valid_from"]:
        raise ValidationError("End date/time must be after start date/time.")
    if cleaned_data.get("target_segment") == PromoTargetSegment.SPECIFIC_USERS:
        users = cleaned_data.get("allowed_users")
        if not users or len(list(users)) == 0:
            raise ValidationError("Specific Users targeting requires at least one user.")


@transaction.atomic
def save_offer_from_admin(cleaned_data: dict[str, Any], offer_id: int | None = None) -> Offer:
    """Create or update an Offer and its allowed_users M2M assignments atomically."""
    _validate_promo_business_rules(cleaned_data)
    scope = cleaned_data["scope"]
    genre = cleaned_data.get("genre") if scope == Offer.Scope.GENRE else None
    book = cleaned_data.get("book") if scope == Offer.Scope.BOOK else None
    if scope == Offer.Scope.GENRE and genre is None:
        raise ValidationError("Choose a genre for a Genre-scoped offer.")
    if scope == Offer.Scope.BOOK and book is None:
        raise ValidationError("Choose a book for a Book-scoped offer.")

    offer = Offer.objects.select_for_update().get(pk=offer_id) if offer_id else Offer()
    offer.title = cleaned_data["title"].strip()
    offer.badge_text = cleaned_data["badge_text"].strip()
    offer.scope = scope
    offer.genre = genre
    offer.book = book
    offer.target_segment = cleaned_data["target_segment"]
    offer.discount_type = cleaned_data["discount_type"]
    offer.discount_value = cleaned_data["discount_value"]
    offer.valid_from = cleaned_data["valid_from"]
    offer.valid_until = cleaned_data["valid_until"]
    offer.is_active = bool(cleaned_data.get("is_active", True))
    offer.save()
    allowed = cleaned_data.get("allowed_users") if offer.target_segment == PromoTargetSegment.SPECIFIC_USERS else []
    offer.allowed_users.set(allowed or [])
    return offer


@transaction.atomic
def toggle_offer_active(offer_id: int) -> Offer:
    """Toggle an Offer's active flag atomically."""
    offer = Offer.objects.select_for_update().get(pk=offer_id)
    offer.is_active = not offer.is_active
    offer.save(update_fields=["is_active"])
    return offer


@transaction.atomic
def delete_offer_from_admin(offer_id: int) -> str:
    """Delete an Offer record atomically."""
    offer = Offer.objects.select_for_update().get(pk=offer_id)
    title = offer.title
    offer.delete()
    return title


@transaction.atomic
def save_coupon_from_admin(cleaned_data: dict[str, Any], coupon_id: int | None = None) -> Coupon:
    """Create or update a Coupon and its allowed_users M2M assignments atomically."""
    _validate_promo_business_rules(cleaned_data)
    code = str(cleaned_data["code"]).strip().upper()
    dup_qs = Coupon.objects.filter(code=code)
    if coupon_id:
        dup_qs = dup_qs.exclude(pk=coupon_id)
    if dup_qs.exists():
        raise ValidationError("A coupon with this code already exists.")

    coupon = Coupon.objects.select_for_update().get(pk=coupon_id) if coupon_id else Coupon()
    coupon.code = code
    coupon.description = cleaned_data["description"].strip()
    coupon.visibility = cleaned_data["visibility"]
    coupon.target_segment = cleaned_data["target_segment"]
    coupon.discount_type = cleaned_data["discount_type"]
    coupon.discount_value = cleaned_data["discount_value"]
    coupon.min_order_amount = cleaned_data.get("min_order_amount") or 0
    coupon.max_discount_amount = cleaned_data.get("max_discount_amount")
    coupon.usage_limit = cleaned_data.get("usage_limit")
    coupon.per_user_limit = cleaned_data.get("per_user_limit") or 1
    coupon.valid_from = cleaned_data["valid_from"]
    coupon.valid_until = cleaned_data["valid_until"]
    coupon.is_active = bool(cleaned_data.get("is_active", True))
    coupon.save()
    allowed = cleaned_data.get("allowed_users") if coupon.target_segment == PromoTargetSegment.SPECIFIC_USERS else []
    coupon.allowed_users.set(allowed or [])
    return coupon


@transaction.atomic
def toggle_coupon_active(coupon_id: int) -> Coupon:
    """Toggle a Coupon's active flag atomically."""
    coupon = Coupon.objects.select_for_update().get(pk=coupon_id)
    coupon.is_active = not coupon.is_active
    coupon.save(update_fields=["is_active"])
    return coupon


@transaction.atomic
def delete_coupon_from_admin(coupon_id: int) -> str:
    """Delete a Coupon atomically (historical orders preserve NULL FK via SET_NULL)."""
    coupon = Coupon.objects.select_for_update().get(pk=coupon_id)
    code = coupon.code
    coupon.delete()
    return code
