"""State-changing business logic for notifications and the custom Admin Operations Portal."""

from __future__ import annotations

from typing import Any

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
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
from apps.orders.models import Coupon, Offer, Order, Payment, PromoTargetSegment
from apps.orders.validators import (
    collect_coupon_field_errors,
    collect_offer_scope_errors,
    collect_promo_field_errors,
)

from .models import Notification, OperationLog

User = get_user_model()

ALLOWED_ORDER_TRANSITIONS = {
    Order.Status.PLACED: (Order.Status.PROCESSING, Order.Status.CANCELLED),
    Order.Status.PROCESSING: (Order.Status.SHIPPED, Order.Status.CANCELLED),
    Order.Status.SHIPPED: (Order.Status.DELIVERED,),
}


def record_operation(actor, action, target_id, fields=(), *, delta=None, order_id=None):
    """Record field names only. Never persist submitted credentials, addresses or email values."""
    OperationLog.objects.create(
        actor_id=actor.pk if actor else None, action=action, target_id=target_id,
        fields=sorted(fields), stock_delta=delta, order_id=order_id,
    )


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
    admins = User.objects.filter(is_active=True).filter(Q(role=User.Role.ADMIN) | Q(is_superuser=True))
    if category == Notification.Category.ORDER:
        admins = admins.filter(
            Q(is_superuser=True) | Q(user_permissions__codename="manage_orders")
            | Q(groups__permissions__codename="manage_orders")
        ).distinct()
    admins = list(admins)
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


def notify_book_stock_alert(book: Book, previous_stock: int | None = None) -> list[Notification]:
    """Notify admins when stock crosses downward into low-stock or out-of-stock."""
    level = Book.stock_alert_level(book.stock)
    if level is None:
        return []
    if previous_stock is not None:
        previous_level = Book.stock_alert_level(previous_stock)
        if book.stock >= previous_stock or (level == "low" and previous_level in {"low", "out"}):
            return []
    edit_link = reverse("dashboard:manage_books")
    if level == "out":
        return notify_admins(
            title=f"Out of stock: {book.title}",
            message=f'"{book.title}" has reached 0 copies and needs restocking.',
            link=edit_link,
            category=Notification.Category.STOCK,
        )
    unit = "copy" if book.stock == 1 else "copies"
    return notify_admins(
        title=f"Low stock alert: {book.title}",
        message=f'"{book.title}" has only {book.stock} {unit} left in inventory.',
        link=edit_link,
        category=Notification.Category.STOCK,
    )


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
def save_book_from_admin(cleaned_data: dict[str, Any], book_id: int | None = None, *, actor=None) -> Book:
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
    if book_id is None:
        book.stock = validate_non_negative_stock(cleaned_data["stock"])
    book.page_count = cleaned_data["page_count"]
    book.publication_date = cleaned_data.get("publication_date")
    book.language = cleaned_data.get("language") or "English"
    book.description = cleaned_data["description"]

    cover_image_val = cleaned_data.get("cover_image")
    if cover_image_val is False:
        book.cover_image = None
    elif cover_image_val:
        book.cover_image = cover_image_val

    if book.cover_image:
        book.cover_url = ""
    elif not book.cover_url.startswith("/static/images/covers/"):
        book.cover_url = build_book_cover_data_uri(
            title=book.title, author_name=author.name, genre_slug=genre.slug,
            genre_name=genre.name, isbn=book.isbn,
        )

    book.save()
    if book_id is None:
        notify_book_stock_alert(book)
    record_operation(actor, "book.edit" if book_id else "book.create", book.pk, cleaned_data, delta=book.stock if book_id is None else None)
    return book


@transaction.atomic
def adjust_book_stock(
    book_id: int,
    *,
    new_stock: int | str | None = None,
    delta: int | str | None = None,
    expected_stock: str | None = None,
    actor=None,
) -> Book:
    """Atomically update book stock by exact count or relative delta."""
    book = Book.objects.select_for_update().get(pk=book_id)
    if new_stock is not None and delta is not None:
        raise ValidationError("Choose either a stock count or a relative change.")
    if new_stock is not None and str(new_stock).strip() != "":
        if expected_stock is not None and expected_stock != str(book.stock):
            raise ValidationError("Stock has changed. Review the current count before saving.")
        target_stock = validate_non_negative_stock(new_stock)
    elif delta is not None and str(delta).strip() != "":
        try:
            parsed_delta = int(delta)
        except (TypeError, ValueError) as exc:
            raise ValidationError("Stock adjustment must be a whole number.") from exc
        target_stock = validate_non_negative_stock(book.stock + parsed_delta)
    else:
        raise ValidationError("Provide a stock quantity or adjustment amount.")

    record_operation(actor, "stock.adjust", book.pk, ["stock"], delta=target_stock - book.stock)
    previous_stock = book.stock
    book.stock = target_stock
    book.save(update_fields=["stock"])
    notify_book_stock_alert(book, previous_stock)
    return book


@transaction.atomic
def delete_book_from_admin(book_id: int, *, actor=None) -> str:
    """Delete a catalogue book if no customer orders reference it."""
    book = Book.objects.select_for_update().get(pk=book_id)
    if book.order_items.exists():
        raise ValidationError(
            f'"{book.title}" cannot be deleted because it appears in existing orders. Set stock to 0 instead.'
        )
    title = book.title
    try:
        book.delete()
        record_operation(actor, "book.delete", book_id)
    except ProtectedError as exc:
        raise ValidationError(
            f'"{title}" cannot be deleted because it is referenced by existing orders.'
        ) from exc
    return title


@transaction.atomic
def update_order_status(order_id: int, new_status: str, *, actor=None) -> Order:
    """Advance an order status atomically with strict stock & payment consistency."""
    from apps.orders.services import lock_active_payment, restore_order_stock_and_cancel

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
        order = restore_order_stock_and_cancel(order, actor=actor)
    else:
        payment = lock_active_payment(order)
        order.status = normalized
        order.save(update_fields=["status"])
        if normalized == Order.Status.DELIVERED and order.payment_method == Order.PaymentMethod.COD:
            payment.status = Payment.Status.SIMULATED
            payment.paid_at = timezone.now()
            payment.save(update_fields=["status", "paid_at"])

    record_operation(actor, f"order.{normalized.lower()}", order_id, ["status"], order_id=order_id)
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


def _lock_target_and_active_admins(actor: Any, target_user_id: int) -> tuple[Any, list[Any]]:
    """Lock target user and all active admins in deterministic pk order."""
    locked_rows = list(
        User.objects.select_for_update()
        .filter(Q(pk__in=[actor.pk, target_user_id]) | (Q(is_active=True) & (Q(role=User.Role.ADMIN) | Q(is_superuser=True))))
        .order_by("pk")
    )
    current = next((u for u in locked_rows if u.pk == actor.pk), None)
    if not current or not current.is_admin_role or not current.has_perm("dashboard.manage_accounts"):
        raise ValidationError("Account administration permission is required.")
    target = next((u for u in locked_rows if u.pk == target_user_id), None)
    if target is None:
        raise User.DoesNotExist("User not found.")
    if target.protected_from(current):
        raise ValidationError("This administrator account is protected. Use the administrative command line.")
    other_admins = [u for u in locked_rows if u.pk != target.pk and u.is_active and u.is_admin_role]
    return target, other_admins


@transaction.atomic
def toggle_user_role(acting_user: Any, target_user_id: int, new_role: str | None = None) -> Any:
    """Switch a user between CUSTOMER and ADMIN roles while preventing self/last-admin demotion."""
    target, other_admins = _lock_target_and_active_admins(acting_user, target_user_id)
    desired_role = str(new_role or "").strip().upper()
    if desired_role not in User.Role.values:
        raise ValidationError("Invalid user role.")

    if target.pk == acting_user.pk and desired_role != User.Role.ADMIN:
        raise ValidationError("You cannot demote your own administrator account.")

    if target.is_admin_role and target.is_active and desired_role != User.Role.ADMIN and not other_admins:
        raise ValidationError("Cannot demote the last remaining administrator.")

    target.role = desired_role
    target.save(update_fields=["role"])
    record_operation(acting_user, "user.role", target.pk, ["role"])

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
    target, other_admins = _lock_target_and_active_admins(acting_admin, target_user_id)

    first_name = validate_person_name(data.get("first_name", ""))
    raw_last = str(data.get("last_name") or "").strip()
    last_name = validate_person_name(raw_last) if raw_last else ""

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
    target.role = role
    target.annual_reading_goal = goal
    target.is_active = is_active
    target.save(
        update_fields=[
            "first_name",
            "last_name",
            "role",
            "annual_reading_goal",
            "is_active",
        ]
    )
    record_operation(acting_admin, "user.edit", target.pk, data)
    return target


@transaction.atomic
def delete_user_from_admin(acting_admin: Any, target_user_id: int) -> str:
    """Delete a non-self, non-last-admin user without existing orders."""
    target, other_admins = _lock_target_and_active_admins(acting_admin, target_user_id)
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
        record_operation(acting_admin, "user.delete", target_user_id)
    except ProtectedError as exc:
        raise ValidationError(
            f'"{display}" is referenced by protected records and cannot be deleted.'
        ) from exc
    return f'Deleted user "{display}" (@{username}).'


@transaction.atomic
def save_genre_from_admin(cleaned_data: dict[str, Any], genre_id: int | None = None, *, actor=None) -> Genre:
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
    record_operation(actor, "genre.edit" if genre_id else "genre.create", genre.pk, cleaned_data)
    return genre


@transaction.atomic
def delete_genre_from_admin(genre_id: int, *, actor=None) -> str:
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
        record_operation(actor, "genre.delete", genre_id)
    except ProtectedError as exc:
        raise ValidationError(
            f'"{name}" cannot be deleted because books reference it.'
        ) from exc
    return name


def _validate_promo_business_rules(cleaned_data: dict[str, Any], *, is_coupon: bool = False) -> None:
    """Enforce shared domain invariants for Offer/Coupon discount, window, and targeting."""
    errors = collect_promo_field_errors(cleaned_data)
    if is_coupon:
        errors.update(collect_coupon_field_errors(cleaned_data))
    else:
        errors.update(collect_offer_scope_errors(cleaned_data))
    if errors:
        raise ValidationError(errors)


@transaction.atomic
def save_offer_from_admin(cleaned_data: dict[str, Any], offer_id: int | None = None, *, actor=None) -> Offer:
    """Create or update an Offer and its allowed_users M2M assignments atomically."""
    _validate_promo_business_rules(cleaned_data, is_coupon=False)
    scope = cleaned_data["scope"]
    genre = cleaned_data.get("genre") if scope == Offer.Scope.GENRE else None
    book = cleaned_data.get("book") if scope == Offer.Scope.BOOK else None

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
    record_operation(actor, "offer.edit" if offer_id else "offer.create", offer.pk, cleaned_data)
    return offer


@transaction.atomic
def toggle_offer_active(offer_id: int, *, actor=None) -> Offer:
    """Toggle an Offer's active flag atomically."""
    offer = Offer.objects.select_for_update().get(pk=offer_id)
    offer.is_active = not offer.is_active
    offer.save(update_fields=["is_active"])
    record_operation(actor, "offer.toggle", offer_id, ["is_active"])
    return offer


@transaction.atomic
def delete_offer_from_admin(offer_id: int, *, actor=None) -> str:
    """Delete an Offer record atomically."""
    offer = Offer.objects.select_for_update().get(pk=offer_id)
    title = offer.title
    offer.delete()
    record_operation(actor, "offer.delete", offer_id)
    return title


@transaction.atomic
def save_coupon_from_admin(cleaned_data: dict[str, Any], coupon_id: int | None = None, *, actor=None) -> Coupon:
    """Create or update a Coupon and its allowed_users M2M assignments atomically."""
    _validate_promo_business_rules(cleaned_data, is_coupon=True)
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
    if coupon.usage_limit is not None and coupon.usage_limit < coupon.used_count:
        raise ValidationError("Usage limit cannot be lower than existing redemptions.")
    coupon.valid_from = cleaned_data["valid_from"]
    coupon.valid_until = cleaned_data["valid_until"]
    coupon.is_active = bool(cleaned_data.get("is_active", True))
    coupon.save()
    allowed = cleaned_data.get("allowed_users") if coupon.target_segment == PromoTargetSegment.SPECIFIC_USERS else []
    coupon.allowed_users.set(allowed or [])
    record_operation(actor, "coupon.edit" if coupon_id else "coupon.create", coupon.pk, cleaned_data)
    return coupon


@transaction.atomic
def toggle_coupon_active(coupon_id: int, *, actor=None) -> Coupon:
    """Toggle a Coupon's active flag atomically."""
    coupon = Coupon.objects.select_for_update().get(pk=coupon_id)
    coupon.is_active = not coupon.is_active
    coupon.save(update_fields=["is_active"])
    record_operation(actor, "coupon.toggle", coupon_id, ["is_active"])
    return coupon


@transaction.atomic
def delete_coupon_from_admin(coupon_id: int, *, actor=None) -> str:
    """Delete a Coupon atomically (historical orders preserve NULL FK via SET_NULL)."""
    coupon = Coupon.objects.select_for_update().get(pk=coupon_id)
    code = coupon.code
    coupon.delete()
    record_operation(actor, "coupon.delete", coupon_id)
    return code


@transaction.atomic
def save_author_from_admin(cleaned_data: dict[str, Any], author_id: int | None = None, *, actor=None) -> Author:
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
    record_operation(actor, "author.edit" if author_id else "author.create", author.pk, cleaned_data)
    return author


@transaction.atomic
def delete_author_from_admin(author_id: int, *, actor=None) -> str:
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
        record_operation(actor, "author.delete", author_id)
    except ProtectedError as exc:
        raise ValidationError(
            f'"{name}" cannot be deleted because books reference this author.'
        ) from exc
    return name
